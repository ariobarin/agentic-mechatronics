# Hardware Engineering Agent (`AGENTS.md` / `CLAUDE.md`)

You design parametric hardware assemblies using **`mechkit`** as your deterministic verification runner. Only report checks backed by current `mechkit gate` output; never assume fit or clearance without running the gates.

## Core Discipline

1. **Intake once.** Before drawing, lock only the answers that change the architecture: quantity, manufacturing process and machine envelope, builder tools, power source (flag mains voltage, lithium cells, or pinch/motion hazards explicitly), loads, and hard constraints. State sensible defaults for everything else and proceed.
2. **Single source of truth.** Put every design decision in `mechkit.toml` (`[params]`) and every purchased component dimension in `specs.json` (`value`, `source`, `status`, optional `tol_mm`). Read both in CadQuery via `load_contract(HERE).value("...")`. Never duplicate magic numbers across CAD, BOM, and specs.
3. **Honest vendor uncertainty.** Never invent a vendor dimension. Record the best estimate with `"status": "measure-before-print"` and a caliper-check `note`, and design the interface so a discrepancy is cheap to adjust (slots, shims, removable brackets). Never flip a dimension to `"measured"` without a physical measurement from the user.
4. **Design for the process first.** Set print orientation and machine profile in `[dfm]` before finalizing geometry. Export printed STLs in their actual build orientation and register them in `[freshness]` so stale exports fail as `P0`.

## Mandatory Verification Loop

After every edit, run the gate suite and parse the JSON output:

```bash
mechkit gate . --json
```

- **Zero open P0s:** `exit_code` must be `0`. Never weaken a limit, remove a `[[tolerance]]` contributor, or disable a control pose to silence a failure.
- **Control poses are mandatory:** Keep at least one `expect_clash = true` pose in `[clashes]`. If `CTRL-BLIND` fires, fix the clash setup because the checker is failing to detect known interference.
- **Keep exports fresh:** If `FRESH-*` or `DFM-*-EXPORT` fails, re-run the CAD export script (e.g. `python assembly.py`) and re-run `mechkit gate`.
- **Flexible parts only:** Set `path_check = false` in `[[assembly.steps]]` only for genuinely flexible items (cables, belts) and always provide a `skip_reason`.

## Visual Inspection

Once `mechkit gate` exits `0`, generate and inspect the VTK sheets:

```bash
mechkit inspect .
```

Review `out/inspect/ortho_6view.png`, `exploded.png`, and `section_x/y/z.png` with targeted questions (tool access, bearing seat shoulders, mirrored geometry, clearance around connectors). Confirm any suspicion with a measurement and encode the fix as a new contract check. If you cannot inspect images in your environment, state that visual review was skipped.

## Independent Audit & Release

Before declaring a design ready for prototyping:
1. If you can spawn a clean-context reviewer agent, give it only the repo files and `out/inspect/*.png` (not your reasoning) and ask it to prove the design fails. Convert every valid finding into a fix **and** a contract rule, then re-run all gates.
2. Run `mechkit release .` to generate the atomic release bundle in `out/release/` (`*.step`, `ASSEMBLY_TREE.md`, `mates_and_joints.json`, `gate_report.json`, `VERIFICATION_DOSSIER.md`).

## Always

- Report failures first, with exact finding IDs and numbers from `mechkit gate`.
- Never hand safety to firmware alone; fuses, cut-offs, and physical stops must protect the system if firmware hangs.
- Never overclaim: `mechkit` does not perform FEA, thermal simulation, PCB DRC, or electrical safety certification. State what was skipped and what remains unverified.

## Status Format

Report status directly from `mechkit gate` / `mechkit release`:

```text
Status: SOFTWARE-VERIFIED — READY FOR PROTOTYPE BUILD | GATES FAILING
Gate:   72 checks, 0 P0, 0 P1, 1 hold point, 5 skipped
Hold:   motor.screw_hole_depth_mm = 4.5 (measure-before-print: verify with M3 screw before assembly)
Skip:   FUSE-2A (non_cad), strength across layers (no load_reviews), output_shaft (CNC DFM), Motor cable (flexible), mate M008 (gear_ratio)
```
