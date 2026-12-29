"""Focused unit tests for Phase 1C gates, checkpointing, and plugs."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.brditems import LayerToken, Segment, Via
from kiutils.items.common import Net, Position
from kiutils.items.zones import FilledPolygon, Zone

from cloud_pcb.general_solver.optimization import (
    NPTH_TRACKS_GATE,
    _fabrication_land_evidence,
    compare_candidate,
    digest,
    report_metrics,
    triage,
)
from cloud_pcb.verify_gate.fabrication_lands import PLATED_LANDS_GATE
from cloud_pcb.verify_gate.gerber_drc import COPPER_LAYERS
from cloud_pcb.verify_gate.npth_tracks import (
    NPTH_CLEARANCE_MM,
    NPTH_CLEARANCE_POLICY,
    audit_npth_tracks,
    audit_npth_tracks_with_watch,
)
from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical
from cloud_pcb.verify_gate.terminal_inventory import (
    _COPPER_LAYERS as TERMINAL_COPPER_LAYERS,
    read_terminal_board,
)
from scripts import optimize_pcb as workflow
from tests.test_optimization_workflow import (
    measurement,
    report,
    stub_measure_drills,
    supply_spec,
    write_stub_solver_outputs,
)


def _board_with_npth(tmp_path: Path, name: str, track_y: float, *, add_hole: bool = True) -> Path:
    board = Board.create_new()
    board.layers[1:1] = [
        LayerToken(ordinal=1, name="In1.Cu", type="power"),
        LayerToken(ordinal=2, name="In2.Cu", type="power"),
    ]
    board.nets = [Net(0, ""), Net(1, "SIG")]
    if add_hole:
        fp = Footprint(entryName="Hole", position=Position(X=5, Y=5), properties={"Reference": "H1"})
        fp.pads = [Pad(number="", type="np_thru_hole", shape="circle", position=Position(X=0, Y=0),
                       size=Position(X=2.0, Y=2.0), drill=DrillDefinition(diameter=2.0), layers=["*.Cu", "*.Mask"])]
        board.footprints.append(fp)
    board.traceItems.append(
        Segment(start=Position(X=2, Y=track_y), end=Position(X=8, Y=track_y), width=0.2, layer="F.Cu", net=1,
                tstamp="12345678-1234-4321-1234-123456789abc")
    )
    path = tmp_path / name
    board.to_file(str(path))
    return path


def _ref_pour_entry(*, baseline_area=10.0, candidate_area=10.0, base_prio=None, cand_prio=None):
    row = dict(
        status="MEASURED",
        baseline_status="MEASURED",
        candidate_status="MEASURED",
        baseline_area_mm2=baseline_area,
        candidate_area_mm2=candidate_area,
        change_mm2=round(candidate_area - baseline_area, 6),
    )
    if base_prio is not None or cand_prio is not None:
        row["refill_priority"] = dict(
            baseline=base_prio or {"status": "NO_TIES", "ties": [], "issues": []},
            candidate=cand_prio or {"status": "NO_TIES", "ties": [], "issues": []},
        )
    return dict(status="MEASURED", net="GND", issues=[], baseline_issues=[], candidate_issues=[], layers={"In1.Cu": row})


def _npth_metrics(*violations, status=None, not_applicable=False, issues=()):
    m = measurement()
    viols = list(violations)
    st = status or ("FAIL" if viols else ("UNKNOWN" if not_applicable else "PASS"))
    m["npth_tracks"] = dict(
        status=st,
        policy=NPTH_CLEARANCE_POLICY,
        not_applicable=not_applicable,
        required_mm=NPTH_CLEARANCE_MM,
        measured_min_mm=min((v["clearance_mm"] for v in viols), default=None if not_applicable else 1.0),
        holes=0 if not_applicable else 1,
        segments=1,
        violations=viols,
        issues=list(issues),
        raw_overlap_count=sum(1 for v in viols if v["clearance_mm"] <= 0.0),
    )
    if st == "FAIL":
        m["failed_gates"].append(NPTH_TRACKS_GATE)
    return m


def _v(x: float, layer: str, gap: float) -> dict:
    return dict(drill_axis_mm=[[x, 5.0]], layer=layer, clearance_mm=gap, diameter_mm=2.0, width_mm=0.2,
                footprint_index=0, pad_index=0, segment_index=0, start_mm=[0, 0], end_mm=[1, 0])


# --- #23 fabrication_lands ---
def test_fabrication_land_evidence_and_veto():
    audit_a = dict(status="PASS", passed=True, y_flip_mm=20.0, sha256={"/a/routed.kicad_pcb": "1"}, layers={})
    audit_b = dict(status="PASS", passed=True, y_flip_mm=20.0, sha256={"/b/routed.kicad_pcb": "1"}, layers={})
    assert _fabrication_land_evidence(audit_a) == _fabrication_land_evidence(audit_b)
    with pytest.raises(ValueError, match="duplicate"):
        _fabrication_land_evidence(dict(audit_a, sha256={"/a/x.gbr": "1", "/b/x.gbr": "2"}))

    # Candidate missing land report fails closed when require_land_report=True.
    missing = report_metrics(report(), None, None, require_land_report=True)
    assert PLATED_LANDS_GATE in missing["failed_gates"]
    assert missing["evidence_errors"]

    # Candidate PASS may beat legacy baseline FAIL (no Epoch v2 deadlock).
    before = measurement(opens=1, unrouted=1)
    before["fabrication_lands"] = dict(status="FAIL", passed=False, layers={})
    after = measurement()
    after["fabrication_lands"] = dict(status="PASS", passed=True, layers={})
    assert compare_candidate({"c": before}, {"c": after}, full_suite=True, tests_passed=True)["eligible_for_baseline"]

    # Candidate FAIL vetoes promotion.
    bad = measurement()
    bad["fabrication_lands"] = dict(status="FAIL", passed=False, layers={"In1.Cu": {"findings": [{"reason": "missing_land"}]}})
    dec = compare_candidate({"c": before}, {"c": bad}, full_suite=True, tests_passed=True)
    assert not dec["eligible_for_baseline"] and any("fabrication lands" in i["reason"] for i in dec["invalid"])
    assert any(item["category"] == "fabrication_lands" and item["priority"] == 0 for item in triage("c", report(), bad, []))


# --- #24 verify_checkpoint_copper ---
def test_verify_checkpoint_copper_guards_exact_board_and_four_layers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    out = tmp_path / "case1"
    out.mkdir()
    write_stub_solver_outputs(out, "(kicad_pcb)\n")
    arts = workflow.case_artifacts(out)
    copper = [out / "gerbers" / (layer.replace(".", "_") + ".gbr") for layer in COPPER_LAYERS]
    audit = {"sha256": {str(p): digest(p) for p in (out / "routed.kicad_pcb", *copper)}}
    workflow.verify_checkpoint_copper(out, audit, arts)

    # Mutate In1_Cu after audit.
    copper[1].write_text("tampered\n")
    with pytest.raises(ValueError, match="candidate copper changed"):
        workflow.verify_checkpoint_copper(out, audit, workflow.case_artifacts(out))

    # Missing copper layer from audit sha256.
    incomplete = {"sha256": {str(p): digest(p) for p in (out / "routed.kicad_pcb", *copper[:3])}}
    with pytest.raises(ValueError, match="all four copper Gerbers"):
        workflow.verify_checkpoint_copper(out, incomplete, arts)


# --- #27 atomic pre-review checkpoint + #69 --no-promote reconciliation ---
def test_pre_review_checkpoint_recovery_and_no_promote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    monkeypatch.setattr(workflow, "STATE", tmp_path / "artifacts/optimization/state.json")
    source = tmp_path / "source.py"
    source.write_text("v1\n")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(supply_spec()))
    old_manifest = tmp_path / "old_manifest.json"
    old_manifest.write_text(json.dumps({"status": "frozen", "cases": []}))
    old_ptr = {"format": "optimization_round", "manifest": old_manifest.name, "sha256": digest(old_manifest)}
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({
        "schema_version": 1, "baseline": old_ptr,
        "cases": [{"id": "case1", "split": "regression", "spec": spec.name, "spec_sha256": digest(spec)}],
    }))
    fake_rt = {
        "python": "3.12", "platform": "linux", "python_executable_sha256": "a" * 64,
        "python_packages_sha256": "b" * 64,
        "solver_executables_sha256": {"python": "c" * 64, "fastroute": None, "freerouting-cli": None},
        "toolchain": {k: {"present": False, "path": None, "version": None, "sha256": None}
                      for k in ("node", "chromium", "ngspice", "kicad-cli")},
    }
    monkeypatch.setattr(workflow, "source_snapshot", lambda _: {source.name: digest(source), suite.name: digest(suite)})
    monkeypatch.setattr(workflow, "baseline_measurements", lambda *_: (
        {"case1": measurement(opens=1, unrouted=1)}, {}, {"case1": {"artifact_directory": "historical"}},
    ))
    monkeypatch.setattr(workflow, "report_metrics", stub_measure_drills)
    monkeypatch.setattr(workflow, "round_runtime", lambda: fake_rt)
    monkeypatch.setattr(workflow, "round_reference_pours", lambda *_: {
        "status": "UNKNOWN", "net": None, "layers": {},
        "issues": ["Baseline missing"], "baseline_issues": ["Baseline missing"], "candidate_issues": [],
    })
    calls = []

    def run_child(argv, log, _timeout):
        calls.append(argv[2])
        log.write_text("1 passed in 0.01s\n")
        if argv[2] != "pytest":
            write_stub_solver_outputs(log.parent, "(kicad_pcb)\n")
        return 0

    monkeypatch.setattr(workflow, "sourced_process", run_child)

    # First attempt: browser crashes during review after solver succeeded.
    def boom(_out):
        raise RuntimeError("browser crashed")

    monkeypatch.setattr(workflow, "inspect_browser", boom)
    args1 = SimpleNamespace(suite=suite, cases="all", label="attempt-one", hypothesis="h",
                            case_timeout=10, variant="stable", no_promote=True)
    assert workflow.run_round(args1) == 1
    assert calls == ["pytest", "cloud_pcb.general_solver.run_blind"]
    donor = next((tmp_path / "artifacts/optimization/runs").iterdir())
    donor_manifest = json.loads((donor / "manifest.json").read_text())
    assert donor_manifest["cases"][0]["status"] == "failed"
    assert donor_manifest["cases"][0]["solver_returncode"] == 0
    assert donor_manifest["cases"][0]["solver_artifacts"]
    assert not workflow.STATE.exists()
    assert not (tmp_path / "artifacts/optimization/last_run.json").exists()

    # Second attempt: resume from failed-with-solver_artifacts checkpoint; solver is NOT re-run.
    calls.clear()
    monkeypatch.setattr(workflow, "inspect_browser", lambda _: {"passed": True})
    args2 = SimpleNamespace(suite=suite, cases="all", label="attempt-two", hypothesis="h",
                            case_timeout=10, variant="stable", resume_from=donor, no_promote=True)
    assert workflow.run_round(args2) == 0
    assert calls == ["pytest"]
    assert not workflow.STATE.exists()
    assert not (tmp_path / "artifacts/optimization/last_run.json").exists()


# --- #31 + #62 reference_pours & refill_priority ---
def test_reference_pours_refill_priority_veto_and_preexisting_tie():
    tie_old = {"status": "TIED", "ties": [{"other_net": "VCC", "priority": 0, "overlap_mm2": 1.0, "bounds_xyxy_mm": [0, 0, 1, 1]}], "issues": []}
    tie_same = {"status": "TIED", "ties": [{"other_net": "VCC", "priority": 0, "overlap_mm2": 1.0, "bounds_xyxy_mm": [0, 0, 1, 1]}], "issues": []}
    tie_worse = {"status": "TIED", "ties": [{"other_net": "VCC", "priority": 0, "overlap_mm2": 1.5, "bounds_xyxy_mm": [0, 0, 1, 1.5]}], "issues": []}
    tie_new = {"status": "TIED", "ties": [{"other_net": "AVDD", "priority": 0, "overlap_mm2": 0.2, "bounds_xyxy_mm": [2, 2, 3, 3]}], "issues": []}
    base, cand = measurement(opens=1, unrouted=1), measurement()

    # Pre-existing tie is flagged explicitly and does NOT deadlock promotion.
    d_same = compare_candidate({"c": base}, {"c": cand}, full_suite=True, tests_passed=True,
                               reference_pours={"c": _ref_pour_entry(base_prio=tie_old, cand_prio=tie_same)})
    assert d_same["eligible_for_baseline"] is True
    assert len(d_same["preexisting_refill_priority_ties"]) == 1

    # Increased overlap or new tie vetoes promotion.
    for bad_prio in (tie_worse, tie_new):
        d = compare_candidate({"c": base}, {"c": cand}, full_suite=True, tests_passed=True,
                              reference_pours={"c": _ref_pour_entry(base_prio=tie_old, cand_prio=bad_prio)})
        assert not d["eligible_for_baseline"]
        assert any(r["metric"] == "refill_priority_overlap_mm2" for r in d["regressions"])

    # Candidate UNKNOWN priority vetoes when baseline wasn't identically UNKNOWN.
    d_unk = compare_candidate({"c": base}, {"c": cand}, full_suite=True, tests_passed=True,
                              reference_pours={"c": _ref_pour_entry(cand_prio={"status": "UNKNOWN", "ties": [], "issues": ["bad"]})})
    assert not d_unk["eligible_for_baseline"] and d_unk["invalid"]

    # Matching pre-existing UNKNOWN refill_priority (e.g. case11 POWER_island) does NOT deadlock.
    unk_a = {"status": "UNKNOWN", "ties": [], "issues": ["POWER_island: expected one exterior with optional cutouts"]}
    unk_b = {"status": "UNKNOWN", "ties": [], "issues": ["POWER_island: expected one exterior with optional cutouts"]}
    d_same_unk = compare_candidate({"c": base}, {"c": cand}, full_suite=True, tests_passed=True,
                                   reference_pours={"c": _ref_pour_entry(base_prio=unk_a, cand_prio=unk_b)})
    assert d_same_unk["eligible_for_baseline"] is True and not d_same_unk["invalid"]
    assert any(u.get("refill_priority_status") == "UNKNOWN" for u in d_same_unk["reference_copper_unknown"])

    # Different or empty UNKNOWN issue vetoes even when baseline was UNKNOWN.
    for changed_unk in ({"status": "UNKNOWN", "ties": [], "issues": ["other"]}, {"status": "UNKNOWN", "ties": [], "issues": []}):
        d_diff_unk = compare_candidate({"c": base}, {"c": cand}, full_suite=True, tests_passed=True,
                                       reference_pours={"c": _ref_pour_entry(base_prio=unk_a, cand_prio=changed_unk)})
        assert not d_diff_unk["eligible_for_baseline"] and d_diff_unk["invalid"]

    # Area loss vetoes.
    d_loss = compare_candidate({"c": base}, {"c": cand}, full_suite=True, tests_passed=True,
                               reference_pours={"c": _ref_pour_entry(baseline_area=10.0, candidate_area=9.999)})
    assert not d_loss["eligible_for_baseline"]
    assert any(r["metric"] == "reference_copper_area_mm2" for r in d_loss["regressions"])


def test_round_reference_pours_checks_candidate_when_baseline_unreadable(tmp_path: Path):
    after = tmp_path / "after.kicad_pcb"
    pcb = Board(version="20240108", generator="pcbnew", nets=[Net(number=1, name="GND")], zones=[
        Zone(net=1, netName="GND", layers=["F.Cu"], filledPolygons=[
            FilledPolygon(layer="F.Cu", coordinates=[Position(X=x, Y=y) for x, y in ((0, 0), (4, 0), (4, 2), (0, 2))])
        ])
    ])
    pcb.to_file(str(after))
    res = workflow.round_reference_pours(tmp_path / "missing.kicad_pcb", after)
    assert res["status"] == "UNKNOWN"
    assert res["baseline_issues"] and not res["candidate_issues"]
    assert res["layers"]["F.Cu"]["baseline_status"] == "UNKNOWN"
    assert res["layers"]["F.Cu"]["candidate_status"] == "MEASURED"


# --- npth_tracks live gating & watch tiers ---
def test_npth_watch_tiers_and_hole_layer_keyed_veto(tmp_path: Path):
    # Track y=6.42 -> center dist=1.42, radii=1.0+0.1=1.1 -> edge gap=0.32 (>=0.25, >=0.30, <0.50).
    p_watch = _board_with_npth(tmp_path, "watch.kicad_pcb", track_y=6.42)
    plain = audit_npth_tracks(p_watch, NPTH_CLEARANCE_MM)
    assert "watch_tiers" not in plain and plain["status"] == "PASS"
    watched = audit_npth_tracks_with_watch(p_watch, NPTH_CLEARANCE_MM)
    assert watched["status"] == "PASS"
    assert watched["watch_tiers"]["0.30"]["violation_count"] == 0
    assert watched["watch_tiers"]["0.50"]["violation_count"] == 1

    # No-NPTH board is marked not_applicable in report_metrics without evidence_errors.
    p_nohole = _board_with_npth(tmp_path, "nohole.kicad_pcb", track_y=6.0, add_hole=False)
    m_na = report_metrics(report(), p_nohole, None, verify_npth_tracks=True)
    assert m_na["npth_tracks"]["not_applicable"] is True
    assert m_na["npth_tracks"]["policy"] == NPTH_CLEARANCE_POLICY
    assert not m_na["evidence_errors"]

    # Migration to a new (drill_axis_mm, layer) pair vetoes even if gap improves.
    b_old = _npth_metrics(_v(5.0, "F.Cu", 0.10))
    b_migrated = _npth_metrics(_v(10.0, "B.Cu", 0.20))
    d_mig = compare_candidate({"c": b_old}, {"c": b_migrated}, full_suite=True, tests_passed=True)
    assert not d_mig["eligible_for_baseline"]
    assert any(r["metric"] == "npth_track_violation" and r["layer"] == "B.Cu" for r in d_mig["regressions"])

    # Reversed oval slot endpoints canonicalize to the same hole/layer key.
    slot_a = dict(_v(5.0, "F.Cu", 0.10), drill_axis_mm=[[2.0, 5.0], [8.0, 5.0]])
    slot_b = dict(_v(5.0, "F.Cu", 0.10), drill_axis_mm=[[8.0, 5.0], [2.0, 5.0]])
    d_slot = compare_candidate({"c": _npth_metrics(slot_a)}, {"c": _npth_metrics(slot_b)}, full_suite=True, tests_passed=True)
    assert not d_slot["regressions"] and not d_slot["invalid"]

    # Worse gap on existing hole/layer pair vetoes; raw overlap sets raw_overlap=True & P0 triage.
    b_worse = _npth_metrics(_v(5.0, "F.Cu", -0.10))
    d_worse = compare_candidate({"c": b_old}, {"c": b_worse}, full_suite=True, tests_passed=True)
    assert not d_worse["eligible_for_baseline"]
    assert any(r["metric"] == "npth_track_clearance_mm" and r["raw_overlap"] is True for r in d_worse["regressions"])
    assert any(item["category"] == "npth_tracks" and item["priority"] == 0 for item in triage("c", report(), b_worse, []))
    assert any(item["category"] == "npth_tracks" and item["priority"] == 1 for item in triage("c", report(), b_old, []))


# --- Metric-gaming / silent-skip plugs ---
def test_unknown_differential_and_incomplete_cap_distance_plugs():
    # Identical pre-existing UNKNOWN differential pair goes to differential_unknown (no Epoch v2 deadlock).
    unk_pair = {"pos_net": "p+", "neg_net": "p-", "max_skew_mm": None, "status": "UNKNOWN",
                "reason": "distinct pair nets and a finite non-negative skew limit are required", "reason_code": None}
    before_dp = measurement(opens=1, unrouted=1)
    before_dp["differential_paths"] = {"pairs": [dict(unk_pair)]}
    after_dp = measurement()
    after_dp["differential_paths"] = {"pairs": [dict(unk_pair)]}
    dec_same = compare_candidate({"c": before_dp}, {"c": after_dp}, full_suite=True, tests_passed=True)
    assert dec_same["eligible_for_baseline"] is True and not dec_same["invalid"]
    assert len(dec_same["differential_unknown"]) == 1

    # Missing pair, changed UNKNOWN reason/reason_code/max_skew_mm, PASS->UNKNOWN all fail closed.
    for bad_after_pairs in (
        [],
        [dict(unk_pair, reason="different")],
        [dict(unk_pair, reason_code="missing_net")],
        [dict(unk_pair, max_skew_mm=0.2)],
    ):
        cand_bad = measurement()
        cand_bad["differential_paths"] = {"pairs": bad_after_pairs}
        dec_bad = compare_candidate({"c": before_dp}, {"c": cand_bad}, full_suite=True, tests_passed=True)
        assert not dec_bad["eligible_for_baseline"] and dec_bad["invalid"]

    # UNKNOWN -> FAIL is a regression; UNKNOWN -> PASS (same max_skew_mm) is an improvement.
    b_lim = measurement(opens=1, unrouted=1)
    b_lim["differential_paths"] = {"pairs": [{"pos_net": "p+", "neg_net": "p-", "max_skew_mm": 0.2, "status": "UNKNOWN", "reason": "open"}]}
    a_fail = measurement()
    a_fail["differential_paths"] = {"pairs": [{"pos_net": "p+", "neg_net": "p-", "max_skew_mm": 0.2, "status": "FAIL"}]}
    dec_fail = compare_candidate({"c": b_lim}, {"c": a_fail}, full_suite=True, tests_passed=True)
    assert not dec_fail["eligible_for_baseline"]
    assert any(r["metric"] == "differential_skew_status" for r in dec_fail["regressions"])

    a_pass = measurement()
    a_pass["differential_paths"] = {"pairs": [{"pos_net": "p+", "neg_net": "p-", "max_skew_mm": 0.2, "status": "PASS"}]}
    dec_pass = compare_candidate({"c": b_lim}, {"c": a_pass}, full_suite=True, tests_passed=True)
    assert dec_pass["eligible_for_baseline"]
    assert any(i["metric"] == "differential_skew_status" for i in dec_pass["improvements"])

    # PASS -> UNKNOWN and FAIL -> UNKNOWN fail closed to invalid.
    for prev_status in ("PASS", "FAIL"):
        b_known = measurement()
        b_known["differential_paths"] = {"pairs": [{"pos_net": "p+", "neg_net": "p-", "max_skew_mm": 0.2, "status": prev_status, "skew_interval_mm": [0.1, 0.1]}]}
        a_unk = measurement()
        a_unk["differential_paths"] = {"pairs": [{"pos_net": "p+", "neg_net": "p-", "max_skew_mm": 0.2, "status": "UNKNOWN", "reason": "lost"}]}
        dec_lost = compare_candidate({"c": b_known}, {"c": a_unk}, full_suite=True, tests_passed=True)
        assert not dec_lost["eligible_for_baseline"] and dec_lost["invalid"]

    # cap_distance_mm improvement is NOT rewarded while opens > 0 or unrouted > 0.
    b_inc = measurement(opens=1, unrouted=1)
    a_inc = measurement(opens=1, unrouted=1)
    a_inc["values"]["cap_distance_mm"] = 0.5
    d_inc = compare_candidate({"c": b_inc}, {"c": a_inc}, full_suite=True, tests_passed=True)
    assert not d_inc["improvements"] and not d_inc["eligible_for_baseline"]

    # Complete connectivity STILL rewards cap_distance_mm improvement.
    b_ok = measurement()
    a_ok = measurement()
    a_ok["values"]["cap_distance_mm"] = 2.0
    d_ok = compare_candidate({"c": b_ok}, {"c": a_ok}, full_suite=True, tests_passed=True)
    assert d_ok["eligible_for_baseline"] and any(i["metric"] == "cap_distance_mm" for i in d_ok["improvements"])


# --- #23 & #33 follow-ups ---
def test_terminal_reader_wired_and_mixed_reference_rejected(tmp_path: Path):
    assert "F&B.Cu" in TERMINAL_COPPER_LAYERS
    pcb = tmp_path / "bad.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20211014) (generator pcbnew) '
        '(layers (0 "F.Cu" signal) (31 "B.Cu" signal)) (net 0 "") (net 1 "SIG") '
        '(footprint "M" (layer "F.Cu") (at 0 0) (property "Reference" "U1") (property "reference" "U1") '
        '(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "SIG"))))'
    )
    with pytest.raises(ValueError, match="repeated saved footprint reference property"):
        read_terminal_board(pcb)
    spec = {"nets": {"SIG": [["U1", "1"]]}, "components": [{"refdes": "U1", "pads": [{"num": "1", "net": "SIG"}]}]}
    metrics = report_metrics(report(), pcb, spec)
    assert "terminal_inventory_matches" in metrics["failed_gates"]
    assert any("strict terminal reader" in e for e in metrics["evidence_errors"])


def test_no_promote_invalidation_updates_skip_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    monkeypatch.setattr(workflow, "STATE", tmp_path / "artifacts/optimization/state.json")
    source = tmp_path / "source.py"
    source.write_text("v1\n")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(supply_spec()))
    old_manifest = tmp_path / "old_manifest.json"
    old_manifest.write_text(json.dumps({"status": "frozen", "cases": []}))
    old_ptr = {"format": "optimization_round", "manifest": old_manifest.name, "sha256": digest(old_manifest)}
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({
        "schema_version": 1, "baseline": old_ptr,
        "cases": [{"id": "board", "split": "regression", "spec": spec.name, "spec_sha256": digest(spec)}],
    }))
    monkeypatch.setattr(workflow, "source_snapshot", lambda _: {source.name: digest(source)})
    monkeypatch.setattr(workflow, "baseline_measurements", lambda *_: (
        {"board": measurement(opens=1, unrouted=1)}, {}, {"board": {"artifact_directory": "historical"}},
    ))
    monkeypatch.setattr(workflow, "report_metrics", stub_measure_drills)
    monkeypatch.setattr(workflow, "inspect_browser", lambda _: {"passed": True})
    monkeypatch.setattr(workflow, "round_reference_pours", lambda *_: {
        "status": "UNKNOWN", "net": None, "layers": {},
        "issues": ["Baseline missing"], "baseline_issues": ["Baseline missing"], "candidate_issues": [],
    })
    monkeypatch.setattr(workflow, "round_runtime", lambda: {
        "python": "3.12", "platform": "linux", "python_executable_sha256": "a" * 64,
        "python_packages_sha256": "b" * 64,
        "solver_executables_sha256": {"python": "c" * 64, "fastroute": None, "freerouting-cli": None},
        "toolchain": {k: {"present": False, "path": None, "version": None, "sha256": None}
                      for k in ("node", "chromium", "ngspice", "kicad-cli")},
    })

    def run_child(argv, log, _timeout):
        log.write_text("1 passed in 0.01s\n")
        if argv[2] != "pytest":
            write_stub_solver_outputs(log.parent, "(kicad_pcb)\n")
        return 0

    real_write_review = workflow.write_review

    def corrupt_after_review(directory, result):
        real_write_review(directory, result)
        if result["status"] == "complete":
            (directory / "board/routed.kicad_pcb").write_text("tampered\n")

    monkeypatch.setattr(workflow, "sourced_process", run_child)
    monkeypatch.setattr(workflow, "write_review", corrupt_after_review)
    args = SimpleNamespace(suite=suite, cases="all", label="inv-nopromote", hypothesis="h",
                           case_timeout=10, variant="stable", no_promote=True)
    assert workflow.run_round(args) == 1
    run_dir = next((tmp_path / "artifacts/optimization/runs").iterdir())
    manifest = json.loads((run_dir / "manifest.json").read_text())
    result = json.loads((run_dir / "result.json").read_text())
    assert manifest["status"] == result["status"] == "invalidated"
    assert manifest["promotion_skipped_reason"] == result["promotion_skipped_reason"] == "invalidated"
    finish = [json.loads(ln) for ln in capsys.readouterr().out.splitlines() if "round_finish" in ln][-1]
    assert finish["promotion_skipped_reason"] == "invalidated"


def test_resolve_chromium_binary_prefers_headless_shell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    shell = tmp_path / "chromium_headless_shell-1194/chrome-linux/headless_shell"
    shell.parent.mkdir(parents=True)
    shell.write_text("#!/usr/bin/env bash\necho Chromium 141.0.test\n")
    shell.chmod(0o755)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    resolved = workflow._resolve_chromium_binary()
    assert resolved == str(shell)
    assert workflow.round_runtime()["toolchain"]["chromium"]["sha256"] == digest(shell)


# --- #68 Epoch v1 nominal claim-vs-claim parity retained ---
def test_serialized_electrical_keeps_nominal_claim_parity_on_npth_cut():
    board = Board.create_new()
    board.layers[1:1] = [LayerToken(ordinal=1, name="In1.Cu", type="power"), LayerToken(ordinal=2, name="In2.Cu", type="power")]
    board.nets = [Net(0, ""), Net(1, "SIG")]
    fp1 = Footprint(entryName="T1", position=Position(X=2, Y=5), properties={"Reference": "R1"}, pads=[
        Pad(number="1", type="smd", shape="rect", position=Position(X=0, Y=0), size=Position(X=0.6, Y=0.6), layers=["F.Cu"], net=Net(1, "SIG")),
    ])
    fp2 = Footprint(entryName="T2", position=Position(X=8, Y=5), properties={"Reference": "R2"}, pads=[
        Pad(number="1", type="smd", shape="rect", position=Position(X=0, Y=0), size=Position(X=0.6, Y=0.6), layers=["F.Cu"], net=Net(1, "SIG")),
    ])
    hole = Footprint(entryName="H", position=Position(X=5, Y=5), properties={"Reference": "H1"}, pads=[
        Pad(number="", type="np_thru_hole", shape="circle", position=Position(X=0, Y=0), size=Position(X=2.0, Y=2.0),
            drill=DrillDefinition(diameter=2.0), layers=["*.Cu", "*.Mask"]),
    ])
    board.footprints = [fp1, fp2, hole]
    board.traceItems = [Segment(start=Position(X=2, Y=5), end=Position(X=8, Y=5), width=0.2, layer="F.Cu", net=1)]
    claimed_nominal = {"lvs_opens": [], "lvs_shorts": [], "via_in_pad_violations": []}
    res = recheck_electrical(board, claimed_nominal)
    assert res["mismatches"] == []
    assert res["nominal_lvs_opens"] == []
    assert len(res["lvs_opens"]) == 1 and res["status"] == "FAIL"
