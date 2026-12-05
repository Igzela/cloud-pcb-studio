import json
import sys
from pathlib import Path

from scripts import optimize_pcb as workflow

checkout, directory, pointer_path, binding_commit = sys.argv[1:]
workflow.ROOT = Path(checkout).resolve()
round_dir = workflow.ROOT / directory
pointer = json.loads(Path(pointer_path).read_text())
assert workflow.ROOT / pointer['directory'] == round_dir
manifest_file = round_dir / 'manifest.json'
manifest = json.loads(manifest_file.read_text())
verified = workflow.verify_manifest({
    'manifest': str(manifest_file.relative_to(workflow.ROOT)), 'sha256': pointer['manifest_sha256'],
    'source_archive': str((round_dir / 'source.tar.gz').relative_to(workflow.ROOT)),
    'source_archive_sha256': manifest['source_archive_sha256'],
}, require_complete=manifest['status'] == 'complete')
expected = {'case1', 'case2', 'case3', 'case4', 'case5', 'case10', 'case11'}
assert {entry['id'] for entry in verified['cases']} == expected
assert len(verified['cases']) == len(expected)
result = json.loads((round_dir / 'result.json').read_text())
assert result['status'] == verified['status'] and result['decision'] == verified['decision']
summary = dict(status=verified['status'], approved_baseline=pointer['promoted'], manifest_sha256=pointer['manifest_sha256'],
               tested=verified['tests'], checkpoint_binding_commit=binding_commit, cases={}, decision=result['decision'])
for entry in verified['cases']:
    case = entry['id']
    row = summary['cases'][case] = dict(status=entry['status'], files=len(entry['artifacts']),
                                        runtime_s=entry['runtime_s'], reused_from=entry.get('reused_from'))
    if entry['status'] != 'complete':
        row['error'] = entry['error']
        continue
    path = workflow.ROOT / entry['outdir']
    measured = result['measurements'][case]
    assert json.loads((path / 'metrics.json').read_text()) == measured
    land = measured['fabrication_lands']
    workflow.verify_checkpoint_copper(path, land, entry['artifacts'])
    row.update(copper=land['status'], independent_opens=measured['values']['opens'],
               hard_gate_failures=measured['failed_gates'], evidence_errors=measured['evidence_errors'],
               layers={layer: dict(expected=counts['expected_count'], matched=counts['matched_count'])
                       for layer, counts in land['layers'].items()},
               matched_inventory_hashes={str(Path(name).relative_to(path)): digest for name, digest in land['sha256'].items()})
print(json.dumps(summary, indent=2, ensure_ascii=False))
