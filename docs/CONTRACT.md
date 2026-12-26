# Design Contract Reference (`mechkit.toml` & `specs.json`)

Every `mechkit` project is driven by two files in the project root:

- **`mechkit.toml`** — design decisions (`[params]`) and gate configuration.
- **`specs.json`** — purchased component dimensions, each carrying provenance (`source`) and verification state (`status`).

Both files are validated strictly by [`mechkit/contract.py`](../mechkit/contract.py). Unknown tables or keys raise `ContractError` (a `P0` gate failure) so a typo can never silently disable a check.

---

## References & Hold-Point Propagation

Any numeric field in `mechkit.toml` (fasteners, tolerances, wires, rails, inspect section planes) accepts either a literal number or a string reference:

- `"params.<key>"` — reads from `[params]` in `mechkit.toml`.
- `"<part>.<dim>"` — reads from `specs.json`.
- `inf` — valid for `hole_mm` in `[[fastener]]` to denote a through hole; `nan` is always rejected.

Your CAD script should read the exact same values via `load_contract(HERE).value("...")` so CAD and lint cannot drift.

If a lint rule references a dimension in `specs.json` with `"status": "measure-before-print"`, the rule still evaluates using the provisional value, appends `[unmeasured: <ref>]` to its finding evidence, and lists the dimension under `HOLD POINTS` until you measure the physical part and change `status` to `"measured"`.

---

## `mechkit.toml` Schema

### `[project]`

| Key | Type | Default | Description |
|---|---|---|---|
| `name` | string | folder name | Project name used in reports, STEP root, and release filenames. |
| `specs` | string | `"specs.json"` | Relative path to vendor specs JSON. Optional unless explicitly set (if set and missing, fails). |
| `out` | string | `"out"` | Relative output folder for `inspect`, `release`, and `video`. |

### `[params]`

Free-form table of project decisions. Each entry is either a scalar (`floor_mm = 8.5`) or an inline table:

```toml
[params]
floor_mm = 8.5
bearing_seat_d_mm = { value = 22.12, tol_mm = 0.10, note = "printed hole, after test print" }
```

Allowed keys inside an inline param table: `value` (required, finite scalar), `tol_mm` (optional, `>= 0` finite), `note` (optional).

### `[freshness]`

Fails with `P0` if any artifact is missing or older than the newest source file by more than `slack_s`.

| Key | Type | Default | Description |
|---|---|---|---|
| `sources` | list[string] | *required* | Glob patterns relative to project root (e.g. `["assembly.py", "mechkit.toml", "specs.json"]`). |
| `artifacts` | list[string] | *required* | Glob patterns of generated outputs (e.g. `["exports/stl/*.stl"]`). |
| `slack_s` | float | `2.0` | Timestamp slack in seconds (handles git checkouts). |
| `rebuild` | string | `""` | Hint printed on failure (e.g. `"python assembly.py"`). |

### `[[fastener]]` *(array of tables — gate: `lint`)*

Checks `min_engage_mm <= screw_mm - clamped_mm - washer_mm <= hole_mm - bottom_clearance_mm` (`FAST-<id>`), plus optional head/tool access (`FAST-<id>-ACCESS`).

| Key | Required | Default | Description |
|---|---|---|---|
| `id` | yes | — | Unique identifier across all `[[fastener]]` rows. |
| `screw_mm` | yes | — | Nominal screw length (mm or ref). |
| `clamped_mm` | yes | — | Total clamped stack thickness (mm or ref). |
| `hole_mm` | yes | — | Usable blind-hole depth, or `inf` for through holes. |
| `min_engage_mm` | yes | — | Minimum required thread engagement (mm or ref). |
| `washer_mm` | no | `0.0` | Washer thickness subtracted from engagement. |
| `bottom_clearance_mm` | no | `0.5` | Reserve margin at the bottom of a blind hole. |
| `corridor_d_mm` | no | — | Access bore/counterbore diameter; requires `head_d_mm` and/or `tool_d_mm`. |
| `head_d_mm` | no | — | Screw head diameter (checked only with `corridor_d_mm`). |
| `tool_d_mm` | no | — | Driver/socket outer diameter (checked only with `corridor_d_mm`). |
| `access_clearance_mm` | no | `0.5` | Radial+diametral margin added to `max(head_d_mm, tool_d_mm)`. |
| `note` | no | — | Free-text engineering note. |

### `[[tolerance]]` *(array of tables — gate: `lint`)*

Evaluates 1D worst-case (`nom ± Σ|tol|`) and RSS (`nom ± k·√Σ(tol²)`) stackups (`TOL-<id>`).

