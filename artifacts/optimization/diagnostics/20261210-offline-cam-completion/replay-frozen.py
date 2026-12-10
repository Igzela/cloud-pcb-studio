"""Complete and summarize CAM packets of the seven previously exposed boards."""

import argparse
import hashlib
import json
from pathlib import Path

from cloud_pcb.verify_gate.complete_fabrication_lands import complete_fabrication_lands


EXPECTED_MANIFEST = "7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418"
CASES = ("case1", "case2", "case3", "case4", "case5", "case10", "case11")


def summarize(report):
    inputs = report["source_sha256"]
    outputs = report["output_sha256"]
    changed = [name for name in inputs if outputs[name] != inputs[name]]
    if set(changed) != {"gerbers/In1_Cu.gbr", "gerbers/In2_Cu.gbr"}:
        raise ValueError(f"unexpected changed files: {changed}")
    return {
        "status": report["status"],
        "source_manifest_sha256": report["source_manifest_sha256"],
        "board_sha256": inputs["routed.kicad_pcb"],
        "changed_artifacts": changed,
        "unchanged_artifact_count": len(inputs) - len(changed),
        "inner_edge_before": report["inner_edge_before"],
        "inner_edge_after": report["inner_edge_after"],
        "plated_lands_before": {layer: count["matched_count"] for layer, count in report["plated_lands_before"].items()},
        "plated_lands_after": {layer: count["matched_count"] for layer, count in report["plated_lands_after"].items()},
        "added_plated_lands": report["added_plated_lands"],
        "drill_counts": {group: evidence["observed_count"]
                         for group, evidence in report["drill_evidence"]["groups"].items()},
        "source_sha256": inputs,
        "output_sha256": outputs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    manifest = args.source / "manifest.json"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != EXPECTED_MANIFEST:
        raise ValueError("unexpected source manifest")
    args.output.mkdir()
    records = {}
    for case in CASES:
        manifest_receipt = complete_fabrication_lands(args.source / case, manifest, args.output / case)
        records[case] = summarize(manifest_receipt)
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
