# Hardware Verification Methodology

Coding agents succeed because compilers and test suites reject bad edits in seconds. Hardware has no default compiler: a CAD kernel will happily export a gear that cannot enter its housing, a screw that bottoms out before clamping, or a stale STL exported three commits ago.

`mechkit` turns physical invariants into deterministic gates that exit `1` on any blocking defect (`P0`), print open caliper checks as **hold points**, and list everything left unverified under **skipped**.

## Four Scars That Built These Gates

Every gate in `mechkit` exists because a real failure slipped past earlier checks on the 517-part **G0-300** and 367-part **G0-180** virtual prototypes ([g0.ariobarin.com](https://g0.ariobarin.com), [github.com/ariobarin/p-series](https://github.com/ariobarin/p-series)):

| Failure caught | Why existing checks missed it | What `mechkit` enforces now |
|---|---|---|
| **Trapped 37-tooth gear.** Gear and shaft sat inside a one-piece housing with `0.0 mm³` overlap and zero route through the rim. | Static lint, DFM, and multi-pose clashes only inspect parts *where they sit*. | **`sequence` gate**: sweeps every part out along its real insertion path (ray scan + exact B-Rep booleans) against all earlier parts in build order. |
| **Structural shaft nut.** A belt tensioner showed a creep safety factor of `1.51` with its shaft nut tight and `0.77` with it loose (limit `1.38`). | The CAD geometry is identical in both states; assembly fault states were never analysed as load cases. | **`[dfm] load_reviews` + hold points**: ties hand/FEA load reviews to a geometry hash (`signature`) so edits invalidate stale reviews, and surfaces assembly-critical checks in the release dossier. |
| **Layer-splitting bearing clamp.** Tightening the fasteners pulled a printed clamp apart across its Z layers (`FoS 0.73` vs limit `3.0`; redesigned as a solid separately printed V-block cap at `3.74`). | No rule checked print orientation against clamping load across Z layers. | **`dfm` gate**: evaluates every printed STL *in its exported print orientation*, verifies STL-to-CAD volume parity, and checks optional `load_reviews` against `fos_peak` / `fos_creep`. |
| **Electrical diagram and DC arc traps.** A wiring diagram showed 24 V input reversed while the text table was right; a thermal cut-off rated for `250 V AC` had no rating to break `9 A DC`. | Lint checked tables, not drawings; `"250 V"` looked safe without checking DC breaking ratings. | **Single contract + `wire`/`rail` lint + `inspect` visual review**: shared references in `mechkit.toml`/`specs.json`, fuse-before-wire checks, and explicit `Not Verified In Software` disclosure for electrical safety and certification. |

*(Safety factors above were computed from assumed material allowables prior to physical prototyping.)*

---

## Gate-by-Gate Verification Map

`mechkit gate` runs seven gates from fastest (milliseconds, standard library only) to slowest (exact OpenCASCADE B-Rep booleans), followed by visual inspection (`mechkit inspect`) and gated release (`mechkit release`).

Severity is binary:
- **`P0`**: blocks release and forces exit code `1` (cannot be built, cannot work, broken config, crashed gate, or blind control check).
- **`P1`**: reported in CLI output and dossier without flipping exit code `1` (warnings such as orphan BOM lines, FDM overhang warnings, or missing `expect_clash` control poses).

### 1. `contract` — Single Source of Truth & Freshness

- Reads `mechkit.toml` (design decisions in `[params]`, gate configs) and `specs.json` (purchased component dimensions with `value`, `source`, `status`, and optional `tol_mm`).
- Rejects unknown TOML tables or keys with `ContractError` so a misspelled check can never silently fail to run.
- Validates every vendor dimension has a finite value, a non-empty `source`, and a valid `status` (`datasheet`, `measured`, or `measure-before-print`).
- Checks `[freshness]`: every artifact (such as exported STLs) must be newer than every listed source file within `slack_s` (default `2.0 s`). Stale exports fail as `P0`.
- Collects every `measure-before-print` dimension into the report's **hold points** list.

### 2. `lint` — Fasteners, 1D Tolerance Stacks, and Wiring

Pure standard library; runs in milliseconds after every edit. All numeric fields accept direct numbers or references (`"params.floor_mm"`, `"screw_m3x8.length_mm"`). Any finding computed from a `measure-before-print` dimension is tagged `[unmeasured: <ref>]` so you know the pass is provisional until calipers confirm the input.

- **`[[fastener]]`**: verifies thread engagement (`min_engage_mm <= screw_mm - clamped_mm - washer_mm <= hole_mm - bottom_clearance_mm`; `hole_mm = inf` for through holes) and optional straight-line head/tool corridor clearance (`corridor_d_mm >= max(head_d_mm, tool_d_mm) + access_clearance_mm`).
- **`[[tolerance]]`**: computes both worst-case (`nom ± Σ|tol|`) and RSS (`nom ± k·√Σ(tol²)`) against `target_mm = [min, max]`, failing if the chosen `mode` (`worst-case` or `rss`) falls outside bounds and naming the largest contributor. Missing `tol_mm` is a `P0` ("unknown is not zero").
- **`[[wire]]`**: enforces `load_a < fuse_a <= wire_rated_a` so the fuse carries normal load and blows before the conductor overheats, plus optional round-trip voltage drop (`2 * length_m * load_a * ohm_per_m <= max_vdrop_v`).
- **`[[rail]]`**: enforces `Σ(loads) <= supply_rated_a * derate` (default `derate = 0.8`).

### 3. `bom` — CAD-to-BOM Parity

- Compares `bom.csv` (or JSON BOM) quantities against counted parts in the CAD assembly (or a JSON/STEP source), mapping part names via part metadata `bom`, `[bom.map]` regexes, or exact part name.
- Missing BOM items or short quantities (`bom < cad`) fail as `P0`.
- Orphan BOM items not in CAD (`cad == 0`) raise `P1` unless explicitly declared in `non_cad` (e.g. fuses, grease, wire), which are then transparently listed under `SKIPPED`.

### 4. `dfm` — Process Makeability & Export Parity

- Evaluates every STL in `[dfm].stl` **in its exported print orientation** against `[dfm.profile]` (`FdmProfile`, default 256 mm cube) using facet geometry and Numba-accelerated raster slices:
  - watertightness and single-body check, build volume fit (orthogonal, diagonal, brim margin, keepout zone),
  - mid-air islands, cantilevers, bridge spans and awkward multi-direction bridges, steep curved roofs,
  - bed contact ratio, slenderness ratio, thin walls, thin skins, and optional geometry-hashed `load_reviews` (`fos_peak`, `fos_creep`).
- Cross-checks every `MAKE` + `FDM` part in the CAD tree against its exported STL: missing STLs or volume mismatch `> max(1%, 1.0 mm³)` fail as `P0` (`DFM-<part>-EXPORT`).
- Non-FDM `MAKE` parts (e.g. `CNC`) are reported explicitly under `SKIPPED` rather than silently passed.
- The underlying `parallel_dfm_check(..., checker="module:fn")` hook accepts custom process checkers for other manufacturing processes.

### 5. `clashes` — Multi-Pose Booleans & Control Poses

- Evaluates exact OpenCASCADE B-Rep common volume for every close pair of parts across every pose in `[clashes].pose` (using fast `placer` transforms when provided, or full `builder` rebuilds).
- Pairs listed in `intended` (e.g. meshing gear teeth up to `0.5 mm³`) are separated from unintended clashes; any pair exceeding `tol_mm3` (default `0.02 mm³`) fails as `P0`.
- **Mandatory control poses (`expect_clash = true`):** every assembly should include at least one intentionally broken pose (e.g. cover dropped 2 mm into the housing). If a control pose returns `0` clashes, the gate fails with `P0 CTRL-BLIND` — proving the clash checker is actually wired and sensitive. Omitting control poses altogether raises `P1 CTRL-NONE`.

### 6. `sequence` — Swept 3D Build-Order Proofs

- Walks `[[assembly.steps]]` in build order and checks every step against all previously installed parts.
- Each move is swept along `insertion_vector` (or multi-leg `via` waypoints, or sequential `moves`) using a dense ray scan across the full travel to catch thin lips between sample points, confirmed by exact B-Rep boolean overlap.
- Classifies each step as `clear`, `trapped` (`0.0 mm³` installed overlap, blocked along exit path), `interferes` (clashes where installed), `skipped` (only when `path_check = false` with a `skip_reason`, e.g. flexible cables), or `error`.
- Enforces `SEQ-COVERAGE`: every part in the CAD tree must be installed exactly once (neither omitted nor duplicated).

### 7. `step` — AP214 Round-Trip & B-Rep Mate Measurement

- Exports a hierarchical AP214 STEP file preserving nested subassemblies, unique part names, and RGB colors.
- Reads the file back independently via OpenCASCADE `STEPCAFControl_Reader` and verifies schema, subassembly hierarchy, part names, colors, solid counts, volumes, and centers of mass (`STEP-ROUNDTRIP`).
- Writes `ASSEMBLY_TREE.md` and `mates_and_joints.json`. For geometrically measurable mate types (`coincident`, `concentric`, `revolute`, `distance`), measures the actual B-Rep solids and fails (`P0`) if the declared mate is not present. Non-geometric mates (e.g. `gear_ratio`, `belt_tangent`, `slider`) are listed under `SKIPPED`.

### 8. `inspect` — Headless Visual Review

Numbers miss mirrored geometry, upside-down text, blocked screw heads, and misrouted clearances. `mechkit inspect` renders off-screen VTK PNGs with Pillow annotations (no display server, no `ffmpeg`):
- `ortho_6view.png`: Front, Back, Left, Right, Top, Bottom (shared scale + scale bar), Iso, and part legend.
- `exploded.png`: parts translated outward along their `insertion_vector` with leader-line part names.
- `section_x.png`, `section_y.png`, `section_z.png`: planar cuts with cut faces in full color outlined in red.

Inspect these sheets with targeted questions (*"Which fastener heads lack vertical driver clearance?"*, *"Does the bearing seat shoulder face the right side?"*), then confirm every visual suspicion with a numeric check or new gate rule.

### 9. `release` — Atomic Evidence Bundle

`mechkit release` runs all seven gates into a staging directory. If **any** gate fails — or if no STEP file can be produced — nothing is written to `out/release/`. When all gates hold, it writes five synchronized files:

1. `<project>.step` — verified AP214 assembly
2. `ASSEMBLY_TREE.md` — hierarchy, counts, and volumes
3. `mates_and_joints.json` — part metadata and measured mate status
4. `gate_report.json` — machine-readable `mechkit.gate/1` report
5. `VERIFICATION_DOSSIER.md` — human-readable dossier stamped `SOFTWARE-VERIFIED — READY FOR PROTOTYPE BUILD` with open hold points, every check's evidence, every skipped item, an explicit **Not Verified In Software** list, and SHA-256 hashes of every input file.

---

## Human Hold Points & Independent Audits

Software verification proves internal consistency against your declared contract; it cannot verify physical reality.

- **Never fake `measured`.** Keep unconfirmed vendor dimensions at `status = "measure-before-print"` until a human measures the physical part with calipers, updates `specs.json`, and re-runs `mechkit gate`.
- **Audit with a fresh context.** Before cutting metal or ordering PCBs, have a second engineer — or a clean-context agent given only the files and `mechkit inspect` PNGs — try to break the design. Turn every valid finding into a contract rule or control pose so it cannot recur.
- **Close the loop on unit #1.** Build one prototype, measure critical fits and temperatures, feed measured values back into `specs.json` and `[params]`, and re-run `mechkit release` before batch production.
