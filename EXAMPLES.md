# Three worked blueprints

The same loop on three products. These are plans, not finished designs. Numbers marked † are typical values to confirm against the datasheet or the real part; in a project they start as `measure-before-print`.

- [A. Wireless gaming mouse](#a-wireless-gaming-mouse)
- [B. 6-DOF desktop robot arm](#b-6-dof-desktop-robot-arm)
- [C. Custom wireless keyboard](#c-custom-wireless-keyboard)

---

## A. Wireless gaming mouse

**Brief:** G502-class shape and feature set, 10 units, printed shell, PCBs assembled in China.

**Intake decisions**

| Question | Decision | Why |
|---|---|---|
| Shell process | MJF PA12; SLA only for looks-like models | The main buttons are flexures, and standard SLA resin is brittle |
| Radio | Pre-certified 2.4 GHz module | At 10 units, a custom antenna is risk without benefit |
| Battery | Protected 1S LiPo with a keyed connector | Safest option that fits. Buy the pack, never build it |
| Quantity | 12 board sets for 10 units | One to destroy in testing, one spare |

**Gates that matter most**

| Layer | Check | Limit |
|---|---|---|
| 0 | Shell, PCB outline and switch positions come from one `params.py` | The PCB outline is exported from CAD, not redrawn |
| 2 | Shell walls, powder exits, flat base after cooling | ≥ 1.2 mm walls; skates sit within 0.2 mm of one plane |
| 3 | USB-C CC1 and CC2 each have their own 5.1 kΩ pull-down | P0: otherwise C-to-C cables will not charge it |
| 3 | Antenna keep-out: no copper, battery, screw or metallic paint | P0: module datasheet |
| 3 | Charge current against cell rating; battery polarity | ≤ 0.5C unless the cell allows more; P0 |
| 4 | Sensor height above the desk, worst-case stack of base + skates + PCB + lens | 2.4 ± 0.2 mm† |
| 4 | Click feel: switch force plus the force to bend the button | See below |
| 5 | Lens, sensor board, battery, wheel, side-button board, top shell | Every step clear. No screws hidden under glued parts, except under the skates, by choice |

**The calculation to do first.** A main button is a cantilever: `F = 3·E·I·δ / L³`. Take PA12 (E ≈ 1.8 GPa†), 20 mm wide, 40 mm free length, 0.5 mm travel at the tip:

| Thickness | Added force at the finger |
|---:|---:|
| 1.5 mm | 0.24 N (24 gf) |
| 2.0 mm | 0.56 N (57 gf) |

A typical switch needs about 0.6 N†. At 2.0 mm the shell nearly doubles the click force. That is why "make the walls thicker" is a design change, not a safe default.

**Hold points:** measure battery polarity before the first connection. Build one unit and test tracking, click force and radio range with a hand on the mouse. Then print the other nine shells.

---

## B. 6-DOF desktop robot arm

**Brief:** 600 mm reach, 1 kg payload, machined and printed parts, BLDC motors with cycloidal gearboxes, 24 V bus.

**Intake decisions**

| Question | Decision | Why |
|---|---|---|
| Mains | Bought, certified, enclosed 24 V supply | Keeps mains out of the design |
| Process split | CNC for bearing seats and links; FDM for covers and jigs | Printed bearing seats creep, and the arm loses accuracy |
| Power loss | Spring-applied brakes on J2 and J3 | Those joints fall when power goes |
| People nearby | Speed and torque limits, wired E-stop, risk assessment | An arm this size can injure a hand or an eye |

**Gates that matter most**

| Layer | Check | Limit |
|---|---|---|
| 0 | Link lengths, gear ratios, joint limits and masses | CAD, URDF and firmware agree exactly |
| 3 | E-stop removes motor power in hardware, not through firmware; brakes engage when power is lost | P0 |
| 3 | Fuse, wire and connector on every motor branch | Fuse rating ≤ wire rating |
| 4 | Backlash at the tool: 1 arcmin at J1 moves the tip 0.17 mm at full reach | Add up all six joints |
| 4 | Self-collision over a sampled joint space, including limits and homing | 0 clashes; one control pose must fail |
| 4 | Cable twist and bend through every joint over its full range | Moving cable ≥ 10× diameter† |
| 5 | Cycloidal discs onto the eccentric, output pins through the discs, preload nut last | Every step clear, hex key included |
| 5 | Cable **with its connector** through each hollow shaft | The connector is usually bigger than the bore |

**The calculations to do first**

*Shoulder torque.* Payload 1 kg at 0.6 m, arm 4 kg with its centre of mass at 0.28 m:

```
static  = 9.81 × (1 × 0.6 + 4 × 0.28) = 16.9 N·m
peak    ≈ 2 × static                   = 34 N·m        (allowance for acceleration)
motor   = 34 / (30:1 × 0.8 efficiency) = 1.4 N·m peak
```

*Regeneration.* Lowering that arm by its full reach releases up to about 17 J. A 2 mF bus capacitor can absorb only `½·C·(30² − 24²)` = 0.32 J before it passes 30 V. So the bus needs a brake resistor, or a fast stop can destroy the drivers. This never shows up in CAD, which is why it is on the electrical auditor's list.

**Hold points:** test one joint on the bench, at stall and hot, before machining the other five. First motion happens at 10 % torque, bolted down, E-stop in hand.

---

## C. Custom wireless keyboard

**Brief:** 75 % layout with 84 keys, CNC aluminium case, gasket mount, hot-swap PCB, Bluetooth, small batch.

**Intake decisions**

| Question | Decision | Why |
|---|---|---|
| Antenna | Plastic window in the case, designed in from day one | A closed aluminium case blocks the radio |
| Mount | Plate and PCB float on foam gaskets, no rigid contact | One touching screw spoils the feel |
| Finish | Anodised; threads and ground points masked | Anodising changes fits and insulates |
| Battery | Protected 1S LiPo in its own walled pocket | No screw tip or sharp edge can reach it |

**Gates that matter most**

| Layer | Check | Limit |
|---|---|---|
| 0 | One layout file generates plate cut-outs, PCB footprints, keycaps and firmware matrix | 19.05 mm pitch; 84 keys in all four |
| 2 | Inner corner radius, pocket depth against cutter, number of setups | Radius > cutter radius, depth ≤ 4× diameter, 2 setups per half |
| 2 | Switch cut-out in the plate, *after* finishing | 14.0 mm, +0.05 / −0† |
| 3 | One diode per key, all the same way round; matrix pins match the firmware | P0 |
| 3 | LED current budget in firmware | 84 RGB LEDs at 60 mA† would be 5 A. Cap it to what USB and the battery can supply |
| 3 | ESD protection at USB; case bonded to ground at a masked point | P1 |
| 4 | Gasket compression over the tolerance stack | 20–40 %† everywhere |
| 4 | Lowest point of the moving plate against case and battery, at full typing force | ≥ 0.5 mm left |
| 5 | PCB with USB-C into the case | Usually not a straight drop: see below |

**The stack to do first.** An MX-style switch puts the top of the PCB 5.0 mm below the top of the plate†. With a 1.5 mm plate, that leaves a 3.5 mm gap for foam and stabilisers. The hot-swap sockets then hang below the PCB, so they set the case depth, not the PCB.

**The trap to sweep.** The USB-C shell reaches into the case wall, so the board cannot drop straight in. It has to go down first and then slide back, or the case needs an open slot. Model the two-leg path with `via`:

```python
{"part_label": "PCB and plate", "parts": [(pcb, GREEN), (plate, SILVER)],
 "via": [(0, -6, 0)],                    # on the way out: slide 6 mm clear of the port ...
 "insertion_vector": (0, -6, 60)}        # ... then lift
```

**Hold points:** laser-cut one plate and test the switch fit before milling. Check radio range with the case closed and hands on the keys. Then order the finish for the whole batch.

---

## What stays the same

| | Mouse | Arm | Keyboard |
|---|---|---|---|
| Error that costs the most | Shell too stiff to click | Bus overvoltage, falling arm | Radio blocked by the case |
| Layer that catches it | 4, physics | 1 and 4 | 1, intake |
| Part to build first | One complete unit | One joint | One plate and a closed-case radio test |

The product changes the rules in each layer. It does not change the layers.
