"""Independently join Board 1 copper polygons and summarize native DRC witnesses."""
import hashlib
import json
import re
import subprocess
from collections import Counter
from pathlib import Path

from shapely.geometry import Polygon
from shapely.ops import unary_union

root = Path(__file__).parent
profile_dir = root.parent / 'rule-profile'

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_json(path):
    return json.loads(path.read_text())

def polygon(raw):
    return Polygon(raw['exterior'], raw['holes'])

def marker_key(marker):
    items = tuple(sorted((i['description'], i['pos']['x'], i['pos']['y']) for i in marker.get('items', [])))
    return (marker['type'], marker['severity'], marker['description'], items)

def compare_report_rows(a, b, group, *, omit=()):
    def marks(report):
        return Counter(marker_key(row) for row in report.get(group, []) if row['type'] not in omit)
    return marks(a) == marks(b)

def drc_stats(report):
    return {
        'violations': len(report['violations']),
        'errors': sum(v['severity'] == 'error' for v in report['violations']),
        'warnings': sum(v['severity'] == 'warning' for v in report['violations']),
        'isolated_copper': sum(v['type'] == 'isolated_copper' for v in report['violations']),
        'unconnected_items': len(report['unconnected_items']),
    }

def isolated_groups(report):
    counts = Counter(
        (i['description'], i['pos']['x'], i['pos']['y'])
        for v in report['violations'] if v['type'] == 'isolated_copper'
        for i in v['items']
    )
    return [{'count': n, 'description': key[0], 'position_mm': list(key[1:])}
            for key, n in sorted(counts.items())]

native = read_json(root / 'raw-native.json')
layers = {}
for name, data in native.items():
    saved = [polygon(which) for which in data['saved']]
    assert all(p.is_valid and len(p.interiors) == 0 for p in saved)
    joined = unary_union(saved)
    assert joined.geom_type == 'Polygon' and joined.is_valid and len(joined.interiors) == 25
    assert abs(joined.area - data['saved_area_mm2']) < 1e-9
    assert abs(joined.area - sum(p.area for p in saved)) < 1e-9
    edges = [(i, j, a.boundary.intersection(b.boundary).length)
             for i, a in enumerate(saved) for j, b in enumerate(saved[i + 1:], i + 1)
             if a.boundary.intersection(b.boundary).length > 0]
    lands = {name: unary_union([polygon(shape) for shape in land['annulus']])
             for name, land in data['gnd_land_contacts'].items()}
    overlap = {p: joined.intersection(land).area for p, land in lands.items()}
    assert all(v > 0 for v in overlap.values())
    directly_anchored = {i for i, fragment in enumerate(saved)
                         if any(fragment.intersection(land).area > 0 for land in lands.values())}
    connected = set(directly_anchored)
    while True:
        extended = connected | {j for i, j, length in edges if i in connected} | {i for i, j, length in edges if j in connected}
        if extended == connected:
            break
        connected = extended
    assert len(connected) == len(saved)
    refractured = unary_union([polygon(which) for which in data['native_unfractured_rings']])
    assert refractured.geom_type == 'Polygon' and len(refractured.interiors) == 25
    assert joined.symmetric_difference(refractured).area < 1e-7
    assert joined.boundary.hausdorff_distance(refractured.boundary) < 1e-6
    layers[name] = {
        'saved_outline_count': len(saved),
        'saved_explicit_island_flags': data['saved_island_flags'],
        'directly_anchored_outline_indices_zero_based': sorted(directly_anchored),
        'edge_joined_anchored_outline_count': len(connected),
        'shared_edge_pairs': len(edges),
        'min_shared_boundary_length_mm': min(length for i, j, length in edges),
        'shapely_joined_components': 1,
        'shapely_joined_holes': len(joined.interiors),
        'shapely_joined_area_mm2': joined.area,
        'shapely_xor_after_native_refracture_mm2': joined.symmetric_difference(refractured).area,
        "shapely_boundary_hausdorff_after_native_refracture_mm": joined.boundary.hausdorff_distance(refractured.boundary),
        'native_union_outline_count': data['merged_outline_count'],
        'native_union_holes': data['merged_hole_counts'],
        'native_union_xor_against_saved_mm2': data['native_union_xor_mm2'],
        'native_fractured_outline_count': data['native_fractured_outline_count'],
        'native_fractured_holes': data['native_fractured_hole_counts'],
        'native_fractured_area_mm2': data['native_fractured_area_mm2'],
        'native_fractured_unfractured_xor_against_saved_mm2': data['native_fractured_unfractured_xor_from_saved_mm2'],
        'gnd_through_land_annulus_intersections_mm2': {
            p: {'position_mm': data['gnd_land_contacts'][p]['position_mm'], 'area_mm2': value}
            for p, value in overlap.items()
        },
    }