| Key | Required | Default | Description |
|---|---|---|---|
| `id` | yes | — | Unique identifier across all `[[tolerance]]` rows. |
| `target_mm` | yes | — | `[min_mm, max_mm]` acceptable band (numbers or refs). |
| `contributors` | yes | — | List of contributor tables (schema below). |
| `mode` | no | `"worst-case"` | `"worst-case"` or `"rss"`. |
| `k` | no | `1.0` | Positive multiplier applied to RSS half-band only. |
| `severity` | no | `"P0"` | `"P0"` or `"P1"`. |
| `note` | no | — | Free-text note. |

Each item in `contributors`:

| Key | Required | Description |
|---|---|---|
| `spec` | XOR `nominal_mm` | Reference to a `specs.json` or `params.*` dimension. Inherits its `tol_mm` unless overridden. |
| `nominal_mm` | XOR `spec` | Explicit nominal value (number or ref). |
| `tol_mm` | if not on `spec` | Bilateral `±tol_mm` (`>= 0`). Missing tolerance is a `P0` error. |
| `sign` | no (`1`) | `1` or `-1` direction in the loop. |
| `name` | no | Label in findings (defaults to `spec`). |

### `[[wire]]` *(array of tables — gate: `lint`)*

Checks `load_a < fuse_a <= wire_rated_a` (`ELEC-<id>`), plus optional round-trip voltage drop (`ELEC-<id>-VDROP`).

| Key | Required | Description |
|---|---|---|
| `id` | yes | Unique identifier across all `[[wire]]` rows. |
| `load_a`, `fuse_a`, `wire_rated_a` | yes | Operating load, fuse rating, and conductor ampacity (A or ref). |
| `length_m`, `ohm_per_m`, `max_vdrop_v` | all three or none | One-way cable length (m), resistance (Ω/m), and drop limit (V). Checks `2 * length_m * load_a * ohm_per_m <= max_vdrop_v`. |
| `note` | no | Free-text note. |

### `[[rail]]` *(array of tables — gate: `lint`)*

Checks `Σ(loads) <= supply_rated_a * derate` (`ELEC-<id>`).

| Key | Required | Default | Description |
|---|---|---|---|
| `id` | yes | — | Unique identifier across all `[[rail]]` rows. |
| `loads` | yes | — | List of `{ name = "...", a = <num|ref> }` tables or bare numbers. |
| `supply_rated_a` | yes | — | Rated supply current (A or ref). |
| `derate` | no | `0.8` | Continuous derating factor in `(0, 1]`. |
| `note` | no | — | Free-text note. |

### `[bom]` *(gate: `bom`)*

| Key | Default | Description |
|---|---|---|
| `file` | `"bom.csv"` | CSV with `item` and `qty` columns, or JSON (`{item: qty}` or `[{"item", "qty"}]`). |
| `cad` | `"assembly"` | `"assembly"` (live CAD tree), path to a `.json` count/mates file, or path to a `.step` file. |
| `map` | `{}` | Table mapping `{ BOM_ITEM = "^regex$" }` for CAD parts lacking `metadata["bom"]`. |
| `non_cad` | `[]` | BOM items intentionally absent from CAD (e.g. fuses, adhesive); reported under `SKIPPED`. |

### `[dfm]` *(gate: `dfm`)*

| Key | Default | Description |
|---|---|---|
| `stl` | `"exports/stl"` | Folder containing exported `*.stl` files in print orientation. |
| `profile` | `generic_256` | Sub-table `[dfm.profile]`. Set `base = "generic_256"` or `"generic_256_keepout"` and override any [`FdmProfile`](../mechkit/profiles.py) field (`name`, `build_volume = [x, y, z]`, `keepout = [x, y]`, `layer`, `overhang_deg`, `bridge_fail`, `fos_peak`, `fos_creep`, etc.). |
| `load_reviews` | `None` | Optional path to JSON mapping `{ stl_stem: { sig, status, reason, cases } }` for layer-direction structural reviews. |

### `[clashes]` *(gate: `clashes`)*

| Key | Default | Description |
|---|---|---|
| `builder` | `[assembly].groups` or `"groups"` | Callable/dict in `[assembly].module` that builds the assembly. |
| `placer` | `None` | Optional callable `placer(**args) -> {part_name: cq.Location | shape}` so parts build once and move per pose. |
| `intended` | `[]` | Allowed-contact pairs: `[["part_a_regex", "part_b_regex", max_mm3], ...]`. |
| `tol_mm3` | `0.02` | Minimum boolean intersection volume (mm³) counted as a clash. |
| `pose` | `[{"tag": "installed"}]` | List of pose tables: `{ tag, args = {...}, expect_clash = false }`. Include at least one `expect_clash = true` control pose (missing triggers `P1 CTRL-NONE`; 0 clashes on a control pose fails `P0 CTRL-BLIND`). |

### `[assembly]` & `[[assembly.steps]]` *(gates: `bom`, `dfm`, `clashes`, `sequence`, `step`; commands: `inspect`, `release`, `video`)*

