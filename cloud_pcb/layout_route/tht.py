"""Neutral through-hole footprint templates. All dimensions are in mm."""
from __future__ import annotations

import math


def _positive(value, name):
    if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value


def footprint(family, *, refdes, columns, pitch_mm, drill_mm, land_mm, lead_mm,
              min_fit_mm, min_ring_mm, min_gap_mm, body_bbox_mm, height_mm,
              row_pitch_mm=None, nets=None, pegs=(), numbering=None, value=""):
    """Return a solver component centered on the contact array, viewed from above.

    Rows run along +X. DIP uses two columns running along +Y, with pin one
    at upper left and the other column numbered in reverse. min_fit_mm is
    diametral. lead_mm is a round diameter or a rectangular [width, depth].
    Peg triples are local X, Y, and unplated diameter.
    """
    if family not in {"header", "socket", "jst", "terminal", "dip", "radial"}:
        raise ValueError("unsupported through-hole family")
    if not isinstance(refdes, str) or not refdes.strip() or refdes.strip() != refdes:
        raise ValueError("explicit reference required")
    if type(columns) is not int or columns < 1:
        raise ValueError("columns is the positive contact count per row")
    rows = 1 if row_pitch_mm is None else 2
    if family == "dip" and (rows != 2 or columns < 2):
        raise ValueError("DIP requires two rows of at least two leads")
    if family in ("jst", "terminal", "radial") and rows != 1:
        raise ValueError("linear family supports one row")
    if family == "radial" and columns != 2:
        raise ValueError("radial template needs two leads")
    for label, n in (("pitch", pitch_mm), ("drill", drill_mm), ("land", land_mm),
                     ("height", height_mm), ("fit", min_fit_mm), ("ring", min_ring_mm),
                     ("gap", min_gap_mm)):
        _positive(n, label)
    if rows == 2:
        _positive(row_pitch_mm, "row pitch")
    if isinstance(lead_mm, (tuple, list)):
        width, depth = lead_mm
        lead = math.hypot(_positive(width, "lead width"), _positive(depth, "lead depth"))
    else:
        lead = _positive(lead_mm, "lead")
    if drill_mm - lead + 1e-10 < min_fit_mm:
        raise ValueError("finished hole too small for maximum lead envelope")
    if (land_mm - drill_mm)/2 + 1e-10 < min_ring_mm:
        raise ValueError("insufficient annular ring")
    if ((columns > 1 and pitch_mm-land_mm+1e-10 < min_gap_mm)
            or (rows == 2 and row_pitch_mm-land_mm+1e-10 < min_gap_mm)):
        raise ValueError("insufficient copper gap")
    x0, y0, x1, y1 = body_bbox_mm
    if (not all(type(v) in (int, float) and math.isfinite(v) for v in body_bbox_mm)
            or x0 >= x1 or y0 >= y1):
        raise ValueError("invalid mechanical envelope")
    count = columns*rows
    if nets is None:
        nets = [""] * count
    if not isinstance(nets, (list, tuple)) or len(nets) != count or not all(isinstance(n, str) for n in nets):
        raise ValueError("supply one net per electrical pin")
    if numbering is None:
        numbering = "perimeter" if family == "dip" else "paired"
    if numbering not in ("paired", "row", "perimeter") or (family == "dip" and numbering != "perimeter"):
        raise ValueError("invalid numbering")
    pads = []
    for row in range(rows):
        for col in range(columns):
            x = (col-(columns-1)/2)*pitch_mm
            y = (row-(rows-1)/2)*(row_pitch_mm or 0)
            if family == "dip":
                x, y = y, x
            index = col*rows+row if numbering == "paired" else row*columns+col
            if numbering == "perimeter" and row:
                index = count-col-1
            pads.append(dict(num=str(index+1), net=nets[index], type="thru_hole",
                             shape="rect" if index == 0 else "circle",
                             x_rel_mm=x, y_rel_mm=y, drill_mm=drill_mm,
                             w_mm=land_mm, h_mm=land_mm, layers=["*.Cu", "*.Mask"]))
    pads.sort(key=lambda p: int(p["num"]))
    for x, y, diameter in pegs:
        _positive(diameter, "peg diameter")
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y)):
            raise ValueError("invalid peg location")
        for pad in pads:
            dx, dy = abs(x-pad["x_rel_mm"]), abs(y-pad["y_rel_mm"])
            r = pad["w_mm"]/2
            distance = (math.hypot(max(0, dx-r), max(0, dy-r)) if pad["shape"] == "rect"
                        else math.hypot(dx, dy)-r)
            if distance - diameter/2 < min_gap_mm:
                raise ValueError("locator hole conflicts with a land or another hole")
        pads.append(dict(num="", net="", type="np_thru_hole", shape="circle",
                         x_rel_mm=x, y_rel_mm=y, drill_mm=diameter, w_mm=diameter,
                         h_mm=diameter, layers=["*.Cu", "*.Mask"]))
    return dict(refdes=refdes, value=value, mount_type="THT", side="top", pads=pads,
                footprint_name=f"Generic:{family}_{rows}x{columns}_P{pitch_mm:g}",
                body_bbox_mm=list(body_bbox_mm), height_mm=height_mm)
