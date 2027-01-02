# LLM Council Decision Log — `P2-01-strategy`

- **Date:** `2027-01-01` (`Asia/Taipei` `19:00` round)
- **Mode:** **Same-Model Blind 3-Seat Council** (`gemini-helium-high` × 3: `council-a`, `council-b`, `council-c`)
- **Board references:** `#48`–`#56`
- **Question:** How to enforce true blind-geometry NPTH hole/slot keepouts across all 4 copper layers (`F.Cu`, `In1.Cu`, `In2.Cu`, `B.Cu`) in FastRoute DSN & `direct_repair.py` without engulfing close same-footprint pads (`case2 J9.S1` `0.055 mm`, `case5 LAN1.11/.13` `0.2614 mm`, `case4 J1` SMD `0.3976 mm`).

## Anonymization Map (hidden during Stage 2)
- `Proposal Alpha` = `council-c` (`#52`)
- `Proposal Beta` = `council-a` (`#51`)
- `Proposal Gamma` = `council-b` (`#53`)

## Stage 2 Blind Peer Rankings
| Seat | 1st | 2nd | 3rd | Key Catch |
| :--- | :--- | :--- | :--- | :--- |
| `council-a` (`#54`) | **Gamma** | Beta | Alpha | Reusing `zone_clearance_mm=0.25` at `direct_repair.py:134` beats new obstacle plumbing; concave notches unverified. |
| `council-b` (`#55`) | **Gamma** | Beta | Alpha | Keeping `npth_clearance_mm=0.50` default preserves FreeRouting; tiering preserves `0.50 mm` on isolated holes. |
| `council-c` (`#56`) | **Gamma** | Alpha | Beta | **Critical math catch:** 16-gon at `0.255 mm` (`+0.001`) bulges to **`0.293 mm > 0.2614 mm`** (`LAN1.11/.13`)! 64-gon cuts bulge to `~0.002 mm`. |

## Unanimous Winner & Final Chair Synthesis
**Score:** Gamma **3× 1st** (unanimous), Beta 2× 2nd / 1× 3rd, Alpha 1× 2nd / 2× 3rd.

**Locked Implementation Plan for `P2-01`:**
1. **Run a fast synthetic `bin/fastroute` probe first** to verify (a) whether `fastroute` inflates `(keepout "" (polygon ...))` by `w/2`, and (b) whether a fixed-pin pad overlapping a keepout (`J9.S1` `0.055 mm`) escapes cleanly.
2. **Parameterize `board_to_dsn(..., npth_clearance_mm=NPTH_COPPER_CLEARANCE_MM, npth_hull_sides=16)`** in `cloud_pcb/layout_route/dsn_ses_bridge.py` (defaults preserve FreeRouting & `test_freerouting_dsn.py`).
3. **Blind per-NPTH tiering** (zero refdes/net rules) on both FastRoute DSN exports (`run_blind.py:2568, 3068`) with `protect_mechanical_holes=True`:
   - `d_pad` = exact Shapely distance from NPTH drill (`drill_centerline`) to nearest plated pad polygon on the board.
   - Isolated (`d_pad >= 0.65 mm`): `0.50 mm` clearance; expand standalone mounting-hole rects (`run_blind.py:1023`) to all 4 `COPPER_LAYERS` (deduplicate against footprint `_npth_keepout_lines` if needed).
   - Pad-proximal (`d_pad < 0.65 mm`): `0.250 mm` clearance with **64-gon circumscribed convex hull** (`+0.001 mm` rounding guard → `~0.253 mm` max bulge on `d=3.3 mm`, safely clearing `LAN1.11/.13` `0.2614 mm` and `J1` `0.3976 mm`). Notch around `pad_union` ONLY if synthetic probe shows `J9.S1` escape is trapped!
4. **`direct_repair.py:134`:** Do **not** duplicate `np_thru_hole` obstacles (already added at `:131-138` on all 4 layers!). Simply pass `zone_clearance_mm=0.25` when `pad.type == "np_thru_hole"`.
5. **Acceptance:** synthetic straight-line NPTH regression test + tight-pad escape test + `pytest -q` + detached 7-board `optimize_pcb run --no-promote --variant dense-escape-repair --case-timeout 900` (`IsDaemon: true` + `.run/p2_01.log`), comparing honestly against `r2` anchor and legacy `20261122` baseline.