| Key | Default | Description |
|---|---|---|
| `module` | *required for CAD* | Python module defining the CadQuery assembly (e.g. `"assembly.py"`). |
| `groups` | `"groups"` | Function or dict returning nested `{ subassembly: [(name, shape, rgb[, metadata]), ...] }`. |
| `mates` | `None` | Function or list returning mate dicts (`coincident`, `concentric`, `distance`, `slider`, `revolute`, `gear_ratio`, `belt_tangent`). |
| `steps` | `None` | Either a function/list name in `module`, or inline `[[assembly.steps]]` tables. |

Allowed keys per `[[assembly.steps]]` entry:

| Key | Required | Description |
|---|---|---|
| `part_label` | recommended | Human-readable step name (defaults to `"step N"`). |
| `parts` | yes (unless `moves`) | List of CAD part names installed in this step. |
| `insertion_vector` | yes (unless `moves`) | `[dx, dy, dz]` in mm pointing **outward** from installed position toward where the part enters from. |
| `via` | no | Waypoint offsets `[[dx, dy, dz], ...]` from installed position outward for bent insertion paths. |
| `moves` | no | Sequential sub-moves `[{ parts, insertion_vector, via?, allow_overlap_mm3? }, ...]` within one step. |
| `path_check` | no (`true`) | Set `false` for flexible parts (cables, belts). Requires `skip_reason` or raises `P1`. |
| `skip_reason` | if `path_check = false` | Explanation printed under `SKIPPED`. |
| `allow_overlap_mm3` | no | Allowed installed overlap for modelled threads or press fits. |
| `step_num`, `qty`, `callout`, `seconds` | no | Optional step metadata used in `inspect` / `video`. |

### `[inspect]`, `[video]`, `[release]`

- **`[inspect]`**: `section_x`, `section_y`, `section_z` (plane coordinates in mm or refs; omitting all three cuts through the assembly midpoint on all axes), `cell_px` (default `640`).
- **`[video]`**: `title`, `subtitle`, `resolution = [w, h]`, `fps`, `step_seconds`, and `[video.camera."<part_label>"]` (`azimuth`, `elevation`, `view_radius`).
- **`[release]`**: `not_verified = ["..."]` — project-specific limitations prepended to the built-in `Not Verified In Software` section of `VERIFICATION_DOSSIER.md`.

---

## `specs.json` Schema

Top-level JSON object mapping part keys to component records. Duplicate keys are rejected, and `"params"` is reserved for `mechkit.toml`.

```json
{
  "bearing_608": {
    "mpn": "608-2RS",
    "vendor": "SKF",
    "note": "ISO 492 one-sided tolerances stored as midpoint +/- half width.",
    "od_mm": {
      "value": 21.9955,
      "tol_mm": 0.0045,
      "source": "ISO 492 Normal class, D 18-30: 22 +0/-0.009",
      "status": "datasheet"
    }
  },
  "motor": {
    "mpn": "EXAMPLE-NEMA17-48",
    "screw_hole_depth_mm": {
      "value": 4.5,
      "source": "seller listing, no drawing",
      "status": "measure-before-print",
      "note": "Clones vary. Turn an M3 screw in by hand and measure depth before assembly."
    }
  }
}
```

- **Part-level text keys** (ignored as dimensions): `mpn`, `vendor`, `description`, `note`, `url`.
- **Dimension object keys** (all other keys under a part):
  - `value` *(required)*: finite number or non-empty string.
  - `source` *(required)*: non-empty string naming the datasheet, standard, or measurement.
  - `status` *(required)*: `"datasheet"`, `"measured"`, or `"measure-before-print"`.
  - `tol_mm` *(optional)*: finite number `>= 0`.
  - `note` *(optional)*: string shown in hold-point checklists.
  - Any other key inside a dimension object fails `SPEC-<ref>` as `P0`.

---

## Gate Report Output (`mechkit.gate/1`)

`mechkit gate --json` writes pure JSON to `stdout` (redirecting any CAD kernel output to `stderr`):

```json
{
  "schema": "mechkit.gate/1",
  "mechkit": "0.2.0",
  "project": "Geared_Actuator",
  "ok": true,
  "exit_code": 0,
  "p0": 0,
  "p1": 0,
  "checks": 72,
  "cad_load_s": 1.93,
  "elapsed_s": 8.4,
  "gates": [ { "gate": "lint", "status": "PASS", "checks": 8, "p0": 0, "p1": 0, "findings": [ ... ] } ],
  "hold_points": [ { "id": "motor.screw_hole_depth_mm", "value": 4.5, "source": "...", "note": "...", "mpn": "..." } ],
  "skipped": [ { "gate": "sequence", "what": "Motor cable", "reason": "flexible, routed by hand" } ]
}
```
