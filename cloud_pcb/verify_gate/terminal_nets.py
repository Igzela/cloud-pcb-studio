"""Match assigned footprint terminals without inferring connectivity from copper."""
from collections import Counter

from kiutils.board import Board
from kiutils.utils.sexpr import parse_sexp

from cloud_pcb.verify_gate.gerber_drc import COPPER_LAYERS


_PAD_TYPES = {'smd', 'thru_hole', 'connect'}
_COPPER_LAYERS = {*COPPER_LAYERS, '*.Cu'}


def read_terminal_board(path):
    """Read a saved board while rejecting fields KiUtils would silently overwrite."""
    root = parse_sexp(path.read_text(encoding='utf-8'))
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


def _label(value):
    return isinstance(value, str) and bool(value.strip())


def _pin(number):
    if type(number) is int or _label(number):
        return str(number)
    raise ValueError('assigned pad lacks a valid pin number')


def _expected_terminals(spec):
    components = spec['components']
    if not isinstance(components, list):
        raise ValueError('blind spec components must be a list')
    refs = set()
    assigned = Counter()
    for component in components:
        ref = component['refdes']
        if not _label(ref) or ref in refs:
            raise ValueError(f'invalid or duplicate blind component reference: {ref!r}')
        refs.add(ref)
        if not isinstance(component['pads'], list):
            raise ValueError(f'{ref} has no blind pad list')
        for pad in component['pads']:
            net = pad.get('net')
            if net is None or net == '':
                continue
            if not _label(net) or pad.get('type', 'smd') not in _PAD_TYPES:
                raise ValueError(f'{ref} has an invalid assigned blind pad')
            assigned[ref, _pin(pad['num']), net] += 1

    if len({(ref, pin) for ref, pin, _ in assigned}) != len(assigned):
        raise ValueError('blind pad labels assign multiple nets to one pin')

    if 'nets' in spec:
        nets = spec['nets']
        if not isinstance(nets, dict):
            raise ValueError('blind spec nets must be a mapping')
        endpoints = set()
        for net, pins in nets.items():
            if not _label(net) or not isinstance(pins, list):
                raise ValueError('invalid blind net or endpoint list')
            for endpoint in pins:
                if not isinstance(endpoint, (list, tuple)) or len(endpoint) != 2 or not _label(endpoint[0]):
                    raise ValueError(f'invalid endpoint for blind net {net!r}')
                ref, pin = endpoint
                endpoints.add((ref, _pin(pin), net))
        # Logical endpoint lists may deduplicate multiple physical pads with the same pin number.
        if endpoints != set(assigned):
            raise ValueError('blind net endpoints contradict the component pad labels')
    return assigned


def _saved_terminals(board):
    names = {}
    seen_names = set()
    for net in board.nets:
        number, name = net.number, net.name
        if type(number) is not int or number < 0 or not (name == '' if number == 0 else _label(name)):
            raise ValueError('invalid saved net table entry')
        if number in names or name in seen_names:
            raise ValueError('duplicate number or name in saved net table')
        names[number] = name
        seen_names.add(name)

    assigned = Counter()
    refs = set()
    for footprint in board.footprints:
        pads = [pad for pad in footprint.pads if pad.net is not None and
                (type(pad.net.number) is not int or pad.net.number != 0 or pad.net.name != '')]
        if not pads:
            continue
        refs_on_footprint = [footprint.properties[key] for key in ('Reference', 'reference')
                             if key in footprint.properties]
        refs_on_footprint.extend(item.text for item in footprint.graphicItems
                                 if getattr(item, 'type', None) == 'reference')
        if (not refs_on_footprint or not all(map(_label, refs_on_footprint))
                or len(set(refs_on_footprint)) != 1):
            raise ValueError('assigned footprint lacks one unambiguous reference')
        ref = refs_on_footprint[0]
        if ref in refs:
            raise ValueError(f'duplicate assigned footprint reference: {ref!r}')
        refs.add(ref)

        for pad in pads:
            pin = _pin(pad.number)
            number, name = pad.net.number, pad.net.name
            if type(number) is not int or number <= 0 or number not in names or names[number] != name:
                raise ValueError(f'{ref} pin {pin} contradicts the saved net table')
            if pad.type not in _PAD_TYPES or not _COPPER_LAYERS.intersection(pad.layers):
                raise ValueError(f'{ref} pin {pin} lacks a supported copper terminal')
            assigned[ref, pin, name] += 1

    if len({(ref, pin) for ref, pin, _ in assigned}) != len(assigned):
        raise ValueError('saved pad labels assign multiple nets to one pin')
    return assigned


def _records(terminals):
    return [dict(ref=ref, pin=pin, net=net, count=count) for (ref, pin, net), count in sorted(terminals.items())]


def audit_terminal_nets(board, spec):
    """Compare assigned pad occurrences from the blind spec and a parsed saved board."""
    try:
        expected = _expected_terminals(spec)
        observed = _saved_terminals(board)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        return dict(status='UNKNOWN', issues=[str(exc)])
    missing = _records(expected - observed)
    unexpected = _records(observed - expected)
    return dict(status='FAIL' if missing or unexpected else 'PASS',
                expected_count=sum(expected.values()), observed_count=sum(observed.values()),
                missing=missing, unexpected=unexpected, issues=[])
