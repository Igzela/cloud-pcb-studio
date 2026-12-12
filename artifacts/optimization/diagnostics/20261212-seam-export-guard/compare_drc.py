"""Keep multiplicity, location, reported value, description, type and severity."""
from collections import Counter
import gzip
import json
from pathlib import Path


def budget_flags(report):
    """KiCad tag 9.0.2 drc_engine.cpp, lines 50, 51 and 615-623.

    A provider may emit more entries after crossing its budget. A lower count
    does not certify completeness. Only flag the three mapped categories.
    """
    if report['kicad_version'] != '9.0.2':
        raise ValueError('Unknown KiCad DRC error budgets')
    counts = Counter(v['type'] for v in report['violations'])
    counts['unconnected_items'] = len(report['unconnected_items'])
    budgets = {'clearance': 499, 'hole_clearance': 199, 'unconnected_items': 499}
    return {kind: dict(reported=counts[kind], budget=budget, completeness='UNKNOWN')
            for kind, budget in budgets.items() if counts[kind] >= budget}




def canonical(row):
    return json.dumps(row, sort_keys=True)


def signature(record):
    items = [{k: v for k, v in item.items() if k != 'uuid'} for item in record['items']]
    return canonical(dict(record, items=sorted(items, key=canonical)))


def compare(folder, other='final'):
    reports = [json.loads(gzip.decompress((folder/(name+'-full.json.gz')).read_bytes()))
               for name in ('copy', other)]
    for key in ('coordinate_units', 'kicad_version', 'source'):
        if reports[0][key] != reports[1][key]:
            raise ValueError(key)
    result = {'comparison': ['copy', other], 'budget_flags': [budget_flags(r) for r in reports]}
    for key in ('violations', 'unconnected_items', 'schematic_parity'):
        a, b = [Counter(map(signature, report[key])) for report in reports]
        result[key] = dict(totals=[a.total(), b.total()],
                           types=[Counter(row['type'] for row in report[key]) for report in reports],
                           copy_only=[json.loads(v) for v in sorted((a-b).elements())],
                           other_only=[json.loads(v) for v in sorted((b-a).elements())])
    return result


if __name__ == '__main__':
    folder = Path(__file__).parent/'results'/'case5'
    print(json.dumps({name: compare(folder, name) for name in ('final', 'repeat')},
                     indent=2, sort_keys=True))
