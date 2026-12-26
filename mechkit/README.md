# `mechkit` v0.2 — Architecture & Python API

`mechkit` is a modular hardware gate runner and verification library for parametric CadQuery assemblies.

- **Pure-Python core** (`pip install -e .`): `cli`, `contract`, `findings`, `lint`, `profiles`, and `gates` (for `contract`, `lint`, and JSON `bom`) depend only on the Python 3.11+ standard library.
- **CAD & visual extra** (`pip install -e ".[cad]"`): adds CadQuery (`>=2.6`), NumPy, SciPy, Trimesh, Numba, VTK, and Pillow for `dfm_fdm`, `verify`, `step_tree`, `inspect`, and `release`.
- **Optional video extra** (`pip install -e ".[video]"` + `ffmpeg`/`ffprobe` on PATH): enables `mechkit video`.

Imports at the package root are lazy (`mechkit/__init__.py` uses `__getattr__`), so `import mechkit` never loads CadQuery or VTK until you access a CAD symbol.

Do **not** install via `pip install mechkit` (that PyPI name belongs to an unrelated package). Install from a clone of this repository:

```bash
pip install -e .          # pure-Python core
pip install -e ".[cad]"   # full CAD + inspection stack
pip install -e ".[dev]"   # adds pytest
```

Run tests:

```bash
pytest -m "not slow"      # fast core unit tests (55 tests, pure Python)
pytest                    # full suite including CAD kernel & video tests
```

> **Windows multiprocessing note:** scripts calling `parallel_dfm_check`, `parallel_pose_clash_check`, or `check_build_sequence` directly must wrap execution in `if __name__ == "__main__":`.

---

## Module Map

| Module | Layer / Role | Dependencies |
|---|---|---|
| [`cli.py`](cli.py) | `mechkit` CLI (`init`, `gate`, `inspect`, `release`, `video`) and `--json` stdout isolation | stdlib (+ lazy CAD) |
| [`contract.py`](contract.py) | Strict loader/validator for `mechkit.toml` and `specs.json`, reference lookup, freshness, hold points | stdlib |
| [`findings.py`](findings.py) | `Finding` dataclass (`id`, `gate`, `severity`, `ok`, `evidence`, `detail`) and `broken()` helper | stdlib |
| [`lint.py`](lint.py) | Deterministic rules: `check_fastener`, `check_tolerance`, `check_wire`, `check_rail`, `check_bom`, `run_lint` | stdlib |
| [`profiles.py`](profiles.py) | `FdmProfile` machine/process limits and `profile_from_config()` | stdlib |
| [`gates.py`](gates.py) | `Project` loader and the seven gate runners (`contract`, `lint`, `bom`, `dfm`, `clashes`, `sequence`, `step`) + `run_gates()` | stdlib (+ lazy CAD) |
| [`release.py`](release.py) | Atomic `release()` staging, input SHA-256 hashing, and `VERIFICATION_DOSSIER.md` generation | stdlib (+ `gates`) |
| [`dfm_fdm.py`](dfm_fdm.py) | Facet + Numba raster-slice FDM makeability checker (`check_stl`, `check_mesh`) | `[cad]` |
| [`verify.py`](verify.py) | `parallel_dfm_check`, `check_insertion_path`, `check_build_sequence`, `parallel_pose_clash_check`, `common_volume` | `[cad]` |
| [`step_tree.py`](step_tree.py) | Hierarchical AP214 STEP export (`export_hierarchical_step`), `STEPCAFControl_Reader` round-trip (`read_step_tree`, `verify_step_tree`), and B-Rep mate measurement | `[cad]` |
| [`inspect.py`](inspect.py) | Headless off-screen VTK + Pillow sheet renderer (`render_inspection`: ortho 6-view, exploded, X/Y/Z sections) | `[cad]` |
| [`video.py`](video.py) | Piece-by-piece assembly MP4 renderer (`render_piece_by_piece_video`, `make_contact_sheet`) | `[cad]` + `ffmpeg` |
| `_rays.py`, `_scene.py` | Internal ray-scan sweep accelerator and shared VTK/Pillow tessellation helpers | `[cad]` |
| `template/` | Project template copied by `mechkit init` | data |

---

## Python API Quick Reference

### 1. Contract & Pure-Python Lint

