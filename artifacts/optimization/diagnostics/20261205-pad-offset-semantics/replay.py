"""Compare native KiCad with pinned PR36 geometry using exposed and synthetic boards."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType


def read_native(path):
    import pcbnew

    def xy(point):
        return [pcbnew.ToMM(point.x), pcbnew.ToMM(point.y)]

    board = pcbnew.LoadBoard(str(path))
    return {
        f"{fp.GetReference()}:{pad.GetNumber()}:{i}": {
            "anchor": xy(pad.GetPosition()), "copper": xy(pad.ShapePos(pcbnew.F_Cu)), "raw_offset_mm": xy(pad.GetOffset()),
        }
        for fp in board.GetFootprints()
        for i, pad in enumerate(fp.Pads())
    }


def main(root, exposed):
    from gerbonara.excellon import ExcellonFile
    from kiutils.board import Board
    from shapely.geometry import Polygon
    from cloud_pcb.general_solver.assembly import assembly_scene
    from cloud_pcb.general_solver.geometry import drill_centerline, drill_geometry
    from cloud_pcb.general_solver.run_blind import _build_blind_kicad_board, _export_blind_gerbers, _pad_world_polygon_kicad
    from cloud_pcb.general_solver.two_side_packing import local_occupancy
    from cloud_pcb.layout_route.dsn_ses_bridge import board_to_dsn
    from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drills
    from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs, _gerber_layer_union, audit_general_board

    land_gate_head = "aa9da6e5321f5ebfc888cd2570c642e363e2e821"
    land_gate_source = f"{land_gate_head}:cloud_pcb/verify_gate/fabrication_lands.py"
    land_gate = ModuleType("land_gate_from_development_branch")
    sys.modules[land_gate.__name__] = land_gate
    source = subprocess.check_output(["git", "-C", str(root), "show", land_gate_source])
    exec(compile(source, land_gate_source, "exec"), land_gate.__dict__)

    def require(condition, reason):
        if not condition:
            raise ValueError(reason)

    def measure_native(path):
        proc = subprocess.run(
            ["bash", "-c", 'source scripts/env.sh && exec /usr/bin/python3 "$@"', "native",
             __file__, "--native", str(path)], capture_output=True, text=True, check=True,
        )
        return json.loads(proc.stdout)

    def xy(shape):
        return [round(shape.centroid.x, 6), round(shape.centroid.y, 6)]

    def close(a, b, eps=0.00001):
        return all(abs(x - y) < eps for x, y in zip(a, b, strict=True))

    def fmt_center(start, end):
        return [round(sum(a) / 2, 6) for a in zip(start, end or start, strict=True)]

    def case5():
        summaries = {}
        for name in ("original", "native-offset", "asymmetric"):
            path = exposed / f"{name}.kicad_pcb"
            board = Board.from_file(str(path))
            fp, = [fp for fp in board.footprints if fp.properties.get("Reference") == "USB1"]
            native = [data for key, data in measure_native(path).items() if key.startswith("USB1:0:")]
            native.sort(key=lambda data: data["anchor"][1])
            pads = []
            for p in fp.pads:
                if p.number != "0":
                    continue
                _, start, end = drill_centerline(fp, p)
                pads.append({"pr36_hole": fmt_center(start, end),
                             "solver_hole": xy(drill_geometry(fp, p)),
                             "solver_copper": xy(_pad_world_polygon_kicad(fp, p))})
            pads.sort(key=lambda data: data["pr36_hole"][1])
            for native_pad, project in zip(native, pads, strict=True):
                require(close(native_pad["anchor"], project["pr36_hole"]), "PR36 no longer correlates with native")
            summaries[name] = {"pcb_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                               "native": native, "project": pads}
        return summaries

    def fixture(out):
        oval = dict(num="1", type="thru_hole", shape="oval", x_rel_mm=-.47, y_rel_mm=.23, angle_rel_deg=37,
                    w_mm=2.2, h_mm=.8, drill_shape="oval", drill_mm=.3, drill_width_mm=1.4,
                    drill_height_mm=.3, drill_offset_mm=[.27, -.11], layers=["*.Cu"])
        components = [dict(refdes=ref, side=side, footprint_name="fixture", value="synthetic",
                           pads=[dict(oval, net=ref)])
                      for ref, side in (("J1", "top"), ("J2", "bottom"))]
        spec = {"board_outline_mm": {"width":18, "height":14}, "components": components,
                "nets": {"J1": [["J1", "1"]], "J2": [["J2", "1"]]}, "design_requirements": {}}
        placed = {"J1": (5, 5, 31), "J2": (11, 9, 31)}
        board, netclasses, net_to_class, _, outline = _build_blind_kicad_board(spec, placed)
        saved = out / "synth.kicad_pcb"
        board.to_file(str(saved))
        board = Board.from_file(str(saved))
        native = measure_native(saved)
        scene = assembly_scene(board, spec, placed)
        gerbers = out / "gerbers"
        _export_blind_gerbers(board, outline, {}, 14, gerbers)
        land = land_gate.audit_fabrication_lands(saved, gerbers, y_flip_mm=14)
        drills = audit_fabrication_drills(
            board, ExcellonFile.open(gerbers / "PTH.drl"), ExcellonFile.open(gerbers / "NPTH.drl"), y_flip_mm=14,
        )
        require(not drills["passed"], "expected PR36 drill rejection")
        front_geoms = _gerber_layer_union(gerbers / "F_Cu.gbr")[0].geoms
        dsn = out / "synth.dsn"
        board_to_dsn(board, dsn, netclasses, net_to_class, board_bounds_mm=(0, 0, 18, 14), exact_pad_shapes=True)
        dsn_text = dsn.read_text()
        rows = {}
        for fp, comp in zip(board.footprints, components, strict=True):
            ref = fp.properties["Reference"]
            pad, = fp.pads
            measured = native[f"{ref}:1:0"]
            _, start, end = drill_centerline(fp, pad)
            pr_hole = fmt_center(start, end)
            solver_hole = xy(drill_geometry(fp, pad))
            solver_copper = xy(_pad_world_polygon_kicad(fp, pad))
            scene_pad, = [row for row in scene["pads"] if row["refdes"] == ref]
            scene_land = xy(Polygon(scene_pad["polygon"]))
            scene_hole = min([[row["x"], row["y"]] for row in scene["holes"]],
                             key=lambda xy: abs(xy[0] - measured["anchor"][0]))
            scene_hole = [round(value, 6) for value in scene_hole]
            cam_copper = min([xy(g) for g in front_geoms], key=lambda pt: abs(pt[0] - measured["anchor"][0]))
            cam_copper[1] = round(14 - cam_copper[1], 6)
            occupancy = local_occupancy(comp, comp["side"]).rotate(placed[ref][2]).translate(*placed[ref][:2])
            matches = re.findall(r'\(pin\s+[^\r\n]+\s+(-?\d+)\s+(-?\d+)\)', dsn_text)
            px, py = (int(v) / 1000 for v in matches[list(placed).index(ref)])
            fx, fy = placed[ref][:2]
            dsn_pin = [round(fx + px, 6), round(fy - py, 6)]
            require(close(pr_hole, measured["anchor"]) and close(scene_land, solver_copper)
                    and close(scene_hole, solver_hole) and close(cam_copper, solver_copper)
                    and close(dsn_pin, solver_copper, 0.0011), "unexpected solver geometry or scene")
            require(not close(solver_hole, measured["anchor"]) and not close(solver_copper, measured["copper"]),
                    "expected offset probes to distinguish the two interpretations")
            rows[ref] = {"native": measured, "pr36_hole": pr_hole, "solver_hole": solver_hole,
                         "solver_copper": solver_copper, "solver_cam_copper": cam_copper,
                         "browser_hole": scene_hole, "browser_copper": scene_land,
                         "dsn_pin_and_land_center": dsn_pin, "occupancy_copper": xy(occupancy.copper),
                         "occupancy_hole": xy(occupancy.holes)}
        return {"rotated_land_gate_incorrect_CAM": land["status"],
                "rotated_land_gate_findings": {layer: group["findings"] for layer, group in land["layers"].items()},
                "pr36_drill_gate_incorrect_CAM": drills,
                "rows": rows}

    def short_control(out):
        land, opp = "P1", "S1"
        drilled = dict(num="1", net="GND", type="thru_hole", shape="circle", x_rel_mm=0, y_rel_mm=0,
                       w_mm=1, h_mm=1, drill_mm=.2, drill_offset_mm=[.25, 0], layers=["*.Cu"])
        smd = dict(num="1", net="OTHER", type="smd", shape="rect", x_rel_mm=0, y_rel_mm=0,
                   w_mm=.2, h_mm=.2, layers=["F.Cu"])
        parts = [dict(refdes=name, value="synthetic", pads=[p]) for name, p in ((land, drilled), (opp, smd))]
        spec = {"board_outline_mm": {"width":12, "height":12}, "components": parts,
                "nets": {"GND": [[land, "1"]], "OTHER": [[opp, "1"]]}, "design_requirements": {}}
        poses = {land: (5, 5, 0), opp: (5.69, 5, 0)}
        board, _, _, _, outline = _build_blind_kicad_board(spec, poses)
        saved = out / "short.kicad_pcb"
        board.to_file(str(saved))
        solver_cam = out / "solver-short"
        _export_blind_gerbers(board, outline, {}, 12, solver_cam)
        land_report = land_gate.audit_fabrication_lands(saved, solver_cam, y_flip_mm=12)
        require(land_report["status"] == "PASS", f"expected legacy land false acceptance: {land_report}")
        native_drc_path = out / "native-drc.json"
        subprocess.run(["kicad-cli", "pcb", "drc", "--format", "json", "-o",
                        str(native_drc_path), str(saved)], check=True, capture_output=True, text=True)
        drc = json.loads(native_drc_path.read_text())
        native_shorts = [row for row in drc["violations"] if row["type"] == "shorting_items"]
        lvs_raw = _check_kicad_drc_and_lvs(saved)
        lvs_general = audit_general_board(Board.from_file(str(saved)), spec, poses, [])
        native_cam = out / "native-short"
        native_cam.mkdir()
        subprocess.run(["kicad-cli", "pcb", "export", "gerbers", "--layers", "F.Cu",
                        "-o", str(native_cam), str(saved)], check=True, capture_output=True, text=True)
        native_area = _gerber_layer_union(next(native_cam.glob("*.gtl")))[0].area
        require(not lvs_raw["lvs_shorts"] and not lvs_general["lvs_shorts"] and native_shorts,
                f"expected native-only short. Native DRC result: {drc['violations']}")
        return {"native_shorts": native_shorts, "native_gerber_fcu_area_mm2": native_area,
                "incorrect_solver_cam_land_gate": land_report["status"],
                "raw_lvs_shorts": lvs_raw["lvs_shorts"], "general_lvs_shorts": lvs_general["lvs_shorts"]}

    with TemporaryDirectory(prefix="pad-offset-replay-", dir="/dev/shm") as scratch:
        out = Path(scratch)
        result = {"sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                  "land_gate_development_head": land_gate_head,
                  "native_version": subprocess.check_output(["kicad-cli", "version"], text=True).strip(),
                  "case5": case5(), "synth_rotated": fixture(out), "synth_short": short_control(out)}
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    if sys.argv[1] == "--native":
        print(json.dumps(read_native(Path(sys.argv[2]))))
    else:
        main(Path(sys.argv[1]), Path(sys.argv[2]))
