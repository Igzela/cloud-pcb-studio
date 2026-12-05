"""Replay USB1 geometry from the two hash-pinned exposed Case5 archives."""
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory

import pcbnew

ROOT = Path(".run/case5-usb-land-replay")
ORIGINAL_ARCHIVE = (
    "ead5089ac3a12a135fd909fe06d3a0c36de83100:"
    "artifacts/optimization/diagnostics/20261203-case5-placement-routing/original-boards-and-audit.tar.gz"
)
ORIGINAL_SHA256 = "9ecd6cdefeb583edaea79a742d985193d06f50b4d45d6290dbc95cba1247dbf0"
PROTOTYPE_SHA256 = "f877fd730cc5f08ebc35a205461971def8a865b683a9b5ca9290d97813672c73"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def mm(value):
    return round(pcbnew.ToMM(value), 6)


def xy(point):
    return [mm(point.x), mm(point.y)]


def read_np_through_holes(data):
    tools = {}
    holes = []
    tool = None
    for line in data.decode().splitlines():
        declaration = re.fullmatch(r"(T\d+)C(\d+\.\d+)", line)
        coordinate = re.fullmatch(r"X(\d+\.\d+)Y(\d+\.\d+)", line)
        if declaration:
            tools[declaration[1]] = float(declaration[2])
        elif line in tools:
            tool = line
        elif coordinate:
            holes.append([float(coordinate[1]), float(coordinate[2]), tools[tool]])
    return sorted(holes)


def read_archived_board(data, expected_sha):
    if sha(data) != expected_sha:
        raise ValueError("Case5 archive hash changed")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        pcb = archive.extractfile("./routed.kicad_pcb").read()
        pth = archive.extractfile("./gerbers/PTH.drl").read()
        npth = archive.extractfile("./gerbers/NPTH.drl").read()
    with TemporaryDirectory(prefix="case5-usb-native-", dir="/dev/shm") as scratch:
        path = Path(scratch) / "routed.kicad_pcb"
        path.write_bytes(pcb)
        board = pcbnew.LoadBoard(str(path))
        usb, = [footprint for footprint in board.GetFootprints() if footprint.GetReference() == "USB1"]
        edges = [drawing for drawing in board.GetDrawings() if drawing.GetLayer() == pcbnew.Edge_Cuts]
        edge_x = max(mm(point.x) for edge in edges for point in (edge.GetStart(), edge.GetEnd()))
        pads = list(usb.Pads())
        types = {"npth": pcbnew.PAD_ATTRIB_NPTH, "pth": pcbnew.PAD_ATTRIB_PTH, "smd": pcbnew.PAD_ATTRIB_SMD}

        def pad_data(pad):
            return {
                "pad": pad.GetNumber(),
                "center_mm": xy(pad.GetPosition()),
                "size_mm": xy(pad.GetSize()),
                "drill_mm": xy(pad.GetDrillSize()),
                "rotation_deg": round(pad.GetOrientationDegrees(), 6),
            }

        return {
            "archive_sha256": expected_sha,
            "board_sha256": sha(pcb),
            "drill_pth_sha256": sha(pth),
            "drill_npth_sha256": sha(npth),
            "pcb_thickness_setting_mm": mm(board.GetDesignSettings().GetBoardThickness()),
            "right_board_edge_x_mm": edge_x,
            "usb1_center_mm": xy(usb.GetPosition()),
            "usb1_angle_deg": round(usb.GetOrientationDegrees(), 6),
            "usb1_value": usb.GetValue(),
            "usb1_pad_groups": {
                name: sorted((pad_data(pad) for pad in pads if pad.GetAttribute() == kind),
                             key=lambda pad: pad["center_mm"])
                for name, kind in types.items()
            },
            "drill_npth_xy_diameter_mm": read_np_through_holes(npth),
        }


original = read_archived_board(subprocess.check_output(["git", "show", ORIGINAL_ARCHIVE]), ORIGINAL_SHA256)
prototype = read_archived_board((ROOT / "prototype-and-cam.tar.gz").read_bytes(), PROTOTYPE_SHA256)
for key in ("drill_pth_sha256", "drill_npth_sha256", "right_board_edge_x_mm", "usb1_center_mm",
            "usb1_angle_deg", "usb1_value", "drill_npth_xy_diameter_mm"):
    if original[key] != prototype[key]:
        raise ValueError(f"Unexpected prototype difference in {key}")
for name in ("smd", "npth"):
    if original["usb1_pad_groups"][name] != prototype["usb1_pad_groups"][name]:
        raise ValueError(f"Unexpected probe difference in {name}")
for before, after in zip(original["usb1_pad_groups"]["pth"], prototype["usb1_pad_groups"]["pth"], strict=True):
    if before | {"size_mm": [1.6, 3.56]} != after or before["size_mm"] != [1.6, 4.0]:
        raise ValueError(f"Unexpected PTH before/after geometry: {before} {after}")

print(json.dumps({"kicad_pcbnew_version": pcbnew.Version(), "original": original, "prototype": prototype}, indent=2))
