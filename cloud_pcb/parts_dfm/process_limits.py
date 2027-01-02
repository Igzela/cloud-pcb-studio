"""Conservative fabrication and supply evidence checks, independent of catalog names."""
import math


def _check(*values):
    if any(type(x) not in (float, int) or not math.isfinite(x) or x < 0 for x in values):
        raise ValueError("expected nonnegative finite measurements")


def lead_budget(part, *, board_range, lead_range, standoff_range, protrusion_range,
                registration, drill_plus, land_loss, ring_min):
    """Ranges use mm. Lead length is measured from the seated housing face."""
    for low, high in (board_range, lead_range, standoff_range, protrusion_range):
        _check(low, high)
        if low > high:
            raise ValueError("reversed range")
    _check(registration, drill_plus, land_loss, ring_min)
    if not board_range[0] or not lead_range[0] or not ring_min:
        raise ValueError("positive thickness, lead and annular minimum required")
    rings = []
    for pad in part["pads"]:
        if pad["type"] == "np_thru_hole":
            continue
        if pad["type"] != "thru_hole" or pad["shape"] not in ("circle", "rect"):
            raise ValueError("requires centered round drills on factory contacts")
        w, h, d = pad["w_mm"], pad["h_mm"], pad["drill_mm"]
        _check(w, h, d)
        if not min(w, h, d):
            raise ValueError("empty contact")
        rings.append((min(w, h) - land_loss - d - drill_plus)/2 - registration)
    if not rings:
        raise ValueError("no contacts")
    low = lead_range[0] - board_range[1] - standoff_range[1]
    high = lead_range[1] - board_range[0] - standoff_range[0]
    return dict(ring_min_mm=min(rings), protrusion_mm=(low, high),
                passed=min(rings) >= ring_min and low >= protrusion_range[0]
                and high <= protrusion_range[1])


def supply_audit(requirements, capacitors, paths):
    """Check explicit supply and return endpoints and routed branch lengths.

    requirements maps load identifiers to (supply, return, minimum F, maximum mm).
    capacitors maps identifiers to (supply, return, effective F). Paths map
    (load, capacitor) to (measured supply mm, measured return mm).
    """
    if not requirements:
        raise ValueError("load inventory required")
    for s, r, value in capacitors.values():
        _check(value)
        if not s or not r or s == r or not value:
            raise ValueError("invalid capacitor")
    result = {}
    for pin, (s, r, minimum, limit) in requirements.items():
        _check(minimum, limit)
        if not s or not r or s == r or not minimum or not limit:
            raise ValueError("invalid load")
        eligible = [c for c, (a, b, f) in capacitors.items()
                    if {a, b} == {s, r} and f >= minimum]
        measured = {}
        for c in eligible:
            if (pin, c) in paths:
                forward, back = paths[pin, c]
                _check(forward, back)
                measured[c] = forward + back
        within = sorted(c for c in measured if measured[c] <= limit)
        state = ("WITHIN_LIMIT" if within else "NO_CAP" if not eligible else
                 "UNKNOWN" if len(measured) < len(eligible) else "TOO_LONG")
        result[pin] = dict(status=state, candidates=within, measured_mm=measured)
    return result
