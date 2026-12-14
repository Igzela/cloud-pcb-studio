"""Check that the new board paired with untouched old copper artwork is rejected."""
import argparse
import json
from pathlib import Path

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('original_receipt', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    source = json.loads(args.original_receipt.read_text())
    current = json.loads((args.candidate / 'receipt.json').read_text())
    board = args.candidate / 'routed.kicad_pcb'
    require(digest(board) == current['output_sha256'][board.name], 'candidate PCB SHA-256 changed')
    require(digest(args.original_receipt) == current['source_receipt_sha256'], 'baseline receipt changed')
    old_artwork = args.original / 'gerbers'
    for path in old_artwork.glob('*_Cu.gbr'):
        require(digest(path) == source['artifact_sha256']['gerbers/' + path.name], f'old Gerber changed: {path}')
    height = json.loads((args.original / 'effective_spec.json').read_text())['board_outline_mm']['height']
    report = audit_fabrication_lands(board, old_artwork, y_flip_mm=height)
    require(report['status'] == 'FAIL' and not report['issues'] and len(report['layers']) == 4,
            'the fully readable mixed packet should fail on all four layers')
    for name, layer in report['layers'].items():
        require(len(layer['findings']) == 2 and all(
            row['reason'] == 'missing_land' and row['source']['refdes'] == 'USB1' and row['source']['pad'] == '0'
            for row in layer['findings']), f'negative control detected unexpected issues on {name}')
    print(json.dumps(dict(status='REJECTED_AS_EXPECTED', board_sha256=digest(board),
                          failures=report['layers']), indent=2))


if __name__ == '__main__':
    main()
