"""Bound a fixed-via B.Cu differential reroute from the diagnostic screen."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('screen', type=Path)
    args = parser.parse_args()
    raw = args.screen.read_bytes()
    screen = json.loads(raw)
    negative = screen['source_pair_coverage']['/U2_N']
    control = screen['best_peak_candidate']
    if control['negative_shape'] != 'unchanged':
        raise ValueError('expected the original negative route to be retained in the control')
    start, finish = (control['new_negative_xy_mm'][index] for index in (0, -1))
    dx, dy = sorted((abs(start[axis] - finish[axis]) for axis in (0, 1)), reverse=True)
    arbitrary = math.hypot(dx, dy)
    if not math.isclose(negative['total_mm'] - arbitrary,
                        screen['neg_screen']['max_geometry_shortening_if_straight_mm'],
                        rel_tol=0, abs_tol=1e-10):
        raise ValueError('fixed endpoints do not match the reported negative-route bound')
    octilinear = dx + (math.sqrt(2) - 1) * dy
    present, limit = screen['baseline_skew_mm'], screen['skew_limit_mm']

    def leg_bound(shortest):
        saving = negative['total_mm'] - shortest
        return dict(minimum_possible_negative_span_mm=shortest, maximum_negative_shortening_mm=saving,
                    necessary_positive_gain_mm=present - limit - saving)

    # Each endpoint snaps to the 0.0001 mm Cartesian grid. Moving a start or an
    # end can affect both its adjoining connector and the chord subtracted
    # when reporting a lobe gain. Triangle inequalities bound the difference.
    rounding_per_lobe = 4 * math.hypot(.00005, .00005)
    maximum_lobe = screen['pos_screen']['maximum_sampled_single_gain_mm']
    count = screen['candidate_ranking_scope']['max_positive_lobes']
    positive_cap = count * (maximum_lobe + rounding_per_lobe)
    floor = present - (negative['total_mm'] - arbitrary) - positive_cap
    result = {
        'screen_sha256': hashlib.sha256(raw).hexdigest(),
        'scope': 'Fixed B.Cu negative-leg entrances; unchanged route lengths on other layers.',
        'negative_endpoints_xy_mm': [start, finish],
        'negative_original_span_mm': negative['total_mm'],
        'arbitrary_direction': leg_bound(arbitrary),
        'exact_axis_or_diagonal_only': leg_bound(octilinear),
        'screened_positive_lobes': {
            'max_count': count,
            'max_screened_gain_per_lobe_mm': maximum_lobe,
            'endpoint_rounding_slack_per_lobe_mm': rounding_per_lobe,
            'positive_gain_upper_bound_mm': positive_cap,
            'skew_lower_bound_with_arbitrary_negative_leg_mm': floor,
            'limit_mm': limit,
            'excluded_under_bound': floor > limit,
        },
    }
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
