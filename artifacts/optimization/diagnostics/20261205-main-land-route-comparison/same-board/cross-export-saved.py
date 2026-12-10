"""Compare the frozen exporters on matching, already saved Case 5 board geometry."""
from argparse import ArgumentParser
import importlib.util
import json
from pathlib import Path

from kiutils.board import Board


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('pilot', type=Path)
    parser.add_argument('scratch', type=Path)
    parser.add_argument('--arm', choices=('control', 'plated-lands'), action='append')
    parser.add_argument('reference_replay', type=Path, help='original checked-in experimental export harness')
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('cam_replay', args.reference_replay)
    replay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(replay)
    historical = replay.old_exporter()

    compared = {}
    for arm in args.arm or ('control', 'plated-lands'):
        folder = args.pilot / arm
        saved_board = folder / 'routed.kicad_pcb'
        board = Board.from_file(str(saved_board))
        outline = replay.load(folder / 'effective_spec.json')['board_outline_mm']
        height = float(outline['height'])
        width = float(outline['width'])
        vertices = outline.get('vertices_mm') or replay.run_blind._rounded_rect_points(
            width, height, float(outline.get('corner_radius_mm', 0.0)))
        polygon = replay.Polygon(vertices)
        fills = replay.copper(board)
        destinations = {'historical': args.scratch / arm / 'historical', 'trial': args.scratch / arm / 'trial'}
        before = historical(board, polygon, fills, height, destinations['historical'])
        after = replay.run_blind._export_blind_gerbers(board, polygon, fills, height, destinations['trial'])
        if before != after:
            raise ValueError('exported file set disagrees between controllers')

        layers = {}
        hashes = {}
        for exporter, directory in destinations.items():
            receipt = replay.audit_fabrication_lands(saved_board, directory, y_flip_mm=height)
            if receipt['status'] == 'UNKNOWN':
                raise ValueError(f'cannot measure copper on {arm} / {exporter}')
            loop = replay.Polygon([(x, height - y) for x, y in polygon.exterior.coords]).exterior
            layers[exporter] = dict(status=receipt['status'],
                                    layers=replay.compact(receipt)['layers'],
                                    inner_edge_clearance_mm=replay.edge_distance(loop, directory))
            hashes[exporter] = {filename: replay.sha(directory / filename) for filename in before}
        measured = {filename for filename in before if hashes['historical'][filename] != hashes['trial'][filename]}
        if measured != set(replay.INNER):
            raise ValueError(f'{arm}: unexpected CAM files changed {sorted(measured)}')
        compared[arm] = dict(board_sha256=replay.sha(saved_board), results=layers, hashes=hashes,
                             changed_files=sorted(measured))
    print(json.dumps(compared, indent=2))


if __name__ == '__main__':
    main()
