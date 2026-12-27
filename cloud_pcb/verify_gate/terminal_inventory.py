"""Compare declared net endpoints with serialized copper pad occurrences."""
from collections import Counter
from pathlib import Path

from kiutils.board import Board
from kiutils.utils.sexpr import parse_sexp

_COPPER_LAYERS = ('*.Cu', 'F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu')
_PAD_TYPES = ('smd', 'thru_hole', 'connect')


def _label(value):
    return isinstance(value, str) and bool(value.strip())


def _pin(number):
    if type(number) is int or _label(number):
        return str(number)
    raise ValueError('assigned pad lacks a valid pin number')


def read_terminal_board(path):
    """Read a saved board while rejecting fields KiUtils would silently overwrite."""
    root = parse_sexp(Path(path).read_text(encoding='utf-8'))
    if not isinstance(root, list) or not root or root[0] != 'kicad_pcb':
        raise ValueError('Expected a KiCad PCB S-expression')
    for item in root[1:]:
        if not isinstance(item, list) or not item or item[0] not in ('footprint', 'module'):
            continue
        fields = [field for field in item[1:] if isinstance(field, list) and field]
        refs = [field[1] for field in fields if field[0] == 'property' and len(field) >= 2
                and field[1] in ('Reference', 'reference')]
        if len(set(refs)) != len(refs):
            raise ValueError('repeated saved footprint reference property')
        for pad in (field for field in fields if field[0] == 'pad'):
            nets = [field for field in pad[1:] if isinstance(field, list) and field and field[0] == 'net']
            if len(nets) > 1 or (nets and len(nets[0]) != 3):
                raise ValueError('malformed or repeated saved pad net field')
    return Board.from_sexpr(root)


def _unknown(error):
    return dict(status='UNKNOWN', passed=False, error=error)


def _footprint_reference(footprint):
    refs = [footprint.properties[key] for key in ('Reference', 'reference')
            if key in footprint.properties]
    refs.extend(item.text for item in footprint.graphicItems
                if getattr(item, 'type', None) == 'reference')
    if not refs or not all(_label(ref) for ref in refs) or len(set(refs)) != 1:
        raise ValueError('assigned footprint lacks one unambiguous reference')
    return refs[0]


def _check_single_net_per_pin(counter, error):
    seen = {}
    for name, ref, pin in counter:
        if (ref, pin) in seen and seen[ref, pin] != name:
            raise ValueError(error)
        seen[ref, pin] = name


def audit_terminal_inventory(board, spec):
    """Count repeated pad numbers separately. This check does not measure connectivity."""
    nets = spec.get('nets')
    if not isinstance(nets, dict) or not nets:
        return _unknown('missing net inventory')
    expected = Counter()
    for name, endpoints in nets.items():
        if not _label(name) or not isinstance(endpoints, (list, tuple)):
            return _unknown('invalid net inventory')
        for endpoint in endpoints:
            if (not isinstance(endpoint, (list, tuple)) or len(endpoint) != 2
                    or not _label(endpoint[0])):
                return _unknown(f'invalid terminal on {name}')
            try:
                pin = _pin(endpoint[1])
            except ValueError as exc:
                return _unknown(f'invalid terminal on {name}: {exc}')
            expected[name, endpoint[0], pin] += 1
    if not expected:
        return _unknown('no declared terminals')

    try:
        _check_single_net_per_pin(expected, 'spec net endpoints assign multiple nets to one pin')
        components = spec.get('components')
        if components is not None:
            if not isinstance(components, list):
                return _unknown('invalid component inventory')
            if components:
                comp_refs = set()
                pad_assigned = Counter()
                for component in components:
                    if not isinstance(component, dict):
                        return _unknown('invalid component inventory entry')
                    ref = component.get('refdes')
                    if not _label(ref) or ref in comp_refs:
                        return _unknown(f'invalid or duplicate spec component reference: {ref!r}')
                    comp_refs.add(ref)
                    pads = component.get('pads')
                    if not isinstance(pads, list):
                        return _unknown(f'{ref} has no pad list')
                    for pad in pads:
                        if not isinstance(pad, dict):
                            return _unknown(f'{ref} has an invalid pad entry')
                        net = pad.get('net')
                        if net is None or net == '':
                            continue
                        if not _label(net) or pad.get('type', 'smd') not in _PAD_TYPES:
                            return _unknown(f'{ref} has an invalid assigned pad')
                        pad_assigned[net, ref, _pin(pad['num'])] += 1
                _check_single_net_per_pin(pad_assigned, 'spec pad labels assign multiple nets to one pin')
                # Logical net lists may deduplicate multiple physical pads sharing one pin number.
                if set(pad_assigned) != set(expected):
                    return _unknown('spec net endpoints contradict component pad labels')
                expected = pad_assigned
    except (KeyError, TypeError, ValueError) as exc:
        return _unknown(str(exc))

    for net in board.nets:
        if (type(net.number) is not int or net.number < 0 or not isinstance(net.name, str)
                or (net.number == 0) != (net.name == "") or (net.number and not net.name.strip())):
            return _unknown("invalid board net table entry")
    table = {n.number: n.name for n in board.nets}
    if len(table) != len(board.nets) or len(set(table.values())) != len(table):
        return _unknown('ambiguous board net table')

    actual = Counter()
    conflicts = []
    seen_fp_refs = set()
    for fp in board.footprints:
        copper_assigned = [
            pad for pad in fp.pads
            if pad.type != 'np_thru_hole'
            and pad.net
            and any(layer in _COPPER_LAYERS for layer in pad.layers)
            and not (type(pad.net.number) is int and pad.net.number == 0 and not pad.net.name)
        ]
        if not copper_assigned:
            continue
        try:
            ref = _footprint_reference(fp)
        except (AttributeError, TypeError, ValueError) as exc:
            return _unknown(str(exc))
        if ref in seen_fp_refs:
            return _unknown(f'duplicate assigned footprint reference: {ref!r}')
        seen_fp_refs.add(ref)
        for pad in copper_assigned:
            try:
                pin = _pin(pad.number)
            except ValueError as exc:
                return _unknown(f'{ref}: {exc}')
            if (type(pad.net.number) is not int or pad.net.number <= 0
                    or not pad.net.name or table.get(pad.net.number) != pad.net.name):
                conflicts.append(dict(ref=ref, pad=pin, net=pad.net.name,
                                      number=pad.net.number, table_name=table.get(pad.net.number)))
                continue
            actual[pad.net.name, ref, pin] += 1

    try:
        _check_single_net_per_pin(actual, 'saved pad labels assign multiple nets to one pin')
    except ValueError as exc:
        return _unknown(str(exc))

    differences = []
    for key in sorted(expected.keys() | actual.keys()):
        if actual[key] != expected[key]:
            name, ref, number = key
            differences.append(dict(net=name, ref=ref, pad=number,
                                    expected=expected[key], observed=actual[key]))
    passed = not differences and not conflicts
    return dict(status='PASS' if passed else 'FAIL', passed=passed, declared=expected.total(),
                observed=actual.total(), differences=differences, net_conflicts=conflicts)
