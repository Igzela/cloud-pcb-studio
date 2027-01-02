"""Geometric access checks for an explicit assembly process in board coordinates."""
import math
from shapely.affinity import rotate, scale, translate
from shapely.geometry import Point, box

from cloud_pcb.parts_dfm.mounting import mount_type


def _finite(*values):
    if not all(type(v) in (int, float) and math.isfinite(v) for v in values):
        raise ValueError("finite numeric dimensions required")


def _rect(coords):
    x0, y0, x1, y1 = coords
    _finite(x0, y0, x1, y1)
    if x0 >= x1 or y0 >= y1:
        raise ValueError("invalid envelope")
    return box(x0, y0, x1, y1)


def audit_access(parts, placements, *, process, height_limits_mm, tip_radius_mm=None,
                 wave_vector_mm=None):
    """Screen working space. All distances and directions come from the caller."""
    if set(height_limits_mm) != {"top", "bottom"}:
        raise ValueError("declare both height budgets")
    _finite(*height_limits_mm.values())
    if min(height_limits_mm.values()) <= 0:
        raise ValueError("positive height limits required")
    if process == "hand":
        _finite(tip_radius_mm)
        if tip_radius_mm <= 0:
            raise ValueError("positive tool radius required")
    elif process == "wave":
        dx, dy = wave_vector_mm
        _finite(dx, dy)
        if not math.hypot(dx, dy):
            raise ValueError("nonzero wave shadow vector required")
    else:
        raise ValueError("choose hand or wave")

    bodies, joints, mating, issues = {}, [], {}, []
    refs = set()

    def flag(code, ref, obstacle=None):
        issues.append(dict(code=code, refdes=ref, obstacle=obstacle))

    for part in parts:
        ref = part["refdes"]
        if not ref or ref in refs or type(part.get("dnp", False)) is not bool:
            raise ValueError("invalid reference or population state")
        refs.add(ref)
        tech = mount_type(part)
        if tech is None or tech == "MIXED":
            raise ValueError("unresolved assembly technology")
        if part.get("dnp") or tech == "NPTH":
            continue
        x, y, angle = placements[ref]
        side = part.get("side", "top")
        if side not in ("top", "bottom"):
            raise ValueError("invalid side")
        height = part["height_mm"]
        standoff = part.get("standoff_mm", 0)
        _finite(x, y, angle, height, standoff)
        if height <= 0 or standoff < 0:
            raise ValueError("invalid height or standoff")

        def world(shape):
            if side == "bottom":
                shape = scale(shape, xfact=-1, origin=(0, 0))
            return translate(rotate(shape, -angle, origin=(0, 0)), xoff=x, yoff=y)

        bodies[ref] = (side, world(_rect(part["body_bbox_mm"])))
        if height + standoff > height_limits_mm[side]:
            flag("HEIGHT", ref)
        if "mating_bbox_mm" in part:
            mating[ref] = world(_rect(part["mating_bbox_mm"]))
        if tech == "THT":
            solder = "bottom" if side == "top" else "top"
            leads = [pad for pad in part["pads"] if pad["type"] == "thru_hole"]
            if not leads:
                raise ValueError("through-hole lead coordinates required")
            for pad in leads:
                px, py = pad["x_rel_mm"], pad["y_rel_mm"]
                _finite(px, py)
                joints.append((ref, solder, world(Point(px, py))))
    if not joints:
        raise ValueError("no populated through-hole joints")
    for ref, envelope in mating.items():
        for other, (face, body) in bodies.items():
            if ref != other and face == bodies[ref][0] and body.intersects(envelope):
                flag("MATING_BLOCKED", ref, other)
    for ref, solder, point in joints:
        for other, (face, body) in bodies.items():
            if face != solder:
                continue
            if process == "hand" and point.distance(body) <= tip_radius_mm:
                flag("TIP_BLOCKED", ref, other)
            if process == "wave":
                shadow = body.union(translate(body, xoff=dx, yoff=dy)).convex_hull
                if shadow.covers(point):
                    flag("WAVE_SHADOW", ref, other)
    return dict(status="REVIEW" if issues else "CLEAR", checked_joints=len(joints), issues=issues)
