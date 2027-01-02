"""Independent preflight for disjoint escape lanes. Coordinates in millimetres."""
import math
from collections import deque
from shapely.geometry import LineString


def escape_plan(options, lanes, obstacles, *, width_mm, gap_mm):
    """Maximum matching of pins to exclusive lanes with an alternating-path witness.

    Each lane is (layer, polyline). Obstacles are already in copper coordinates.
    All candidates represent a single trace class. Callers supply legal entries.
    """
    if not options or not lanes or any(type(x) not in (float, int) or
                                      not math.isfinite(x) or x <= 0 for x in (width_mm, gap_mm)):
        raise ValueError("positive trace dimensions and nonempty graph required")
    usable, blocked = {}, []
    for key, (layer, points) in sorted(lanes.items()):
        line = LineString(points)
        if not line.is_valid or not line.is_simple or line.is_closed or layer not in obstacles:
            raise ValueError("invalid lane or missing layer coverage")
        shapes = obstacles[layer]
        if not isinstance(shapes, (list, tuple)) or any(
                g.is_empty or not g.is_valid for g in shapes):
            raise ValueError("invalid obstacle evidence")
        if any(line.distance(g) < width_mm / 2 + gap_mm for g in shapes):
            blocked.append(key)
            continue
        if any(other == layer and line.distance(axis) < width_mm + gap_mm
               for other, axis in usable.values()):
            raise ValueError("overlapping lane capacities")
        usable[key] = layer, line
    graph = {}
    for pin, choices in options.items():
        if not isinstance(choices, (tuple, list)) or set(choices) - lanes.keys():
            raise ValueError("unknown escape lane")
        graph[pin] = sorted(set(choices) & usable.keys())
    owner, assigned = {}, {}

    def augment(roots):
        queue = deque(roots)
        seen = set(roots)
        parent = {}
        while queue:
            pin = queue.popleft()
            for lane in graph[pin]:
                if lane in parent:
                    continue
                parent[lane] = pin
                if lane not in owner:
                    while True:
                        p = parent[lane]
                        old = assigned.get(p)
                        owner[lane] = p
                        assigned[p] = lane
                        if old is None:
                            return
                        lane = old
                if owner[lane] not in seen:
                    seen.add(owner[lane])
                    queue.append(owner[lane])
        return sorted(seen), sorted(parent)

    for pin in sorted(graph, key=lambda p: (len(graph[p]), p)):
        augment([pin])
    missing = sorted(graph.keys() - assigned.keys())
    pins, resources = augment(missing)
    return dict(assigned=assigned, blocked=blocked, unmatched=missing,
                bottleneck_pins=pins, bottleneck_lanes=resources)
