"""Conservative NPTH envelopes shared by FastRoute and direct repairs."""
import math

from shapely.geometry import LineString, Point

from cloud_pcb.general_solver.geometry import drill_centerline
from cloud_pcb.layout_route.dsn_ses_bridge import COPPER_LAYERS, NPTH_COPPER_CLEARANCE_MM
from cloud_pcb.verify_gate.npth_tracks import NPTH_CLEARANCE_MM


def drill_guards(board, pad_polygon, *, mounting_pads=()):
    pads, holes = [], []
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.type == "np_thru_hole":
                holes.append((fp, pad))
            elif any(layer.endswith(".Cu") for layer in pad.layers):
                pads.append(pad_polygon(fp, pad))
    for fp, pad in holes:
        drill = pad.drill
        if drill is None or (drill.oval and not drill.width):
            raise ValueError("NPTH drill geometry required")
        diameter, start, end = drill_centerline(fp, pad)
        if not math.isfinite(diameter) or diameter <= 0:
            raise ValueError("invalid NPTH diameter")
        axis = Point(start) if end is None else LineString([start, end])
        if not axis.is_valid:
            raise ValueError("invalid drill axis")
        gap = min((axis.distance(copper) for copper in pads), default=math.inf) - diameter / 2
        clearance = NPTH_CLEARANCE_MM if gap < .65 else NPTH_COPPER_CLEARANCE_MM
        if id(pad) in mounting_pads:
            # Preserve the mechanical radial margin without duplicate square corners.
            clearance = max(clearance, .55)
        # Circumscribe a 64-gon, including a micron for DSN coordinate rounding.
        radius = (diameter / 2 + clearance + .001) / math.cos(math.pi / 64)
        shell = axis.buffer(radius, quad_segs=16)
        x0, y0, x1, y1 = shell.bounds
        yield dict(kind="npth_guard", layers=list(COPPER_LAYERS),
                   x_min=x0, y_min=y0, x_max=x1, y_max=y1,
                   polygon_mm=list(shell.exterior.coords), clearance_mm=clearance)
