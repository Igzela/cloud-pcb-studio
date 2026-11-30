"""Measure native Board 1 geometry and resave a diagnostic fill representation."""
import json
from pathlib import Path

import pcbnew

root = Path(__file__).parent
model = pcbnew.LoadBoard(str(root / 'input' / 'board.kicad_pcb'))
def pair(v):
    return [pcbnew.ToMM(v.x), pcbnew.ToMM(v.y)]

def ring(chain):
    return [pair(chain.CPoint(i)) for i in range(chain.PointCount())]

def shapes(polys):
    return [{'exterior': ring(polys.COutline(i)),
             'holes': [ring(polys.CHole(i, j)) for j in range(polys.HoleCount(i))]}
            for i in range(polys.OutlineCount())]

def gnd_zones(board):
    return (z for z in board.Zones() if z.GetNetname() == 'GND')

def shape_on_layer(item, layer):
    shape = pcbnew.SHAPE_POLY_SET()
    item.TransformShapeToPolygon(shape, layer, 0, 100, pcbnew.ERROR_INSIDE)
    return shape

def land_contact(item, layer):
    land = shape_on_layer(item, layer)
    drill = pcbnew.SHAPE_POLY_SET()
    if isinstance(item, pcbnew.PAD):
        assert item.TransformHoleToPolygon(drill, 0, 100, pcbnew.ERROR_OUTSIDE)
    else:
        item.GetEffectiveHoleShape().TransformToPolygon(drill, 100, pcbnew.ERROR_OUTSIDE)
    land.BooleanSubtract(drill)
    return {'position_mm': pair(item.GetPosition()), 'annulus': shapes(land)}

assert pcbnew.SaveBoard(str(root / 'resave' / 'board.kicad_pcb'), model, True)
result = {}
for zone in gnd_zones(model):
    layer = zone.GetLayer()
    saved = zone.GetFilledPolysList(layer)
    merged = pcbnew.SHAPE_POLY_SET(saved)
    merged.Simplify()
    merged_xor = pcbnew.SHAPE_POLY_SET(saved)
    merged_xor.BooleanXor(merged)
    fractured = pcbnew.SHAPE_POLY_SET(merged)
    fractured.Fracture()
    repaired = pcbnew.SHAPE_POLY_SET(fractured)
    repaired.Unfracture()
    fractured_xor = pcbnew.SHAPE_POLY_SET(saved)
    fractured_xor.BooleanXor(repaired)
    contacts = {}
    pads = [p for p in model.GetPads() if p.GetNetname() == 'GND' and p.FlashLayer(layer)]
    tracks = list(model.GetTracks())
    vias = [v for v in tracks if isinstance(v, pcbnew.PCB_VIA) and v.GetNetname() == 'GND' and v.FlashLayer(layer)]
    other_inner_same_net_tracks = [t for t in tracks if not isinstance(t, pcbnew.PCB_VIA)
                                   and t.GetNetname() == 'GND' and t.IsOnLayer(layer)]
    assert not other_inner_same_net_tracks
    for p in pads:
        name = f'{p.GetParentFootprint().GetReference()}.{p.GetNumber()}'
        contacts[name] = land_contact(p, layer)
    for via in vias:
        assert via.IsOnLayer(layer)
        contacts[f'via@{pair(via.GetPosition())}'] = land_contact(via, layer)
    result[model.GetLayerName(layer)] = {
        'saved': shapes(saved),
        'saved_area_mm2': saved.Area() / 1e12,
        'saved_island_flags': [i for i in range(saved.OutlineCount()) if zone.IsIsland(layer, i)],
        'merged_outline_count': merged.OutlineCount(),
        'merged_hole_counts': [merged.HoleCount(i) for i in range(merged.OutlineCount())],
        'merged_area_mm2': merged.Area() / 1e12,
        'native_union_xor_mm2': merged_xor.Area() / 1e12,
        'native_fractured_outline_count': fractured.OutlineCount(),
        'native_fractured_hole_counts': [fractured.HoleCount(i) for i in range(fractured.OutlineCount())],
        'native_fractured_area_mm2': fractured.Area() / 1e12,
        'native_fractured_unfractured_xor_from_saved_mm2': fractured_xor.Area() / 1e12,
        'native_unfractured_rings': shapes(repaired),
        'gnd_land_contacts': contacts,
    }
    zone.SetFilledPolysList(layer, fractured)
assert pcbnew.SaveBoard(str(root / 'joined' / 'board.kicad_pcb'), model, True)
(root / 'raw-native.json').write_text(json.dumps(result, allow_nan=False) + '\n')
