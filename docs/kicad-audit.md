# Local KiCad diagnostics

Run from the repository root with the pinned Python dependencies. Keep all input,
output and native project files outside version control.

```bash
source scripts/env.sh
python -m scripts.kicad_audit netlists "$BEFORE_XML" "$AFTER_XML"
source scripts/env.sh
python -m scripts.kicad_audit metrics "$BOARD" --surface-only "$NET"
source scripts/env.sh
python -m scripts.kicad_audit delta "$BEFORE_BOARD" "$BOARD"
source scripts/env.sh
python -m scripts.kicad_audit drc "$BOARD"
```

* Compare pin partitions including singleton nets. Renames and reordering are
  ignored. A split, merge or changed endpoint exits 1. Missing pins in both
  exports are invisible. Use complete exports from the same design scope.
* Repeat the surface option for each externally reviewed net. An unmatched
  name or an inner segment/arc exits 1. This check excludes vias, pads and pours.
  Pad counts use saved SMD layers. Live IPC pad stacks are outside this check.
* Delta is after minus before. Centerline length omits vertical via barrels.
  Length alone cannot establish loop inductance, Kelvin routing or EMI margins.
* Native DRC emits the report including ignored checks. Findings exit 1.
  Review exclusions separately. No board save, zone refill or parity check is
  requested. Treat exceptions as unavailable evidence. Keep reports private.

For power designs, document voltage, transients, altitude, pollution degree,
overvoltage category, material group and insulation class before setting limits.
Record separate surface, internal, edge and isolation requirements. Review
actual creepage paths, return currents, thermal paths and transient behavior
independently. No safety approval or baseline promotion is implied.

## Power review and annotations

Copy the blank profile to a private location. Enter reviewed conditions,
an evidence reference, disjoint exact net names, and a limit for every domain
pair. The compiler refuses missing values. It does not derive safety distances,
determine whether the design meets a standard, or edit a project.

```bash
source scripts/env.sh
python -m scripts.power_review "$PROFILE" "$NEW_RULE_FILE"
source scripts/env.sh
python -m scripts.kicad_audit erc "$SCHEMATIC"
source scripts/env.sh
python -m scripts.kicad_audit annotations "$BOXES" --gap-mm "$GAP"
```

The custom rule target is KiCad 10. Check effective net names and precedence
in a disposable project with the matching project, rules and board stem.
Native DRC stages just the board and adjacent project/rules files, so relative
external dependencies require separate project-level verification. A static
copper polygon is inventoried separately and is not a refillable zone.
Use the existing compare_reference_pours entry point to compare saved fills.

ERC runs on the original sheet tree to preserve relative references. Keep a
private working copy. For annotations supply a JSON array with sheet and
bounds_mm fields per rendered text box. Bounds are [xmin, ymin, xmax, ymax].
The report uses zero-based indices. Touching counts as a conflict. Rendered
bounds must come from the layout tool, including text rotation and mirroring.

## Routing experiment

The guard-holes variant extends dense-escape-repair. It constructs an outside
approximation to a swept drill using a 64-sided circle with quantization
allowance. The existing four-layer obstacle interface feeds both DSN output
and direct repairs. The local repair engine can add its own class clearance.
The legacy secondary router also retains its own hole guards. Conservative
overlap can restrict routing. Review case results before any promotion.

Ordinary through pads are a separate manufacturing concern. The original
export and audit continue to use explicit layer masks by default. For comparison
against native all-layer plots use native_pth=True in both the export and the
independent saved-file plated-land check. The regression fixture verifies both
directions of disagreement and compares all four native Gerber layers.
Do not infer compatibility with custom pad stacks or conditional land removal.

If a vertical zero-width split yields invalid ground-fill topology at both
supported precisions, the serializer retries the original geometry with
horizontal splits at six decimal places. The retry still requires valid
rings, unchanged void counts and separate copper islands. It also bounds
the symmetric difference by the original perimeter times one grid unit.
A failed retry remains a serialization error. No connection is inferred
from the serialization itself.

### Escape preflight

`cloud_pcb.general_solver.escape_capacity.escape_plan` accepts a map of
pin keys to eligible lane keys, a map of lane keys to (layer, XY polyline)
and a layer map of obstacle geometries in mm. The caller certifies legal
pin entries, exits, layer transitions and board edges. Use obstacle copper
boundaries without earlier clearance expansion, excluding allowed terminal
contacts. Include each traversed layer explicitly. Use a uniform trace
class, sortable keys and disjoint lanes. Mutually overlapping resources
are rejected. The result is a maximum assignment, plus any blocked lanes,
unmatched pins and their alternating-path bottleneck. A successful assignment
only establishes capacity in the supplied graph. It does not generate tracks.
Tests enumerate all 512 three-pin, three-lane graphs against permutations.

In the experimental guard-holes profile dedicated mounting drills now receive
a single outer polygon in the shared obstacle list, preserving 0.55 mm radial
space around the drill across all four layers. This replaces the duplicate
square in that profile. Other NPTHs keep the existing adaptive policy. Physical
fastener access remains a separate placement check. Stable routing retains
its prior obstacle list.

### Related work

- [TraceMaker](https://github.com/DingoOz/TraceMaker) and
  [triangular global routing](https://doi.org/10.3390/electronics12244942)
  informed the capacity model. The preflight solves a bipartite assignment.
- [pcb-routing](https://github.com/9thAxis/pcb-routing) and
  [KiCadRoutingTools](https://github.com/drandyhaas/KiCadRoutingTools)
  informed the review of congestion and reassignment.
- [pcb-dfm](https://github.com/mfgs-us/pcb-dfm) and
  [kicad-tools](https://github.com/2AMLogic/kicad-tools) informed the
  separation of tolerance budgets, net membership and path evidence.
- [FastRoute](https://github.com/parisxmas/fastroute) and
  [FreeRouting](https://github.com/freerouting/freerouting) remain
  separate engines. Use the existing independent measurements for comparison.
