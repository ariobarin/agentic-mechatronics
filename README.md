![Agentic Mechatronics: deterministic hardware gates for parametric CAD assemblies](docs/media/og_agentic_mechatronics.png)

# Agentic Mechatronics

A part can have `0.0 mm³` overlap where it sits and still be physically impossible to assemble. `mechkit` is a deterministic hardware gate runner (`pytest` + `ruff` for parametric CAD assemblies) that exits `1` when geometry, fasteners, tolerances, or build order fail.

Run one command against the bundled [`examples/geared_actuator`](examples/geared_actuator/mechkit.toml) assembly:

```text
$ mechkit gate examples/geared_actuator
mechkit 0.2.0 gate: examples/geared_actuator

GATE      STATUS  CHECKS   P0   P1     TIME
contract  PASS        23    0    0   0.00 s
lint      PASS         8    0    0   0.00 s
bom       PASS        11    0    0   0.00 s
dfm       PASS         6    0    0   6.84 s
clashes   PASS         6    0    0   3.32 s
sequence  PASS        10    0    0   4.09 s
step      PASS         8    0    0   1.18 s

HOLD POINTS, measure before print (1)
  motor.screw_hole_depth_mm = 4.5 (seller listing, no drawing)
      Clones vary. Turn an M3 screw in by hand and measure how far it goes before you fit the M3x8 screws.

SKIPPED, not verified (5)
  bom: FUSE-2A (bought but not modelled in the CAD)
  dfm: strength across layers (no [dfm] load_reviews)
  dfm: output_shaft (no DFM rules for process CNC)
  sequence: Motor cable (flexible, routed by hand)
  step: mate M008 (gear_ratio pinion_15t / wheel_37t: geometry cannot prove it)

PASS  72 checks, 0 P0, 0 P1, 1 hold point, 5 skipped  [21.3 s, 5.8 s of it loading the CAD]
```

Inject four silent hardware bugs with [`break_demo.py`](examples/geared_actuator/break_demo.py); every one turns the gate red:

![Four hardware traps caught by mechkit: trapped gear, blind-hole bottoming, 1D bearing-seat tolerance stackup, and blind-checker control pose guard](docs/media/mechkit_four_traps.png)

```text
$ python examples/geared_actuator/break_demo.py

CAUGHT  Trapped gear: a 3.2 mm dust lip under the rim
        mechkit gate --only clashes,sequence  ->  exit 1
        P0  SEQ-07: Wheel 37T: trapped: 0.0 mm3 overlap where installed, first contact after 6.58 mm, 11.7 mm3 at 13.06 mm
        the clashes gate alone passes this design

CAUGHT  Bottomed screw: M3x10 instead of M3x8
        mechkit gate --only lint  ->  exit 1
        P0  FAST-motor: bottoms out: 10 - 4 clamped = 6.00 mm deep, but only 4.00 mm is usable in a 4.5 mm hole [unmeasured: motor.screw_hole_depth_mm]

CAUGHT  Failed stack: bearing seat 0.1 mm smaller
        mechkit gate --only lint  ->  exit 1
        P0  TOL-bearing_seat: nominal 0.024, worst case -0.080 to 0.129, RSS -0.076 to 0.125, OUTSIDE 0 to 0.25 mm (worst-case); largest contributor printed seat +/-0.1

CAUGHT  Blind control: the pose that must clash does not
        mechkit gate --only clashes  ->  exit 1
        P0  CTRL-BLIND: control pose 'CONTROL cover 2 mm too low' must clash, and 0 clashes were found: the check is blind

4 of 4 caught
```

## Quickstart

Requires Python 3.11+ (tested on Windows 11 and Raspberry Pi 5 ARM64 Linux / Python 3.13). Do **not** run `pip install mechkit` (that PyPI name belongs to an unrelated package).

```bash
git clone https://github.com/ariobarin/agentic-mechatronics
cd agentic-mechatronics

python3 -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate

pip install -e ".[dev]"       # pure-Python core + pytest: <2 s, zero C++ deps
pytest -m "not slow"          # 55 core unit tests in ~3 s

pip install -e ".[cad]"       # adds CadQuery + VTK for DFM, clashes, insertion paths, STEP, and inspect PNGs
mechkit gate examples/geared_actuator
python examples/geared_actuator/break_demo.py
```

On headless Linux / Raspberry Pi hosts without an active display, run `mechkit inspect` under Xvfb (`sudo apt install xvfb` or `libosmesa6`):

