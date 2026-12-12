"""Compare declared net endpoints with serialized copper pad occurrences."""
from collections import Counter


def audit_terminal_inventory(board, spec):
    """Count repeated pad numbers separately. This check does not measure connectivity."""
    nets = spec.get('nets')
    if not isinstance(nets, dict) or not nets:
        return dict(status='UNKNOWN', passed=False, error='missing net inventory')
    expected = Counter()
    for name, endpoints in nets.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(endpoints, (list, tuple)):
            return dict(status='UNKNOWN', passed=False, error='invalid net inventory')
        for endpoint in endpoints:
            if (not isinstance(endpoint, (list, tuple)) or len(endpoint) != 2
                    or not all(isinstance(v, str) and v.strip() for v in endpoint)):
                return dict(status='UNKNOWN', passed=False, error=f'invalid terminal on {name}')
            expected[name, *endpoint] += 1
    if not expected:
        return dict(status='UNKNOWN', passed=False, error='no declared terminals')

    for net in board.nets:
        if (type(net.number) is not int or net.number < 0 or not isinstance(net.name, str)
                or (net.number == 0) != (net.name == "") or (net.number and not net.name.strip())):
            return dict(status="UNKNOWN", passed=False, error="invalid board net table entry")
    table = {n.number: n.name for n in board.nets}
    if len(table) != len(board.nets) or len(set(table.values())) != len(table):
        return dict(status='UNKNOWN', passed=False, error='ambiguous board net table')
    actual = Counter()
    conflicts = []
    for fp in board.footprints:
        ref = fp.properties.get('Reference', '')
        for pad in fp.pads:
            if pad.type == 'np_thru_hole' or not pad.net:
                continue
            if not any(layer in ('*.Cu', 'F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu') for layer in pad.layers):
                continue
            if type(pad.net.number) is int and pad.net.number == 0 and not pad.net.name:
                continue
            if (type(pad.net.number) is not int or pad.net.number <= 0
                    or not pad.net.name or table.get(pad.net.number) != pad.net.name):
                conflicts.append(dict(ref=ref, pad=pad.number, net=pad.net.name,
                                      number=pad.net.number, table_name=table.get(pad.net.number)))
                continue
            actual[pad.net.name, ref, pad.number] += 1

    differences = []
    for key in sorted(expected.keys() | actual.keys()):
        if actual[key] != expected[key]:
            name, ref, number = key
            differences.append(dict(net=name, ref=ref, pad=number,
                                    expected=expected[key], observed=actual[key]))
    passed = not differences and not conflicts
    return dict(status='PASS' if passed else 'FAIL', passed=passed, declared=expected.total(),
                observed=actual.total(), differences=differences, net_conflicts=conflicts)
