"""Focused unit tests for Phase 0 hardening controls."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from cloud_pcb.general_solver.optimization import digest
from scripts import optimize_pcb as workflow
from scripts import run_blind_v3 as blind_v3
from tests.test_optimization_workflow import (
    measurement,
    stub_measure_drills,
    supply_spec,
    write_stub_solver_outputs,
)

ROOT = Path(__file__).resolve().parents[1]
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _prepare_stub_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, precreate_pointers: bool) -> dict:
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    monkeypatch.setattr(workflow, "STATE", tmp_path / "artifacts/optimization/state.json")
    source = tmp_path / "source.py"
    source.write_text("phase0 fixture\n")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(supply_spec()))
    old_manifest = tmp_path / "old_manifest.json"
    old_manifest.write_text(json.dumps({"status": "frozen", "cases": []}))
    old_pointer = {"format": "optimization_round", "manifest": old_manifest.name, "sha256": digest(old_manifest)}
    state_sentinel = json.dumps({"active_baseline": old_pointer, "history": []})
    last_run_sentinel = json.dumps({"directory": "sentinel-dir", "manifest_sha256": "0" * 64, "promoted": False})

    if precreate_pointers:
        workflow.STATE.parent.mkdir(parents=True, exist_ok=True)
        workflow.STATE.write_text(state_sentinel)
        (tmp_path / "artifacts/optimization/last_run.json").write_text(last_run_sentinel)

    suite = tmp_path / "suite.json"
    suite.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "baseline": old_pointer,
                "cases": [{"id": "board", "split": "regression", "spec": spec.name, "spec_sha256": digest(spec)}],
            }
        )
    )
    monkeypatch.setattr(workflow, "source_snapshot", lambda _: {source.name: digest(source)})
    monkeypatch.setattr(
        workflow,
        "baseline_measurements",
        lambda *_: (
            {"board": measurement(opens=1, unrouted=1)},
            {},
            {"board": {"artifact_directory": "historical"}},
        ),
    )
    monkeypatch.setattr(workflow, "report_metrics", stub_measure_drills)
    monkeypatch.setattr(workflow, "round_reference_pours", lambda *_: {
        "status": "UNKNOWN",
        "net": None,
        "layers": {},
        "issues": ["Baseline missing"],
        "baseline_issues": ["Baseline missing"],
        "candidate_issues": [],
    })
    monkeypatch.setattr(workflow, "inspect_browser", lambda _: {"passed": True})
    monkeypatch.setattr(workflow, "round_runtime", lambda: {
        "python": "3.12-test",
        "platform": "linux-test",
        "python_executable_sha256": "a" * 64,
        "python_packages_sha256": "b" * 64,
        "solver_executables_sha256": {"python": "c" * 64, "fastroute": None, "freerouting-cli": None},
        "toolchain": {
            "node": {"present": False, "path": None, "version": None, "sha256": None},
            "chromium": {"present": False, "path": None, "version": None, "sha256": None},
            "ngspice": {"present": False, "path": None, "version": None, "sha256": None},
            "kicad-cli": {"present": False, "path": None, "version": None, "sha256": None},
        },
    })

    def run_child(argv, log, _timeout):
        log.write_text("1 passed in 0.01s\n")
        if argv[2] != "pytest":
            write_stub_solver_outputs(log.parent, "candidate copper")
        return 0

    monkeypatch.setattr(workflow, "sourced_process", run_child)
    return {
        "suite": suite,
        "state_sentinel": state_sentinel,
        "last_run_sentinel": last_run_sentinel,
    }


@pytest.mark.parametrize("precreate_pointers", [False, True])
def test_no_promote_skips_state_and_last_run_and_records_eligibility(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], precreate_pointers: bool
) -> None:
    ctx = _prepare_stub_round(tmp_path, monkeypatch, precreate_pointers=precreate_pointers)
    args = SimpleNamespace(
        suite=ctx["suite"],
        cases="all",
        label="no-promote-check",
        hypothesis="verify --no-promote leaves pointers untouched",
        case_timeout=321,
        variant="stable",
        no_promote=True,
    )
    assert workflow.run_round(args) == 0

    state_path = tmp_path / "artifacts/optimization/state.json"
    last_run_path = tmp_path / "artifacts/optimization/last_run.json"
    if precreate_pointers:
        assert state_path.read_text() == ctx["state_sentinel"]
        assert last_run_path.read_text() == ctx["last_run_sentinel"]
    else:
        assert not state_path.exists()
        assert not last_run_path.exists()

    run_dirs = list((tmp_path / "artifacts/optimization/runs").iterdir())
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    manifest = json.loads((run_dir / "manifest.json").read_text())
    result = json.loads((run_dir / "result.json").read_text())

    assert manifest["case_timeout_s"] == 321
    assert manifest["decision"]["eligible_for_baseline"] is True
    assert result["decision"]["eligible_for_baseline"] is True
    assert manifest["promoted"] is False
    assert result["promoted"] is False
    assert manifest["promotion_skipped_reason"] == "no_promote"
    assert result["promotion_skipped_reason"] == "no_promote"
    assert manifest["evidence"][str((run_dir / "result.json").relative_to(tmp_path))] == digest(run_dir / "result.json")

    finish_events = [json.loads(line) for line in capsys.readouterr().out.splitlines() if "round_finish" in line]
    assert len(finish_events) == 1
    assert finish_events[0]["promoted"] is False
    assert finish_events[0]["promotion_skipped_reason"] == "no_promote"


@pytest.mark.parametrize("bad_timeout", [None, 0, -5, True])
def test_run_round_rejects_null_or_non_positive_case_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_timeout
) -> None:
    ctx = _prepare_stub_round(tmp_path, monkeypatch, precreate_pointers=False)
    args = SimpleNamespace(
        suite=ctx["suite"],
        cases="all",
        label="bad-timeout",
        hypothesis="invalid timeout rejected",
        case_timeout=bad_timeout,
        variant="stable",
    )
    with pytest.raises(ValueError, match="case timeout must be a positive integer"):
        workflow.run_round(args)


def test_round_runtime_records_toolchain_and_handles_missing_kicad_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    real_which = workflow.shutil.which
    monkeypatch.setattr(workflow.shutil, "which", lambda name: None if name == "kicad-cli" else real_which(name))
    runtime = workflow.round_runtime()

    toolchain = runtime["toolchain"]
    assert set(toolchain) == {"node", "chromium", "ngspice", "kicad-cli"}
    for name in ("node", "chromium", "ngspice"):
        entry = toolchain[name]
        assert entry["present"] is True
        assert entry["path"]
        assert entry["version"]
        assert SHA256_RE.match(entry["sha256"])

    assert toolchain["kicad-cli"] == {
        "present": False,
        "path": None,
        "version": None,
        "sha256": None,
    }


def test_code_fingerprint_includes_exposed_inputs_only() -> None:
    fp = blind_v3.code_fingerprint()
    assert "pyproject.toml" in fp
    assert ".github/workflows/pcb-regression.yml" in fp

    suite = json.loads((ROOT / "benchmark_case/optimization_suite.json").read_text())
    for case in suite["cases"]:
        assert case["split"] == "regression"
        assert case["spec"] in fp
        assert fp[case["spec"]] == case["spec_sha256"]
        if case.get("exposure_manifest"):
            assert case["exposure_manifest"] in fp

    forbidden_substrings = (
        "blind_spec_case6",
        "blind_spec_case7",
        "blind_spec_case8",
        "blind_spec_case9",
        "blind_spec_case12",
        "blind_spec_case13",
        "diverse-four-layer-01",
        "dense-and-rf-03",
        "sealed_reference",
        "sealed_case2",
        "sealed_case3",
        "reference.kicad_pcb",
    )
    for key in fp:
        for forbidden in forbidden_substrings:
            assert forbidden not in key, f"sealed path leaked into code_fingerprint: {key}"


def test_code_fingerprint_skips_sealed_and_mislabeled_suite_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(blind_v3, "ROOT", tmp_path)
    for base in ("cloud_pcb", "contracts", "scripts", "tests", ".github/workflows", "bin", "benchmark_case"):
        (tmp_path / base).mkdir(parents=True, exist_ok=True)
    for name in ("pyproject.toml", "requirements.txt", "package.json", "package-lock.json",
                 "bin/fastroute", "bin/freerouting-cli", "bin/chromium"):
        (tmp_path / name).write_text(f"stub {name}\n")
    (tmp_path / ".github/workflows/ci.yml").write_text("name: ci\n")
    (tmp_path / "benchmark_case/exposed.json").write_text('{"ok": true}\n')
    (tmp_path / "benchmark_case/exposed_manifest.json").write_text('{"status": "unsealed"}\n')
    (tmp_path / "benchmark_case/mislabeled_sealed_manifest.json").write_text('{"status": "sealed"}\n')
    # Sealed specs intentionally absent on disk to prove they are never opened or hashed.
    (tmp_path / "benchmark_case/optimization_suite.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "cases": [
                    {
                        "id": "exposed1",
                        "split": "regression",
                        "spec": "benchmark_case/exposed.json",
                        "exposure_manifest": "benchmark_case/exposed_manifest.json",
                    },
                    {
                        "id": "sealed_holdout1",
                        "split": "sealed_holdout",
                        "spec": "benchmark_case/sealed_missing.json",
                        "exposure_manifest": "benchmark_case/sealed_missing_manifest.json",
                    },
                    {
                        "id": "mislabeled1",
                        "split": "regression",
                        "spec": "benchmark_case/mislabeled_missing.json",
                        "exposure_manifest": "benchmark_case/mislabeled_sealed_manifest.json",
                    },
                ],
            }
        )
    )

    fp = blind_v3.code_fingerprint()
    assert "pyproject.toml" in fp
    assert ".github/workflows/ci.yml" in fp
    assert "benchmark_case/exposed.json" in fp
    assert "benchmark_case/exposed_manifest.json" in fp
    assert "benchmark_case/sealed_missing.json" not in fp
    assert "benchmark_case/sealed_missing_manifest.json" not in fp
    assert "benchmark_case/mislabeled_missing.json" not in fp
    assert "benchmark_case/mislabeled_sealed_manifest.json" not in fp


def test_verify_manifest_backwards_compatible_with_20261122_baseline() -> None:
    state = json.loads((ROOT / "artifacts/optimization/state.json").read_text())
    pointer = state["active_baseline"]
    assert "20261122T134458373666Z-exact-geometry-and-micro-escape" in pointer["manifest"]
    manifest = workflow.verify_manifest(pointer)
    assert manifest["status"] == "complete"
    assert manifest["variant"] == "dense-escape-repair"
    # Historical 20261122 manifest pre-dates case_timeout_s and extended toolchain fields.
    assert "case_timeout_s" not in manifest
    assert "toolchain" not in manifest
    assert "pyproject.toml" not in manifest["code"]


def test_env_sh_preserves_or_defaults_playwright_browsers_path(tmp_path: Path) -> None:
    env_clean = {k: v for k, v in os.environ.items() if k != "PLAYWRIGHT_BROWSERS_PATH"}
    out_default = subprocess.check_output(
        ["bash", "-c", "source scripts/env.sh && printf %s \"$PLAYWRIGHT_BROWSERS_PATH\""],
        cwd=ROOT,
        env=env_clean,
        text=True,
    )
    assert out_default == str(ROOT / ".run/cache/ms-playwright")

    env_explicit = dict(env_clean, PLAYWRIGHT_BROWSERS_PATH="/opt/ms-playwright")
    out_explicit = subprocess.check_output(
        ["bash", "-c", "source scripts/env.sh && printf %s \"$PLAYWRIGHT_BROWSERS_PATH\""],
        cwd=ROOT,
        env=env_explicit,
        text=True,
    )
    assert out_explicit == "/opt/ms-playwright"

    # Verify bin/chromium honors PLAYWRIGHT_BROWSERS_PATH without relying on .run/cache symlink.
    fake_shell = tmp_path / "chromium_headless_shell-9999/chrome-linux/headless_shell"
    fake_shell.parent.mkdir(parents=True)
    fake_shell.write_text("#!/usr/bin/env bash\necho fake-chromium-9999\n")
    fake_shell.chmod(0o755)
    out_wrapper = subprocess.check_output(
        [str(ROOT / "bin/chromium"), "--version"],
        cwd=ROOT,
        env=dict(env_clean, PLAYWRIGHT_BROWSERS_PATH=str(tmp_path)),
        text=True,
    )
    assert out_wrapper.strip() == "fake-chromium-9999"
