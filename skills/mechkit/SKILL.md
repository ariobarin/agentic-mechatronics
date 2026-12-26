---
name: mechkit
description: Run deterministic hardware verification gates, visual inspection renders, and release dossiers on parametric CadQuery assemblies using mechkit (contract, lint, BOM, FDM DFM, multi-pose clashes, 3D insertion paths, AP214 STEP round-trip). Use when designing, editing, auditing, or releasing physical assemblies with mechkit.toml and specs.json.
---

# mechkit Hardware Verification Skill

Use `mechkit` as the compiler and test suite for parametric hardware projects. Never claim a mechanical, fastener, tolerance, wiring, or assembly check passed unless `mechkit gate` exited `0` on the current files.

## 1. Setup or Inspect the Project

- **New project:** scaffold a working contract and starter assembly:
  ```bash
  mechkit init <dir>
  ```
- **Existing project:** read `mechkit.toml` and `specs.json` first. Every design decision belongs in `[params]`; every purchased dimension belongs in `specs.json` with `value`, `source`, and `status` (`datasheet`, `measured`, or `measure-before-print`).
- Read dimensions in CAD code via `load_contract(HERE).value("...")` instead of hardcoding numbers.
- Never invent a vendor dimension. Enter the best available value with `"status": "measure-before-print"` and a `note` describing how to measure it with calipers.

## 2. Run the Gate Loop

After every edit to CAD, `mechkit.toml`, `specs.json`, or `bom.csv`, run:

```bash
mechkit gate <dir> --json
```

For fast iteration during pure-math edits (no CAD kernel load):

```bash
mechkit gate <dir> --only contract,lint --json
```

Parse the JSON (`schema: "mechkit.gate/1"`):
- `exit_code == 0` requires `p0 == 0` and every gate status `!= "FAIL"`.
- Inspect `gates[].findings[]` where `ok == false`.
- Inspect `hold_points[]` (open `measure-before-print` dimensions) and `skipped[]` (checks not run or not applicable).

### Fixing Failures Without Cheating

1. **Fix `P0`s in root-cause order:** `contract` → `lint` → `bom` → `dfm` → `clashes` → `sequence` → `step`.
2. **Stale STLs (`FRESH-*` or `DFM-*-EXPORT`):** re-run the project's STL export script (shown in `[freshness].rebuild`, e.g. `python assembly.py`) before re-running `mechkit gate`.
3. **Never weaken limits or delete checks to go green:**
   - Do not delete or zero out an `expect_clash = true` control pose (`CTRL-BLIND` means the clash checker is broken, not the pose).
   - Do not drop `tol_mm` or switch `worst-case` to `rss` unless engineering rationale justifies it and is recorded in `note`.
   - Do not set `path_check = false` on rigid parts; reserve it for genuinely flexible parts (cables, belts) with an explicit `skip_reason`.
4. **Never forge `measured`:** only change `"status": "measure-before-print"` to `"measured"` after a human provides physical caliper measurements.

## 3. Visual Inspection (`mechkit inspect`)

Once `mechkit gate` passes, render headless VTK inspection sheets:

```bash
mechkit inspect <dir>
```

Open and examine every generated PNG in `out/inspect/`:
- `ortho_6view.png` — overall envelope, proportions, mirrored features, part legend.
- `exploded.png` — build order, insertion vectors, screw and bearing alignment.
- `section_x.png`, `section_y.png`, `section_z.png` — wall thicknesses, thread/insert clearance, bearing seats, gear mesh (cut faces are outlined in red).

Ask concrete mechanical questions (*"Can a hex key reach every socket head?"*, *"Is any part floating or inverted?"*). Confirm every visual finding numerically and add a contract rule or pose if a gate missed it. If your environment cannot view images, explicitly report that visual inspection was not performed.

## 4. Release Bundle (`mechkit release`)

Only after all gates pass and visual inspection is clean:

```bash
mechkit release <dir>
```

`mechkit release` re-runs all seven gates and refuses to write if any gate fails. On success it writes `out/release/`:
- `<project>.step` (verified AP214 round-trip)
- `ASSEMBLY_TREE.md`
- `mates_and_joints.json`
- `gate_report.json`
- `VERIFICATION_DOSSIER.md`

## 5. Reporting Format

Always report exact numbers from `mechkit gate` / `mechkit release`:
- Status: `SOFTWARE-VERIFIED — READY FOR PROTOTYPE BUILD` (only when `mechkit release` succeeded) or `GATES FAILING`.
- Exact summary line: checks count, `P0` count, `P1` count, open hold points, skipped count.
- Open hold points requiring physical measurement before printing or energizing hardware.
- What was **not** verified in software (FEA, thermal/fault testing, real tolerances, electrical safety/certification).
