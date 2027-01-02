# Through-hole assembly

Use the parts and geometry APIs independently of any board example.
They work in millimetres. All geometric and process limits are inputs.
Synthetic values in tests are only for reproducing a calculation.

## Footprint construction

Call `cloud_pcb.layout_route.tht.footprint` with a family and explicit
dimensions. The returned component uses the general solver pad schema.
Supply a reference, contact count per row, pitch, finished drill diameter,
land diameter, maximum lead, diametral fit margin, minimum annular ring,
minimum edge-to-edge gap, body bounds and height. Use the manufacturer's
reviewed drawing and board process to choose tolerances. A rectangular
lead uses its diagonal for circular-hole admission. The model assumes a
centered drill. Manufacturing registration errors are outside this check.

| Family | Arrangement | Pin numbering |
|---|---|---|
| header, socket | one row or two with row_pitch_mm | paired by default, row or perimeter optional |
| jst, terminal | one linear through-hole row | increasing X |
| dip | two parallel columns with explicit row pitch | down the left then up the right |
| radial | two leads | increasing X |

Coordinates are centered on the contacts as viewed from above. Pin one
is rectangular, other lands circular. Optional pegs are local [x,y,diameter]
triples. They are unplated, unnamed and disconnected. Nets are indexed by
pin number. The linear connector template does not establish compatibility
with any particular housing, latch or vendor footprint. Include verified
body and service envelopes. This is a geometry factory, not a parts library.

## Assembly operations

`cloud_pcb.parts_dfm.mounting.split_assembly(parts, placements)` accepts
component dictionaries or selected parts with explicit mount_type. It checks
pad technology when available and returns process inventories plus SMT rows.
Use `export_assembly(parts, placements, directory)` with a new private output
directory and standard Designator, Mid X, Mid Y, Layer and Rotation columns.
Only populated SMD parts require a CPL row. Use an empty row list for all-THT.
The mechanical inventory, unpopulated items and mixed-technology review list
are separate from the two procurement lists. A hybrid is never automatically
assigned to a single process. No costs for manual labor are inferred.

The legacy SMT exporter still accepts untyped legacy records. It rejects
explicit non-SMT technologies. The orientation audit now flags through-hole,
mechanical, mixed or DNP items supplied in SMT rows, plus conflicting technology
declarations. Use the split function first for complete population checking.
A locator hole next to SMD lands does not turn the part into a through component.

## Hand and wave access

`cloud_pcb.parts_dfm.tht_access.audit_access` accepts components and a mapping
from reference to (board X, board Y, rotation degrees), plus top and bottom
height limits. Give each component a body_bbox_mm, height_mm, side and optional
standoff_mm. Use mating_bbox_mm for the local rectangular insertion path.
Bottom components mirror local X before rotation.

* Hand mode checks a caller-supplied tip radius around each lead against bodies
  on the solder face.
* Wave mode sweeps opposite-face bodies along the supplied wave_vector_mm.
  The vector includes the assumed shadow length. Check both travel directions
  if the process is undecided.

CLEAR means no issue in the modeled projections. It cannot attest to wetting,
lead trim, solder bridges, tool angle, wave dynamics or insertion force. Also
run the independent plated drill, copper land and PDN thermal-relief audits.
Keep placement files and physical design data outside source control.

Run the regression controls from the repository root.

```bash
source scripts/env.sh
python -m pytest -q tests/test_tht_assembly.py tests/test_cpl_orientation_audit.py tests/test_pdn_plane_audit.py
```

## Process tolerance and local supply checks

Use `cloud_pcb.parts_dfm.process_limits.lead_budget` on a factory component.
Pass min/max board thickness, lead length, installed standoff and acceptable
lead projection in mm. Lead length starts at the seating face. Use the
maximum positive **diameter** change for drill_plus and maximum diametral
loss for land_loss. Registration is a **radial** displacement. Check the
worst ring and both extremes of protrusion before releasing a footprint.
This assumes centered circular holes. Slots, custom pad stacks and plated
barrel thickness need additional evidence.

`supply_audit` checks explicit load-to-capacitor paths. Example in SI
capacitance and mm, with arbitrary synthetic limits:

```python
from cloud_pcb.parts_dfm.process_limits import supply_audit

review = supply_audit(
    {"load": ("rail", "return", 1e-7, 6)},
    {"bypass": ("rail", "return", 2e-7)},
    {("load", "bypass"): (2, 3)},
)
assert review["load"]["status"] == "WITHIN_LIMIT"
```

Provide board-level path measurements from the supply pin to the capacitor
and from the capacitor to the return pin. Missing paths remain UNKNOWN if
they could change the result. Account for bias and tolerance in effective
capacitance. A qualifying capacitor can be reported for multiple loads.
Independently review sharing, current, transients, coupling and impedance.