```python
from mechkit import load_contract, check_fastener, check_tolerance, check_wire, check_rail, check_bom

c = load_contract("examples/geared_actuator")
floor = c.value("params.floor_mm")
od = c.value("bearing_608.od_mm")
holds = c.hold_points()

findings = check_fastener("motor", screw_mm=8.0, clamped_mm=4.0, hole_mm=4.5, min_engage_mm=3.0)
stack = check_tolerance("seat", [("seat", 22.12, 0.10, 1), ("608", 21.9955, 0.0045, -1)], [0.0, 0.25], mode="worst-case")
wire = check_wire("motor", load_a=1.5, fuse_a=2.0, wire_rated_a=3.0, length_m=1.0, ohm_per_m=0.053, max_vdrop_v=0.5)
rail = check_rail("24v", [("motor", 1.5), ("ctrl", 0.2)], supply_rated_a=2.5, derate=0.8)
bom = check_bom({"BRG-608": 2}, {"BRG-608": 2}, non_cad=["FUSE-2A"])
```

### 2. Running Gates Programmatically

```python
from mechkit.gates import run_gates
from mechkit.release import release

report, project = run_gates("examples/geared_actuator", only=["contract", "lint"])
assert report["ok"] and report["p0"] == 0

report, outcome = release("examples/geared_actuator")  # writes out/release/ only if all 7 gates pass
```

### 3. Geometry Verification (`[cad]`)

```python
from mechkit import (
    FdmProfile,
    parallel_dfm_check,
    check_insertion_path,
    check_build_sequence,
    parallel_pose_clash_check,
)

# FDM makeability (swap `checker="pkg.mod:fn"` to plug in another process)
dfm = parallel_dfm_check("examples/geared_actuator/exports/stl", profile=FdmProfile(build_volume=(220, 220, 220)))

# Single-part swept insertion path (axis_vec points outward from installed position)
path = check_insertion_path(gear_shape, housing_shape, axis_vec=(0, 0, 1), travel_mm=60.0)
# path["status"] in {"clear", "trapped", "interferes"}

# Full build-order sweep (supports `via` bent paths, `moves`, `allow_overlap_mm3`, and `path_check=False`)
seq = check_build_sequence(steps_manifest)

# Multi-pose exact B-Rep clashes with mandatory control pose
clashes = parallel_pose_clash_check(
    "examples/geared_actuator/assembly.py",
    [("crank 0", {"crank_deg": 0}), ("CONTROL", {"cover_drop_mm": 2.0})],
    intended_mesh_pairs=[("pinion_15t", "wheel_37t", 0.5)],
    builder="groups",
    placer="place",
    expect_clash=["CONTROL"],
)
```

### 4. Hierarchical AP214 STEP & Mates (`[cad]`)

```python
from mechkit import export_hierarchical_step, read_step_tree, verify_step_tree

groups = {
    "01_Housing": [("housing", housing_shape, (0.72, 0.75, 0.79), {"source": "MAKE", "process": "FDM", "bom": "HOUSING"})],
    "02_Drive": [("motor", motor_shape, (0.16, 0.18, 0.21), {"source": "BUY", "bom": "MOTOR"})],
}
res = export_hierarchical_step(
    "Actuator",
    groups,
    "out/actuator.step",
    mates=[{"type": "coincident", "parts": ["housing", "motor"]}],
)
```

Part names must be unique across the entire tree. By default `verify=True` reads the STEP back through OpenCASCADE `STEPCAFControl_Reader` and raises if hierarchy, names, colors, solid counts, volumes, or centers of mass diverge. Sidecar files `ASSEMBLY_TREE.md` and `mates_and_joints.json` are written next to the STEP file (or into `sidecar_dir`).

### 5. Visual Inspection & Assembly Video (`[cad]`)

```python
from mechkit import render_inspection, render_piece_by_piece_video

sheets = render_inspection(
    parts={"housing": (housing_shape, (0.72, 0.75, 0.79))},
    out_dir="out/inspect",
    title="Actuator",
    steps=steps_manifest,               # enables exploded.png
    sections={"x": 0.0, "y": 0.0, "z": 16.0},
)

# Optional: requires ffmpeg and ffprobe on PATH
film = render_piece_by_piece_video(
    steps_manifest,
    "out/video/actuator.mp4",
    title="Actuator",
    subtitle="Piece by piece",
    path_results=seq,
)
```
