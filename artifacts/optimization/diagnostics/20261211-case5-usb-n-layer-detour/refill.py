"""Place just the first-ranked detour and regenerate its four saved copper zones."""
import json
import sys
from math import dist

import pcbnew


def vec(xy):
    return pcbnew.VECTOR2I(*(round(coordinate * 1_000_000) for coordinate in xy))


def coords(point):
    return (point.x / 1_000_000, point.y / 1_000_000)


def point_along(a, b, fraction):
    return tuple(a[i] + fraction * (b[i] - a[i]) for i in (0, 1))


def add_track(board, a, b, layer, net):
    item = pcbnew.PCB_TRACK(board)
    item.SetStart(vec(a))
    item.SetEnd(vec(b))
    item.SetLayer(layer)
    item.SetWidth(280000)
    item.SetNetCode(net)
    board.Add(item)


def remove_replaced_path(board, net, first, last):
    existing = [track for track in board.GetTracks() if track.GetNetCode() == net]
    if any(type(track) is not pcbnew.PCB_TRACK or track.GetLayer() != pcbnew.F_Cu for track in existing):
        raise ValueError("original N path is not flat and unbranched")
    order = sorted(existing, key=lambda seg: min(seg.GetStart().x, seg.GetEnd().x))
    cursor = 0.
    previous = None
    for seg in order:
        a, b = sorted([coords(seg.GetStart()), coords(seg.GetEnd())])
        if previous is not None and previous != a:
            raise ValueError("original N chain is not contiguous")
        previous = b
        length = dist(a, b)
        limit = cursor + length
        if limit > first + 1e-9 and cursor < last - 1e-9:
            if cursor < first - 1e-9:
                seg.SetStart(vec(a))
                seg.SetEnd(vec(point_along(a, b, (first - cursor) / length)))
            elif limit > last + 1e-9:
                seg.SetStart(vec(point_along(a, b, (last - cursor) / length)))
                seg.SetEnd(vec(b))
            else:
                board.Remove(seg)
            if cursor < first - 1e-9 and limit > last + 1e-9:
                add_track(board, point_along(a, b, (last - cursor) / length), b, pcbnew.F_Cu, net)
        cursor = limit
    if cursor <= last:
        raise ValueError("replacement exceeded old track")


source, search, output = sys.argv[1:]
candidate = json.load(open(search))["top_candidates"][0]
board = pcbnew.LoadBoard(source)
net = board.FindNet("/U2D_N").GetNetCode()
remove_replaced_path(board, net, candidate["first_chainage_mm"], candidate["last_chainage_mm"])
for a, b in candidate["front_leads_xy_mm"]:
    add_track(board, a, b, pcbnew.F_Cu, net)
for a, b in zip(candidate["bottom_xy_mm"], candidate["bottom_xy_mm"][1:]):
    add_track(board, a, b, pcbnew.B_Cu, net)
for center in candidate["bottom_xy_mm"][::2]:
    via = pcbnew.PCB_VIA(board)
    via.SetPosition(vec(center))
    via.SetViaType(pcbnew.VIATYPE_THROUGH)
    via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    via.SetWidth(420000)
    via.SetDrill(200000)
    via.SetNetCode(net)
    board.Add(via)
board.BuildConnectivity()
filler = pcbnew.ZONE_FILLER(board)
if not filler.Fill(board.Zones()):
    raise ValueError("KiCad refused zone fill")
if not pcbnew.SaveBoard(output, board):
    raise ValueError("KiCad failed to save filled PCB")
print(pcbnew.Version(), len(board.Zones()), output)
