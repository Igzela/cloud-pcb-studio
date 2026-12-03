"""Attribute a measured Case 3 In1 copper change to exact route clearances."""
import argparse
import importlib.util
import json
from pathlib import Path

from kiutils.board import Board


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('helper', type=Path)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('diagnostic', args.helper)
    diagnostic = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(diagnostic)
    diagnostic.INNER_ANTIPAD_MM = 0.221
    before = Board.from_file(str(args.baseline))
    after = Board.from_file(str(args.candidate))
    ground = diagnostic._plane_ground_net(before).name
    if ground != diagnostic._plane_ground_net(after).name:
        raise ValueError('ground net changed')
    layer = diagnostic.area_change(before, after, ground)['layers']['In1.Cu']
    print(json.dumps({
        'source_sha256': {str(path): diagnostic.digest(path) for path in (args.baseline, args.candidate, args.helper)},
        'ground': ground,
        'assumed_antipad_clearance_mm': diagnostic.INNER_ANTIPAD_MM,
        'In1': layer,
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
