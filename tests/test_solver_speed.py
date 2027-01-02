"""Tests for solver speed improvements: Gerber caching, multi-worker dispatch, and FastRoute budget/cache."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from shapely.geometry import box

from cloud_pcb.general_solver import run_blind
from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate import fabrication_lands, gerber_drc
from scripts import optimize_pcb as workflow


def _minimal_gerber(x_nm: int, y_nm: int, d_mm: str = "0.80000") -> str:
    return "\n".join(
        [
            "%MOMM*%",
            "%FSLAX45Y45*%",
            "%IPPOS*%",
            f"%ADD10C,{d_mm}*%",
            "%LPD*%",
            "D10*",
            f"X{x_nm}Y{y_nm}D03*",
            "M02*",
            "",
        ]
    )


def test_gerber_layer_union_cache_hit_and_invalidation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gerber_drc.clear_gerber_layer_union_cache()
    gbr = tmp_path / "F_Cu.gbr"
    gbr.write_text(_minimal_gerber(100000, 100000, "0.80000"), encoding="utf-8")

    open_calls = 0
    real_open = gerber_drc.GbGerberFile.open

    def counting_open(path: Path):
        nonlocal open_calls
        open_calls += 1
        return real_open(path)

    monkeypatch.setattr(gerber_drc.GbGerberFile, "open", counting_open)

    copper1, flashes1, widths1 = gerber_drc._gerber_layer_union(gbr)
    assert open_calls == 1
    assert len(flashes1) == 1
    assert widths1 == []

    # Cache hit: no reopen, mutating returned lists does not corrupt cache.
    flashes1.clear()
    copper2, flashes2, widths2 = gerber_drc._gerber_layer_union(gbr)
    assert open_calls == 1
    assert copper2.equals(copper1)
    assert len(flashes2) == 1
    assert widths2 == []

    # Requesting circle_lands on an entry cached without them recomputes once, then hits cache.
    lands1: list[gerber_drc.CircularLand] = []
    gerber_drc._gerber_layer_union(gbr, circle_lands=lands1)
    assert open_calls == 2
    assert len(lands1) == 1

    lands2: list[gerber_drc.CircularLand] = []
    gerber_drc._gerber_layer_union(gbr, circle_lands=lands2)
    assert open_calls == 2
    assert lands2 == lands1

    # Size change automatically invalidates cache.
    gbr.write_text(_minimal_gerber(100000, 100000, "1.20000") + "G04 extra*\n", encoding="utf-8")
    copper3, _, _ = gerber_drc._gerber_layer_union(gbr)
    assert open_calls == 3
    assert copper3.area > copper1.area

    # Same-size content change with updated mtime_ns automatically invalidates cache.
    old_stat = gbr.stat()
    same_size_text = _minimal_gerber(200000, 100000, "1.20000") + "G04 extra*\n"
    assert len(same_size_text) == old_stat.st_size
    gbr.write_text(same_size_text, encoding="utf-8")
    os.utime(gbr, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns + 50_000_000))
    copper4, _, _ = gerber_drc._gerber_layer_union(gbr)
    assert open_calls == 4
    assert abs(copper4.centroid.x - 2.0) < 1e-4

    gerber_drc.clear_gerber_layer_union_cache()


def test_artwork_cache_hit_mutation_safety_and_invalidation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fabrication_lands.clear_artwork_cache()
    text1 = _minimal_gerber(100000, 100000, "0.80000")
    text2 = _minimal_gerber(300000, 100000, "0.80000")

    parse_calls = 0
    real_from_string = fabrication_lands.GerberFile.from_string

    def counting_from_string(raw: str):
        nonlocal parse_calls
        parse_calls += 1
        return real_from_string(raw)

    monkeypatch.setattr(fabrication_lands.GerberFile, "from_string", counting_from_string)

    cands1, clears1, art1 = fabrication_lands._read_artwork(text1)
    assert parse_calls == 1
    assert len(cands1) == 1 and clears1 == []
    assert art1 is not None
    orig_len = len(art1.objects)
    # Simulate _rewrite_inner mutating returned artwork.objects.
    art1.objects.append(art1.objects[0])
    cands1.clear()

    cands2, _, art2 = fabrication_lands._read_artwork(text1)
    assert parse_calls == 1
    assert len(cands2) == 1
    assert art2 is not None and len(art2.objects) == orig_len

    # Internal no-copy path skips artwork deepcopy while still hitting cache.
    cands3, _, art3 = fabrication_lands._read_artwork(text1, _need_artwork=False)
    assert parse_calls == 1
    assert len(cands3) == 1 and art3 is None

    # Changed text invalidates cache.
    cands4, _, _ = fabrication_lands._read_artwork(text2)
    assert parse_calls == 2
    assert abs(cands4[0][2].centroid.x - 3.0) < 1e-4

    fabrication_lands.clear_artwork_cache()


def test_resolve_workers_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workflow.os, "cpu_count", lambda: 8)
    assert workflow._resolve_workers(None, 3) == 1
    assert workflow._resolve_workers(1, 3) == 1
    assert workflow._resolve_workers("2", 3) == 2
    assert workflow._resolve_workers(10, 3) == 3
    assert workflow._resolve_workers("auto", 6) == 4
    assert workflow._resolve_workers("auto", 2) == 2
    for bad in (0, -1, "0", "-2", "invalid", True, 1.5):
        with pytest.raises(ValueError):
            workflow._resolve_workers(bad, 3)


def _stub_measurement(case_id: str, opens: int = 0) -> dict:
    values = {
        "unrouted": 0,
        "opens": opens,
        "shorts": 0,
        "spacing": 0,
        "via_in_pad": 0,
        "gerber_failures": 0,
        "annular_failures": 0,
        "silk_overlap_mm2": 0.0,
        "edge_deficit_mm": 0.0,
        "rf_failures": 0,
        "mechanical_collisions": 0,
        "unverified_envelopes": 0,
        "ground_fill_deficit": 0.0,
        "cap_distance_mm": 1.0,
        "wirelength_mm": float(len(case_id)),
    }
    return {
        "evidence_errors": [],
        "values": values,
        "failed_gates": ["independent_lvs_opens_zero"] if opens else [],
        "hard_gates_passed": opens == 0,
        "fabrication_lands": {"sha256": {}, "passed": True, "status": "PASS"},
    }


def test_optimize_pcb_multi_worker_deterministic_order_and_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    monkeypatch.setattr(workflow, "STATE", tmp_path / "state.json")
    case_order = ["charlie", "alpha", "bravo"]
    delays = {"charlie": 0.08, "alpha": 0.04, "bravo": 0.01}

    source = tmp_path / "source.py"
    source.write_text("fixture", encoding="utf-8")
    old_manifest = tmp_path / "old_manifest.json"
    old_manifest.write_text(json.dumps({"status": "frozen", "cases": []}), encoding="utf-8")
    old_pointer = {"format": "optimization_round", "manifest": old_manifest.name, "sha256": digest(old_manifest)}
    workflow.STATE.write_text(json.dumps({"active_baseline": old_pointer, "history": []}), encoding="utf-8")

    suite_cases = []
    for cid in case_order:
        spec = tmp_path / f"{cid}.json"
        spec.write_text(json.dumps({"project_name": cid, "components": [], "nets": []}), encoding="utf-8")
        suite_cases.append({"id": cid, "split": "regression", "spec": spec.name, "spec_sha256": digest(spec)})
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({"schema_version": 1, "baseline": old_pointer, "cases": suite_cases}), encoding="utf-8")

    monkeypatch.setattr(workflow, "source_snapshot", lambda _: {source.name: digest(source)})
    monkeypatch.setattr(workflow, "round_runtime", lambda: {"python": "test"})
    monkeypatch.setattr(workflow, "verify_manifest", lambda *_, **__: {"status": "frozen", "cases": []})
    monkeypatch.setattr(workflow, "verify_checkpoint_copper", lambda *_, **__: None)
    monkeypatch.setattr(workflow, "input_conflicts", lambda *_: [])
    monkeypatch.setattr(
        workflow,
        "triage",
        lambda cid, *_: [{"id": f"t-{cid}", "case": cid, "priority": 2, "category": "info", "kind": "info", "title": cid}],
    )
    monkeypatch.setattr(
        workflow,
        "baseline_measurements",
        lambda *_, **__: (
            {cid: _stub_measurement(cid, opens=1) for cid in case_order},
            {},
            {cid: {"artifact_directory": "historical"} for cid in case_order},
        ),
    )
    monkeypatch.setattr(workflow, "inspect_browser", lambda *_: {"passed": True})
    monkeypatch.setattr(
        workflow,
        "round_reference_pours",
        lambda *_: {"status": "PASS", "net": "GND", "issues": [], "baseline_issues": [], "candidate_issues": [], "layers": {}},
    )
    monkeypatch.setattr(
        workflow,
        "report_metrics",
        lambda report, *_, **__: _stub_measurement(report["project_name"], opens=0),
    )
    monkeypatch.setattr(
        workflow,
        "compare_candidate",
        lambda *_, **__: {"eligible_for_baseline": False, "engineering_pass": True, "regressions": [], "improvements": []},
    )

    completion_order: list[str] = []

    def fake_sourced(argv, log, timeout):
        Path(log).write_text("1 passed\n", encoding="utf-8")
        if len(argv) >= 3 and argv[2] == "pytest":
            return 0
        outdir = Path(argv[argv.index("--outdir") + 1])
        cid = outdir.name
        time.sleep(delays[cid])
        completion_order.append(cid)
        for rel in workflow.SOLVER_OUTPUTS:
            target = outdir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if rel == "blind_run_report.json":
                target.write_text(
                    json.dumps({"project_name": cid, "gnd_pour_stats": {"fill_ratio": 0.9}, "electrical_derivations": []}),
                    encoding="utf-8",
                )
            else:
                target.write_text("ok", encoding="utf-8")
        return 0

    monkeypatch.setattr(workflow, "sourced_process", fake_sourced)

    def run_once(label: str, workers: int) -> tuple[dict, dict]:
        run_root = tmp_path / label
        run_root.mkdir()
        monkeypatch.setattr(workflow, "ROOT", run_root)
        monkeypatch.setattr(workflow, "STATE", run_root / "state.json")
        src = run_root / "source.py"
        src.write_text("fixture", encoding="utf-8")
        old_m = run_root / "old_manifest.json"
        old_m.write_text(json.dumps({"status": "frozen", "cases": []}), encoding="utf-8")
        old_ptr = {"format": "optimization_round", "manifest": old_m.name, "sha256": digest(old_m)}
        workflow.STATE.write_text(json.dumps({"active_baseline": old_ptr, "history": []}), encoding="utf-8")
        s_cases = []
        for cid in case_order:
            sp = run_root / f"{cid}.json"
            sp.write_text(json.dumps({"project_name": cid, "components": [], "nets": []}), encoding="utf-8")
            s_cases.append({"id": cid, "split": "regression", "spec": sp.name, "spec_sha256": digest(sp)})
        s_path = run_root / "suite.json"
        s_path.write_text(json.dumps({"schema_version": 1, "baseline": old_ptr, "cases": s_cases}), encoding="utf-8")
        monkeypatch.setattr(workflow, "source_snapshot", lambda _, _src=src: {_src.name: digest(_src)})

        completion_order.clear()
        args = SimpleNamespace(
            suite=s_path,
            label=label,
            hypothesis="worker parity test",
            cases="all",
            case_timeout=30,
            variant="stable",
            no_promote=True,
            workers=workers,
        )
        assert workflow.run_round(args) == 0
        run_dir = next((run_root / "artifacts/optimization/runs").glob(f"*-{label}"))
        return (
            json.loads((run_dir / "manifest.json").read_text(encoding="utf-8")),
            json.loads((run_dir / "result.json").read_text(encoding="utf-8")),
        )

    m1, r1 = run_once("seq", 1)
    seq_completion = list(completion_order)
    m3, r3 = run_once("par", 3)
    par_completion = list(completion_order)

    assert seq_completion == case_order
    # With reversed sleep times and 3 workers, bravo should complete before charlie.
    assert par_completion.index("bravo") < par_completion.index("charlie")

    assert m1["workers"] == 1 and m3["workers"] == 3
    assert [c["id"] for c in m1["cases"]] == case_order
    assert [c["id"] for c in m3["cases"]] == case_order
    assert list(r1["measurements"]) == case_order
    assert list(r3["measurements"]) == case_order
    assert list(r1["case_details"]) == case_order
    assert list(r3["case_details"]) == case_order
    assert [t["case"] for t in r1["tasks"]] == case_order
    assert [t["case"] for t in r3["tasks"]] == case_order
    assert r1["measurements"] == r3["measurements"]
    assert r1["tasks"] == r3["tasks"]
    assert [
        {k: v for k, v in d.items() if k not in ("artifact_directory", "reference_pour_comparison")}
        for d in r1["case_details"].values()
    ] == [
        {k: v for k, v in d.items() if k not in ("artifact_directory", "reference_pour_comparison")}
        for d in r3["case_details"].values()
    ]


def test_baseline_measurements_parallel_preserves_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    order = ["c3", "c1", "c2"]
    delays = {"c3": 0.05, "c1": 0.02, "c2": 0.0}
    manifest_cases = []
    suite_cases = []
    for cid in order:
        spec = tmp_path / f"{cid}.json"
        spec.write_text(json.dumps({"project_name": cid}), encoding="utf-8")
        outdir = tmp_path / cid
        outdir.mkdir()
        (outdir / "blind_run_report.json").write_text(
            json.dumps({"project_name": cid, "gnd_pour_stats": {"fill_ratio": 0.9}}),
            encoding="utf-8",
        )
        (outdir / "routed.kicad_pcb").write_text("", encoding="utf-8")
        sha = digest(spec)
        suite_cases.append({"id": cid, "split": "regression", "spec": spec.name, "spec_sha256": sha})
        manifest_cases.append({"id": cid, "outdir": cid, "spec_sha256": sha, "status": "complete"})

    suite = {"cases": suite_cases}
    pointer = {"format": "optimization_round", "manifest": "m.json", "sha256": "abc"}
    monkeypatch.setattr(workflow, "verify_manifest", lambda *_: {"status": "frozen", "cases": manifest_cases})

    def slow_metrics(report, *_, **__):
        time.sleep(delays[report["project_name"]])
        return _stub_measurement(report["project_name"])

    monkeypatch.setattr(workflow, "report_metrics", slow_metrics)
    m_seq, _, d_seq = workflow.baseline_measurements(suite, pointer, workers=1)
    m_par, _, d_par = workflow.baseline_measurements(suite, pointer, workers=3)
    assert list(m_seq) == order and list(m_par) == order
    assert list(d_seq) == order and list(d_par) == order
    assert m_seq == m_par and d_seq == d_par


def test_fastroute_budget_tracker_stagnation_and_timeout_pair() -> None:
    # Timeout pair stops early.
    t_to = run_blind._FastRouteBudgetTracker(stagnation_limit=5)
    assert t_to.record("coupled", real_violations=None, unrouted=None, trace_length_mm=None, timed_out=True) is None
    assert not t_to.should_stop()
    reason = t_to.record("individual", real_violations=None, unrouted=None, trace_length_mm=None, timed_out=True)
    assert reason == "primary_and_first_alternate_timeout"
    assert t_to.should_stop()

    # N consecutive non-improving candidates stop early.
    t_stag = run_blind._FastRouteBudgetTracker(stagnation_limit=2)
    assert t_stag.record("m1", real_violations=2, unrouted=3, trace_length_mm=50.0, timed_out=False) is None
    assert t_stag.record("m2", real_violations=2, unrouted=3, trace_length_mm=45.0, timed_out=False) is None
    assert not t_stag.should_stop()
    reason2 = t_stag.record("m3", real_violations=3, unrouted=1, trace_length_mm=40.0, timed_out=False)
    assert reason2 == "stagnation_limit_reached:2"
    assert t_stag.should_stop()

    # Improvement resets stagnation counter.
    t_rst = run_blind._FastRouteBudgetTracker(stagnation_limit=2)
    t_rst.record("m1", real_violations=2, unrouted=3, trace_length_mm=50.0, timed_out=False)
    t_rst.record("m2", real_violations=2, unrouted=3, trace_length_mm=50.0, timed_out=False)
    assert not t_rst.should_stop()
    t_rst.record("m3", real_violations=2, unrouted=2, trace_length_mm=50.0, timed_out=False)
    assert t_rst.consecutive_no_improve == 0 and not t_rst.should_stop()

    # Disabled when None.
    t_off = run_blind._FastRouteBudgetTracker(stagnation_limit=None)
    for _ in range(5):
        assert t_off.record("m", real_violations=None, unrouted=None, trace_length_mm=None, timed_out=True) is None
        assert not t_off.should_stop()

    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            run_blind._FastRouteBudgetTracker(bad)  # type: ignore[arg-type]


def test_scale_fastroute_retry_cmd() -> None:
    cmd = ["fastroute", "--max-time=120", "--router.neck_width_um=160"]
    same_cmd, same_timeout = run_blind._scale_fastroute_retry_cmd(cmd, 160, 1.0)
    assert same_cmd == cmd and same_timeout == 160

    scaled_cmd, scaled_timeout = run_blind._scale_fastroute_retry_cmd(cmd, 160, 0.5)
    assert scaled_cmd == ["fastroute", "--max-time=60", "--router.neck_width_um=160"]
    assert scaled_timeout == 80.0

    tiny_cmd, tiny_timeout = run_blind._scale_fastroute_retry_cmd(cmd, 10, 0.001)
    assert tiny_cmd[1] == "--max-time=1" and tiny_timeout == 1.0


def test_fastroute_cache_hit_miss_and_invalidation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bin = tmp_path / "fastroute"
    fake_bin.write_bytes(b"binary-v1")
    dsn = tmp_path / "board.dsn"
    dsn.write_text("(pcb board)\n", encoding="utf-8")
    pairs = tmp_path / "pairs.txt"
    pairs.write_text("pair P N\n", encoding="utf-8")
    cache_dir = tmp_path / "router_cache"

    calls = 0

    def fake_run(cmd, cwd, capture_output, text, timeout, check):
        nonlocal calls
        calls += 1
        out_ses = Path(cmd[cmd.index("-do") + 1])
        rep_arg = next(tok for tok in cmd if tok.startswith("--report="))
        out_rep = Path(rep_arg.split("=", 1)[1])
        out_ses.write_text(f"(session run-{calls})\n", encoding="utf-8")
        out_rep.write_text(json.dumps({"stats": {"unrouted": 0, "call": calls}}), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, f"ok-{calls}\n", "")

    monkeypatch.setattr(run_blind.subprocess, "run", fake_run)

    events: list[dict] = []
    ses1, rep1 = tmp_path / "run1/out.ses", tmp_path / "run1/rep.json"
    ses1.parent.mkdir()
    cmd1 = [str(fake_bin), "-de", str(dsn), "-do", str(ses1), f"--report={rep1}", f"--pairs={pairs}", "--max-time=60"]
    rc, _, _, timed_out, ev1 = run_blind._run_fastroute_command(
        cmd1, dsn, ses1, rep1, timeout_s=90, router_cache_dir=cache_dir, cache_events=events
    )
    assert rc == 0 and not timed_out and calls == 1
    assert ev1 is not None and ev1["status"] == "miss_stored"

    # Cache hit with different output paths and reordered flags.
    ses2, rep2 = tmp_path / "run2/different.ses", tmp_path / "run2/different.json"
    ses2.parent.mkdir()
    cmd2 = [str(fake_bin), "--max-time=60", f"--pairs={pairs}", "-do", str(ses2), "-de", str(dsn), f"--report={rep2}"]
    rc, stdout2, _, timed_out, ev2 = run_blind._run_fastroute_command(
        cmd2, dsn, ses2, rep2, timeout_s=90, router_cache_dir=cache_dir, cache_events=events
    )
    assert rc == 0 and not timed_out and calls == 1
    assert ev2 is not None and ev2["status"] == "hit"
    assert "[router-cache] hit" in (stdout2 or "")
    assert ses2.read_text(encoding="utf-8") == "(session run-1)\n"
    assert json.loads(rep2.read_text(encoding="utf-8"))["stats"]["call"] == 1

    # DSN change invalidates cache key.
    dsn.write_text("(pcb board-v2)\n", encoding="utf-8")
    ses3, rep3 = tmp_path / "run3/out.ses", tmp_path / "run3/rep.json"
    ses3.parent.mkdir()
    cmd3 = [str(fake_bin), "-de", str(dsn), "-do", str(ses3), f"--report={rep3}", f"--pairs={pairs}", "--max-time=60"]
    run_blind._run_fastroute_command(cmd3, dsn, ses3, rep3, timeout_s=90, router_cache_dir=cache_dir, cache_events=events)
    assert calls == 2

    # Pairs content change (same filename) invalidates cache key.
    pairs.write_text("pair P2 N2\n", encoding="utf-8")
    ses4, rep4 = tmp_path / "run4/out.ses", tmp_path / "run4/rep.json"
    ses4.parent.mkdir()
    cmd4 = [str(fake_bin), "-de", str(dsn), "-do", str(ses4), f"--report={rep4}", f"--pairs={pairs}", "--max-time=60"]
    run_blind._run_fastroute_command(cmd4, dsn, ses4, rep4, timeout_s=90, router_cache_dir=cache_dir, cache_events=events)
    assert calls == 3

    # Binary content change invalidates cache key.
    st = fake_bin.stat()
    fake_bin.write_bytes(b"binary-v2-changed")
    os.utime(fake_bin, ns=(st.st_atime_ns, st.st_mtime_ns + 50_000_000))
    ses5, rep5 = tmp_path / "run5/out.ses", tmp_path / "run5/rep.json"
    ses5.parent.mkdir()
    cmd5 = [str(fake_bin), "-de", str(dsn), "-do", str(ses5), f"--report={rep5}", f"--pairs={pairs}", "--max-time=60"]
    run_blind._run_fastroute_command(cmd5, dsn, ses5, rep5, timeout_s=90, router_cache_dir=cache_dir, cache_events=events)
    assert calls == 4

    # Timeout result is never cached.
    def fake_timeout(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1))

    monkeypatch.setattr(run_blind.subprocess, "run", fake_timeout)
    dsn.write_text("(pcb board-timeout)\n", encoding="utf-8")
    ses6, rep6 = tmp_path / "run6/out.ses", tmp_path / "run6/rep.json"
    ses6.parent.mkdir()
    cmd6 = [str(fake_bin), "-de", str(dsn), "-do", str(ses6), f"--report={rep6}", "--max-time=10"]
    rc, _, _, timed_out, ev6 = run_blind._run_fastroute_command(
        cmd6, dsn, ses6, rep6, timeout_s=1, router_cache_dir=cache_dir, cache_events=events
    )
    assert rc == -1 and timed_out and ev6 is not None and ev6["status"] == "miss_not_cached"
    assert sum(1 for e in events if e["status"] == "hit") == 1


def test_run_blind_solver_validates_opt_in_budget_params(tmp_path: Path) -> None:
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"project_name": "p", "components": [], "nets": []}), encoding="utf-8")
    for bad_scale in (0.0, -0.5, 1.5, float("nan"), True):
        with pytest.raises(ValueError):
            run_blind.run_blind_solver(spec, tmp_path / "out", fastroute_retry_timeout_scale=bad_scale)  # type: ignore[arg-type]
    for bad_limit in (0, -2, False):
        with pytest.raises(ValueError):
            run_blind.run_blind_solver(spec, tmp_path / "out", fastroute_stagnation_limit=bad_limit)  # type: ignore[arg-type]
