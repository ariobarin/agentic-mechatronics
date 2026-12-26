# The 8-layer hardware verification architecture

Each layer catches a class of error the layers before it cannot see. Build them in order. A small product needs a small version of each layer, but skipping one leaves its errors for the workshop to find.

| Layer | Question it answers | In `mechkit`? |
|---|---|---|
| [0. Single source of truth](#layer-0-single-source-of-truth) | Do all files describe the same product? | Pattern below |
| [1. Intake gate](#layer-1-intake-gate) | Do we know enough to draw? | In the prompt |
| [2. Process-aware DFM](#layer-2-process-aware-dfm) | Can this process make this part? | FDM; other processes plug in |
| [3. Hardware linting](#layer-3-hardware-linting) | Does any known rule fail? | Pattern below |
| [4. Physics and motion](#layer-4-physics-and-motion) | Does it hold, stay cool and move freely? | Clash check; bring your own solvers |
| [5. Build sequence](#layer-5-build-sequence) | Can it be put together? | Yes |
| [6. Independent audit](#layer-6-independent-audit) | What did our own rules miss? | In the prompt |
| [7. Visual review](#layer-7-visual-review) | Does it look right? | Assembly film |

Severity is the same everywhere. **P0:** someone can be hurt, or it cannot be built or cannot work. **P1:** it works, but margin, life or instructions are inadequate. **P2:** polish.

---

## Layer 0: Single source of truth

Two files own every number:

- **`params.py`** holds what you decide: envelope, wall, clearances, positions, travel.
- **`component_specs.json`** holds what you buy: dimensions, ratings, thread depths, each with its source.

CAD, FEA, BOM and simulation *import* these files, so they cannot drift. Firmware configs, wiring tables, manuals and web pages usually need their own copy of a number. Generate those copies, or have the linter compare each one with the source.

```json
"usb_c_receptacle": {
  "mpn": "EXAMPLE-16P",
  "shell_width_mm": {"value": 8.94, "source": "datasheet rev C, p. 2", "status": "datasheet"},
  "shell_overhang_mm": {"value": 1.1, "source": "seller photo", "status": "measure-before-print"}
}
```

> **Lesson.** Published documents are part of the product. One of our audits found the design files correct while the web page still told the builder to wire around the mains switch.

## Layer 1: Intake gate

Before drawing, lock the answers that would change the architecture:

| Lock | Because it decides |
|---|---|
| Quantity: 1, 10 or 10,000 | Process, tooling, how much hand work is acceptable |
| Process and machines available | Minimum wall, tolerance, part size, material |
| Tools and skill of the builder | Fasteners, soldering, press fits, calibration |
| Power: battery, low-voltage supply or mains | Isolation, fusing, certification |
| Loads, duty cycle, environment | Material, creep, sealing, thermal design |
| Budget and deadline | Buy or make |
| Hard constraints | Mass, size, noise, regulations, parts already owned |

Ask once, in one message, and only where the answer changes the design. For everything else, state a default and carry on.

**Unknown vendor dimensions** get neither a guess nor a stop. Record the best value, tag it `measure-before-print`, and design so that a wrong value costs little: a slot, a shim, a separate small bracket. The linter lists every open tag. No part that depends on one is released until someone has used calipers.

## Layer 2: Process-aware DFM

The process comes first and the shape follows. These are starting points; the shop's own capability sheet wins.

| Process | What usually goes wrong | Starting rules |
|---|---|---|
| **FDM** | Load pulls layers apart; plastic creeps under constant load | Put tension in the layer plane. Assume roughly half strength across layers until tested. Design sustained loads to a creep limit, not to yield |
| **SLA / MJF** | Trapped resin or powder, brittle clips, warped flats | Drain or powder exits. Walls ≥ 1 mm. No standard SLA resin in snap-fits or flexures |
| **CNC milling** | Sharp inner corners, deep narrow pockets, too many setups | Corner radius larger than the cutter's. Pocket depth ≤ 4× cutter diameter. Count the setups |
| **Sheet metal** | Cracks at bends, holes that stretch | Inside radius ≥ thickness. Hole edge ≥ 2.5× thickness + radius from the bend. Check the flat pattern |
| **Injection moulding** | Sink, warp, parts stuck in the mould | Uniform walls. Draft 1–2°, more on texture. Ribs 40–60 % of wall thickness |
| **PCB assembly** | Rotated parts, parts out of stock, boards that cannot be panelled | Load the fab's rules into DRC. Check pin 1 and rotation in the placement preview. Fiducials, edge clearance, stock and a second source |

Check the part **in the orientation in which it will be made**. A bracket can pass in one orientation and be unmakeable in another, so orientation belongs in the source of truth.

## Layer 3: Hardware linting

A linter reads the exported files and exits 1 on any P0. It should run in seconds, so the agent can run it after every edit.

```python
"""lint_hardware.py: every rule returns (id, severity, ok, evidence)."""
import json, sys

def screw_engagement(s):
    """A screw must bite deep enough and must not bottom out."""
    for j in s["joints"]:
        depth = j["screw_mm"] - j["clamped_mm"] - j.get("washer_mm", 0)
        ok = j["min_engage_mm"] <= depth <= j["hole_mm"] - 0.5
        yield f"FAST-{j['id']}", "P0", ok, f"{depth:.1f} mm in a {j['hole_mm']} mm hole, needs {j['min_engage_mm']}"

def wire_ampacity(s):
    """The fuse protects the wire, so it must blow before the wire overheats."""
    for w in s["wires"]:
        ok = w["load_a"] < w["fuse_a"] <= w["rated_a"]
        yield f"ELEC-{w['id']}", "P0", ok, f"load {w['load_a']} A, fuse {w['fuse_a']} A, wire {w['rated_a']} A"

def bom_parity(s):
    """Every part in the CAD is bought or made, in the right quantity."""
    for n in sorted(s["cad_qty"].keys() | s["bom_qty"].keys()):
        cad, bom = s["cad_qty"].get(n, 0), s["bom_qty"].get(n, 0)
        yield f"BOM-{n}", "P1", bom >= cad > 0, f"CAD {cad}, BOM {bom}"

RULES = [screw_engagement, wire_ampacity, bom_parity]

if __name__ == "__main__":
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    failed = [c for rule in RULES for c in rule(spec) if not c[2]]
    for cid, severity, _, evidence in failed:
        print(f"{severity} {cid}: {evidence}")
    sys.exit(any(severity == "P0" for _, severity, _, _ in failed))
```

Rules that pay for themselves on almost any product:

- **Fasteners:** thread engagement, bottoming, head and washer clearance, a straight corridor for the driver.
- **Electrical:** wire gauge against fuse, connector pitch and rating, polarity, strain relief at both ends, a mount for every board.
- **Mains:** creepage and clearance, touch access with a test finger, protective earth on exposed metal. For 230 V, reinforced creepage is often around 5 mm, but take the value from the standard that covers your product.
- **Parity:** CAD, BOM, wiring table, firmware pins and manual all agree.
- **Freshness:** exports are newer than their sources. Old evidence counts as no evidence.

**Test the linter too.** Break the input on purpose and require each rule to fail. A gate that cannot fail proves nothing. A missing file, a skipped test and a crashed script must also count as failures.

## Layer 4: Physics and motion

Write the limit down before you run the analysis. Do a hand calculation first; if the simulation differs by more than about 2×, one of them is wrong.

| Gate | Check | Common mistake |
|---|---|---|
| Structure | Stress, stiffness, first resonance, creep | Isotropic material data for a printed part |
| Thermal | Steady state at the hottest ambient, *and* the heater or driver stuck on | Only checking normal operation. The cut-off must work when the firmware has crashed |
| Tolerance | Worst case for safety and fit, RSS for the rest | Checking nominal dimensions only |
| Motion | Clashes over the whole travel, end stops, homing | Checking one nice pose. Include the extremes and the homing positions |
| Cables | Bend radius, length and twist over the whole travel | Leaving cables out of the clash check and forgetting that you did |

Add a **control case** that must fail, such as a pose driven 3 mm into a wall. If it passes, the check is blind.

## Layer 5: Build sequence

A clash check looks at the finished product. It cannot see that a gear went in through a wall, or that a bracket now covers the screw that holds the motor.

So take the product apart in software. In reverse build order, sweep each part out along its real path and test it against everything still installed. A path that is clear going out is clear going in. One sweep takes well under a second on simple parts (about 0.3 s in the self-test).

```python
from mechkit import check_build_sequence

steps = [
    {"part_label": "Housing", "insertion_vector": (0, 0, 80), "parts": [(housing, (.7, .7, .7))]},
    {"part_label": "Gear",    "insertion_vector": (0, 0, 60), "parts": [(gear, (.8, .6, .2))]},
    {"part_label": "Belt",    "insertion_vector": (0, 0, 60), "parts": [(belt, (.1, .1, .1))], "path_check": False},
]
result = check_build_sequence(steps)     # each step: clear | trapped | interferes | skipped | error
```

- Sweep the **tool** as well: model the hex key or screwdriver as a part.
- Belts and cables bend. Mark them as skipped, and never report skipped as passed.
- Generate the manual and the assembly film from the same list, so the instructions match what was proved.

## Layer 6: Independent audit

The author reviews a design with the same assumptions that produced it. So do the author's rules.

> **Lesson.** One design had zero P0s across 584 lint checks. Fresh auditors still found four. In one case the linter had compared the CAD with the CAD's own wrong idea of a purchased part.

Run audits in waves. Each auditor starts with a clean context and gets the files, not the author's reasoning. Split them by the way things fail:

| Auditor | Tries to prove that |
|---|---|
| Mechanical and DFM | A part breaks, creeps, wobbles or cannot be made |
| Fasteners and tool access | A screw bottoms out, a tool does not fit, an item is not on the BOM |
| Electrical and safety | Someone can touch live metal, or a single fault starts a fire |
| Firmware and kinematics | The machine drives into itself, or fails unsafe on reset |

Rules for a wave:

1. Every finding needs evidence: file and line, a measurement or a source. Label it *rerun*, *independently calculated* or *only read*.
2. The author may reject a finding, with evidence. Only **valid** findings count.
3. Each valid finding gets a fix **and** a lint rule that would have caught it.
4. Fixes create new defects, so the next wave uses new auditors.
5. Release needs **0 valid P0/P1 from a fresh wave**, not from the wave that found the problems.

## Layer 7: Visual review

Some errors are obvious in a picture and invisible in numbers: a mirrored part, a logo upside down, a cable through a wall, a button nobody can reach.

Give a vision model the rendered evidence and specific questions:

- **Stills:** six orthographic views, an exploded view, sections through every joint and connector.
- **Schematics and layout:** rendered pages, plus the placement preview from the PCB assembler.
- **Motion:** the full travel and the assembly film, as video or as a contact sheet.

Ask "Which screw heads cannot be reached in this view?", not "Does this look good?". A visual finding is a lead: confirm it with a measurement, then add a rule. A visual pass never overrides a failed gate. Re-render after every change, because an old film is wrong documentation.

---

## Where the rules came from

Four real defects from the first design. Each one passed the checks that existed at the time.

| What we found | Why the checks missed it | What it became |
|---|---|---|
| **Trapped gear.** A 37-tooth gear and its shaft sat correctly inside a one-piece gearbox body, with no way in. The design had passed 584 lint checks, DFM and the clash test | All of them looked at parts *in place*. An auditor's path search found it | The sweep in Layer 5 |
| **A nut that is structural.** One belt tensioner has a creep factor of **1.51** with its shaft nut tight and **0.77** with it loose (limit 1.38). The tight shaft braces the part | The CAD is identical in both cases | Analyse the assembly fault as a load case, and make "tighten fully" a checked manual step |
| **A clamp that split its own layers.** Tightening the screws pulled a printed bearing clamp apart across its layers: factor **0.73** against a limit of 3. Redrawn as a solid, separately printed V-block cap: **3.74** | Nobody had calculated the tightening load | Layer direction and tightening loads in Layers 2 and 4 |
| **Two electrical traps.** A wiring picture showed the controller's 24 V input reversed, while the text was right. And a thermal cut-off rated for 250 V AC had no rating for breaking 9 A of DC, where an arc does not put itself out | Lint read the tables, not the picture. "250 V" looked like plenty | Pictures are checked against the source. The disc now switches only 0.1 A and drops out a 40 A relay. The second design uses a cut-off rated for 5 A DC |

The factors are calculated with assumed material strengths, not measured on parts.

---

## Release

Release when all of this is true:

- Every gate exits 0 on the current files.
- A fresh audit wave reports 0 valid P0/P1.
- Every `measure-before-print` tag is closed, or listed as a **hold point**: a physical check that blocks the next step. Example: "No battery connected until polarity is measured at the connector."
- The report states what was not checked.

Software cannot close the last gap. Shared inputs share errors, so one wrong datasheet value passes every gate at once. Build one unit, measure it, and put the results back into Layer 0 before you build the other nine.