assert sha(root.parent / 'reconstructed.kicad_pcb') == sha(root / 'input' / 'board.kicad_pcb')
assert len({sha(profile_dir / 'design-intent.kicad_pro'), *[sha(root / variant / 'board.kicad_pro') for variant in ('input', 'resave', 'joined')]}) == 1
boards = {variant: root / variant / 'board.kicad_pcb' for variant in ('resave', 'joined')}
def without_fill_polygons(content):
    return re.sub(r'^\t\t\(filled_polygon\n.*?^\t\t\)\n', '', content, flags=re.M | re.S)
assert len(re.findall(r'^\t\t\(filled_polygon\n', boards['resave'].read_text(), re.M)) == 38
assert len(re.findall(r'^\t\t\(filled_polygon\n', boards['joined'].read_text(), re.M)) == 2
assert without_fill_polygons(boards['resave'].read_text()) == without_fill_polygons(boards['joined'].read_text())

source_drc = profile_dir / 'fixed-explicit' / 'native-drc.json'
source_report = read_json(source_drc)
resave_report = read_json(root / 'resave' / 'native-drc.json')
joined_report = read_json(root / 'joined' / 'native-drc.json')
for group in ('violations', 'unconnected_items', 'schematic_parity'):
    assert compare_report_rows(source_report, resave_report, group)
    assert compare_report_rows(resave_report, joined_report, group, omit=('isolated_copper',))
assert drc_stats(resave_report)['isolated_copper'] == 22
assert drc_stats(joined_report)['isolated_copper'] == 0

synthetic = {}
for variant, area, physical_components, expected in (('unsplit', 144, 1, 0), ('touching', 144, 1, 1), ('separated', 142.4, 2, 1)):
    path = root / f'synthetic-{variant}' / 'native-drc.json'
    report = read_json(path)
    assert drc_stats(report)['isolated_copper'] == expected and drc_stats(report)['unconnected_items'] == 0
    synthetic[variant] = drc_stats(report) | {'copper_area_mm2': area, 'physical_copper_components': physical_components,
                                             'isolated_marker_geometry': isolated_groups(report)}
assert synthetic['touching']['isolated_marker_geometry'] == synthetic['separated']['isolated_marker_geometry']

evidence_paths = ['native.py', 'measure.py', 'raw-native.json', 'input/board.kicad_pcb', 'input/board.kicad_pro']
evidence_paths.extend(f'{variant}/board.kicad_pro' for variant in ('resave', 'joined'))
for variant in ('resave', 'joined', 'synthetic-unsplit', 'synthetic-touching', 'synthetic-separated'):
    evidence_paths.extend(f'{variant}/{name}' for name in ('board.kicad_pcb', 'native-drc.json', 'console.txt'))
summary = {
    'kicad_version': subprocess.check_output(['kicad-cli', 'version'], text=True).strip(),
    'method': 'Read saved Board 1 layer and through-land shapes via pcbnew. Join slices independently in Shapely. Verify shared line boundaries and positive through-land annulus contact. Hold all other native geometry byte-identical between native resave and one-outline native-fracture transform. Run native DRC on both plus three synthetic witnesses.',
    'native_drc_argv': ['kicad-cli', 'pcb', 'drc', '--format', 'json', '--exit-code-violations', '--output', 'native-drc.json', 'board.kicad_pcb'],
    'original': drc_stats(source_report) | {'marker_groups': isolated_groups(source_report), 'native_drc_sha256': sha(source_drc)},
    'no_op_native_resave': drc_stats(resave_report) | {'marker_groups': isolated_groups(resave_report)},
    'native_single_outline_after_join_and_fracture': drc_stats(joined_report),
    'all_nonfill_kicad_board_text_byte_identical_between_native_controls': True,
    'all_nonisolation_drc_marker_multisets_identical': True,
    'layer_measurements': layers,
    'synthetic_geometry': 'The unsplit and touching 1–19 mm by 1–9 mm fill is identical copper with two pads anchored on the left. The positive island control adds a 0.2 mm air gap to the same split near x=10 mm.',
    'synthetic_native_drc': synthetic,
    'finding': 'The 22 Board 1 warning instances are fill-representation artifacts. Boundary-connected stored fragments form one electrical copper component per layer, each with direct and indirect plated GND access.',
    'recommendation': 'Encode each physically connected region as one native fractured outline, preserving all holes and area. Verify against both touching and truly separated test controls and retain the original warning evidence.',
    'scratch_evidence_sha256': {path: sha(root / path) for path in evidence_paths},
}
(root / 'isolation-evidence.json').write_text(json.dumps(summary, indent=2) + '\n')