```bash
xvfb-run -a -s "-screen 0 1280x1024x24" mechkit inspect examples/geared_actuator
```

`ffmpeg` is **not** required for the quickstart, tests, gates, or `mechkit inspect`; it is only needed if you run `mechkit video`.

![Geared Actuator exploded along its insertion vectors](docs/media/geared_actuator_exploded.png)

## CLI

| Command | What it does |
|---|---|
| `mechkit init [dir]` | Scaffolds a starter `mechkit.toml`, `specs.json`, `assembly.py`, and `bom.csv` |
| `mechkit gate [dir]` | Runs `contract`, `lint`, `bom`, `dfm`, `clashes`, `sequence`, and `step`; exits `1` on any open P0 (`--json`, `--only`, `--skip`, `--report`) |
| `mechkit inspect [dir]` | Renders headless VTK PNGs (`ortho_6view.png`, `exploded.png`, `section_x/y/z.png`) for human or vision-model review ([example ortho](docs/media/geared_actuator_ortho.png)) |
| `mechkit release [dir]` | Runs every gate; if all pass, writes AP214 `.step`, `ASSEMBLY_TREE.md`, `mates_and_joints.json`, `gate_report.json`, and `VERIFICATION_DOSSIER.md` |
| `mechkit video [dir]` | Optional piece-by-piece assembly MP4 + contact sheet (requires `ffmpeg` on PATH) |

## Documentation

| File | Purpose |
|---|---|
| [docs/METHODOLOGY.md](docs/METHODOLOGY.md) | The four real engineering scars that created these gates, and the 1:1 verification map |
| [docs/CONTRACT.md](docs/CONTRACT.md) | Complete schema reference for `mechkit.toml` and `specs.json` |
| [skills/mechkit/SKILL.md](skills/mechkit/SKILL.md) | Drop-in Agent Skill for Claude Code, Codex, Cursor, and Antigravity |
| [prompts/HARDWARE_AGENT_PROMPT.md](prompts/HARDWARE_AGENT_PROMPT.md) | Drop-in `AGENTS.md` / `CLAUDE.md` engineering loop bound to `mechkit` |
| [mechkit/README.md](mechkit/README.md) | Python API and module architecture for `mechkit` v0.2 |

## Real-World Dogfooding: 367-Part G0-180 Printer

Running `mechkit gate p180-mini` against the real 367-part **G0-180** printer ([`p180-mini/mechkit.toml`](https://github.com/ariobarin/g0/blob/main/p180-mini/mechkit.toml)) evaluates **578 checks** in one command:
- **Clashes:** `0` collisions across 12 travel poses (365 rigid parts) with mandatory `expect_clash` control pose verified.
- **Build order, DFM & STEP:** all `367` parts installed once, `16/16` STLs makeable (`0` failures), and `367/367` STEP parts verified on read-back.
- **Electrical lint caught 2 real P0s (exit `1`):** flagged the unfused 22 AWG hotend (paired `6 A`), fan, and probe (`3 A`) branches powered off the 24 V PSU (`12.3 A` overload limit) with no inline branch fuse protection — proving the gate refuses to exit `0` until real hardware risks are resolved.

## Origin & Verification Boundary

`mechkit` is the standalone, project-agnostic CLI extracted from the verification modules (`pseries_kit/` and per-printer linters) developed for two full parametric virtual prototypes: the **G0-300** (517 parts, CoreXY) and **G0-180** (367 parts, cantilever) printers at [g0.ariobarin.com](https://g0.ariobarin.com) and [github.com/ariobarin/g0](https://github.com/ariobarin/g0). See [docs/METHODOLOGY.md](docs/METHODOLOGY.md#four-scars-that-built-these-gates) for the four physical failure modes that shaped these gates.

**Scope.** `mechkit` ships deterministic checkers for CadQuery parametric assemblies, FDM makeability (with an extensible process-checker hook), fasteners, 1D worst-case and RSS tolerance stacks, wire/fuse and rail budgets, BOM parity, multi-pose B-Rep clashes with mandatory `expect_clash` control poses, swept 3D insertion paths, AP214 STEP round-trip + B-Rep mates, and headless VTK inspection sheets. Pair with dedicated FEA, thermal, or PCB DRC tools as needed.

**Status: v0.2, ready for parametric hardware workflows.** Deterministic gates catch encoded geometry, fastener, and build-order defects before you cut aluminum or start a 14-hour print; first-article caliper inspection closes the physical loop.

MIT License (see [LICENSE](LICENSE)).
