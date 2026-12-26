"""Geared actuator: NEMA 17 motor, 15T pinion, 37T wheel, output shaft in two 608 bearings, printed housing and cover.

mechkit reads groups(), place() and MATES through mechkit.toml. Run this file to export the parts that get printed:

    python assembly.py

Every dimension comes from mechkit.toml [params] (what we decide) or specs.json (what we buy).
Axes: Z = output shaft, Z 0 = mounting face of the motor, output axis at X 0, motor axis at X -26.
"""

from __future__ import annotations

import math
from pathlib import Path

import cadquery as cq

from mechkit import load_contract

HERE = Path(__file__).resolve().parent
dim = load_contract(HERE).value

M, T_WHEEL, T_PINION = dim("params.gear_module"), dim("params.wheel_teeth"), dim("params.pinion_teeth")
AXIS_X = -M * (T_WHEEL + T_PINION) / 2                              # motor axis, from the output axis
FLOOR, PLATE = dim("params.floor_mm"), dim("params.cover_plate_mm")
LEDGE, SEAT_D = dim("params.bearing_ledge_mm"), dim("params.bearing_seat_d_mm")
RIM = LEDGE + dim("params.seat_to_rim_mm")                           # top of the housing
OD, BORE, WIDTH = dim("bearing_608.od_mm"), dim("bearing_608.bore_mm"), dim("bearing_608.width_mm")
SHAFT_D, SHOULDER, HUB = dim("params.shaft_d_mm"), dim("params.shoulder_mm"), dim("params.hub_mm")
SCREW_D, SCREW_L = dim("screw_m3x8.thread_d_mm"), dim("screw_m3x8.length_mm")
HEAD_D, HEAD_H = dim("screw_m3x8.head_d_mm"), dim("screw_m3x8.head_h_mm")
CLAMP = dim("params.motor_clamp_mm")

INNER, WALL = (-53.0, 22.0, -22.0, 22.0), 3.0                       # cavity x0, x1, y0, y1
WHEEL_Z = LEDGE + WIDTH + SHOULDER                                  # the wheel sits on the shoulder of the shaft
CEILING = RIM + dim("params.cover_pocket_mm")                       # the upper bearing is pushed against this face
PITCH = dim("motor.bolt_pitch_mm") / 2
MOTOR_SCREWS = [(AXIS_X + sx * PITCH, sy * PITCH) for sx in (-1, 1) for sy in (-1, 1)]
COVER_SCREWS = [(x, y) for x in (INNER[0] + 3, INNER[1] - 3) for y in (INNER[2] + 3, INNER[3] - 3)]

GREY, TEAL, DARK, STEEL, BRASS = (0.72, 0.75, 0.79), (0.12, 0.62, 0.56), (0.16, 0.18, 0.21), (0.78, 0.80, 0.84), (0.82, 0.66, 0.25)


def cyl(x: float, y: float, d: float, z0: float, z1: float) -> cq.Workplane:
    return cq.Workplane("XY", origin=(x, y, z0)).circle(d / 2).extrude(z1 - z0)


def box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> cq.Workplane:
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))


def spur_gear(teeth: int, width: float, turn_deg: float = 0.0) -> cq.Workplane:
    """Trapezoid teeth with backlash, axis along Z, one tooth pointing to +X. Good for fit and clash checks, not for tooth stress."""
    pitch, pts = M * teeth / 2, []
    for i in range(teeth):
        a = 2 * math.pi * i / teeth + math.radians(turn_deg)
        flank = ((pitch - 1.25 * M, 0.95), (pitch, 0.70), (pitch + M, 0.33))
        pts += [(r, a - half * M / r) for r, half in flank] + [(r, a + half * M / r) for r, half in reversed(flank)]
    return cq.Workplane("XY").polyline([(r * math.cos(a), r * math.sin(a)) for r, a in pts]).close().extrude(width)


# =============================================================================
# Parts, in their installed position
# =============================================================================
def housing() -> cq.Workplane:
    x0, x1, y0, y1 = INNER
    body = box(x0 - WALL, x1 + WALL, y0 - WALL, y1 + WALL, 0, RIM).edges("|Z").fillet(4).cut(box(x0, x1, y0, y1, FLOOR, RIM))
    for x, y in COVER_SCREWS:
        body = body.union(box(x - 4, x + 4, y - 4, y + 4, FLOOR, RIM).intersect(box(x0 - 1, x1 + 1, y0 - 1, y1 + 1, 0, RIM)))
        body = body.cut(cyl(x, y, dim("insert_m3.hole_d_mm"), RIM - dim("params.insert_hole_depth_mm"), RIM))
    lip = dim("params.dust_lip_mm")
    if lip:
        body = body.union(box(x0, x1, y0, y1, RIM - 3, RIM).cut(box(x0 + lip, x1 - lip, y0 + lip, y1 - lip, RIM - 3, RIM)).cut(
            cq.Workplane("XY", origin=(0, 0, RIM - 3)).pushPoints(COVER_SCREWS).circle(4).extrude(3)))
    body = body.cut(cyl(0, 0, SEAT_D, LEDGE, FLOOR)).cut(cyl(0, 0, 16, 0, LEDGE))
    recess, neck = dim("motor.boss_d_mm") + 0.4, M * (T_PINION + 2) + 1.0
    deep = dim("motor.boss_height_mm") + 0.3
    cone = (recess - neck) / 2                                      # 45 degrees, so the floor prints without support
    body = body.cut(cyl(AXIS_X, 0, neck, 0, FLOOR)).cut(cyl(AXIS_X, 0, recess, 0, deep))
    body = body.cut(cq.Workplane("XY", origin=(AXIS_X, 0, deep)).circle(recess / 2).workplane(offset=cone).circle(neck / 2).loft())
    for x, y in MOTOR_SCREWS:
        body = body.cut(cyl(x, y, 3.4, 0, CLAMP)).cut(cyl(x, y, dim("params.counterbore_d_mm"), CLAMP, FLOOR))
    return body


def cover() -> cq.Workplane:
    x0, x1, y0, y1 = INNER
    body = box(x0 - WALL, x1 + WALL, y0 - WALL, y1 + WALL, RIM, RIM + PLATE).edges("|Z").fillet(4)
    body = body.union(cyl(0, 0, 28, CEILING - WIDTH - 0.1, RIM)).cut(cyl(0, 0, SEAT_D, 0, CEILING)).cut(cyl(0, 0, 16, 0, RIM + PLATE))
    for x, y in COVER_SCREWS:
        body = body.cut(cyl(x, y, 3.4, RIM, RIM + PLATE))
    return body


def bearing(z: float) -> cq.Workplane:
    ring = cyl(0, 0, OD, z, z + WIDTH).cut(cyl(0, 0, BORE, z, z + WIDTH))
    groove = cyl(0, 0, 18, 0, 0.6).cut(cyl(0, 0, 12, 0, 0.6))
    return ring.cut(groove.translate((0, 0, z))).cut(groove.translate((0, 0, z + WIDTH - 0.6)))


def shaft() -> cq.Workplane:
    round_ = cyl(0, 0, SHAFT_D, 2.0, 50.0)
    flat = box(SHAFT_D / 2 - 1.0, 10, -10, 10, WHEEL_Z, 50.0)       # through to the end, so the wheel can pass
    return round_.cut(flat).union(cyl(0, 0, 11, WHEEL_Z - SHOULDER, WHEEL_Z))


def wheel() -> cq.Workplane:
    """Axis along Z, underside at Z 0."""
    bore = cyl(0, 0, SHAFT_D + 0.2, 0, HUB).cut(box(SHAFT_D / 2 - 0.9, 10, -10, 10, 0, HUB))
    return spur_gear(T_WHEEL, 10.0).union(cyl(0, 0, 12, 0, HUB)).cut(bore)


def motor() -> cq.Workplane:
    half, length = dim("motor.frame_mm") / 2, dim("motor.body_length_mm")
    body = box(AXIS_X - half, AXIS_X + half, -half, half, -length, 0).edges("|Z").chamfer(3)
    body = body.union(cyl(AXIS_X, 0, dim("motor.boss_d_mm"), 0, dim("motor.boss_height_mm"))).union(cyl(AXIS_X, 0, dim("motor.shaft_d_mm"), 0, dim("motor.shaft_length_mm")))
    for x, y in MOTOR_SCREWS:
        body = body.cut(cyl(x, y, SCREW_D, -dim("motor.screw_hole_depth_mm"), 0))
    return body


def screw(x: float, y: float, seat_z: float) -> cq.Workplane:
    """Head on seat_z, thread pointing down."""
    return cyl(x, y, SCREW_D, seat_z - SCREW_L, seat_z).union(cyl(x, y, HEAD_D, seat_z, seat_z + HEAD_H))


def insert(x: float, y: float) -> cq.Workplane:
    z = RIM - dim("insert_m3.length_mm")
    return cyl(x, y, dim("insert_m3.hole_d_mm"), z, RIM).cut(cyl(x, y, SCREW_D, z, RIM))


# =============================================================================
# What mechkit reads
# =============================================================================
def groups() -> dict:
    """Nested subassemblies. metadata "bom" names the BOM item, "stl" the export of a printed part."""
    def make(process, material, item, **more):
        return {"source": "MAKE", "process": process, "material": material, "bom": item, **more}

    def buy(item):
        return {"source": "BUY", "bom": item}

    pinion = spur_gear(T_PINION, 12.0).cut(cyl(0, 0, dim("motor.shaft_d_mm"), 0, 12)).translate((AXIS_X, 0, WHEEL_Z - 1))
    half = dim("motor.frame_mm") / 2
    cable = cq.Workplane("YZ", origin=(AXIS_X - half - 30, 0, -40)).circle(2.5).extrude(30)
    return {
        "01_Housing": {
            "01a_Printed": [("housing", housing(), GREY, make("FDM", "PETG", "HOUSING", stl="housing")),
                            ("cover", cover(), TEAL, make("FDM", "PETG", "COVER", stl="cover"))],
            "01b_Fasteners": [*((f"insert_{i}", insert(x, y), BRASS, buy("INSERT-M3")) for i, (x, y) in enumerate(COVER_SCREWS, 1)),
                              *((f"cover_screw_{i}", screw(x, y, RIM + PLATE), STEEL, buy("SCR-M3X8")) for i, (x, y) in enumerate(COVER_SCREWS, 1))]},
        "02_Motor": [("motor", motor(), DARK, buy("MOTOR")),
                     ("pinion_15t", pinion, BRASS, buy("PINION-15T")),
                     *((f"motor_screw_{i}", screw(x, y, CLAMP), STEEL, buy("SCR-M3X8")) for i, (x, y) in enumerate(MOTOR_SCREWS, 1)),
                     ("motor_cable", cable, DARK, buy("CABLE-MOTOR"))],
        "03_Output": [("bearing_lower", bearing(LEDGE), STEEL, buy("BRG-608")),
                      ("bearing_upper", bearing(CEILING - WIDTH), STEEL, buy("BRG-608")),
                      ("output_shaft", shaft(), STEEL, make("CNC", "C45", "OUTPUT-SHAFT")),
                      ("wheel_37t", wheel().translate((0, 0, WHEEL_Z)), TEAL, make("FDM", "PA-CF", "WHEEL-37T", stl="wheel_37t"))],
    }


def place(crank_deg: float = 0.0, cover_drop_mm: float = 0.0) -> dict:
    """{part: how it moves} for one pose. The shaft turns by crank_deg, the pinion the other way through the ratio."""
    def turn(x, a):
        c = cq.Vector(x, 0, 0)
        return cq.Location(c) * cq.Location(cq.Vector(), cq.Vector(0, 0, 1), a) * cq.Location(-c)

    down = cq.Location(cq.Vector(0, 0, -cover_drop_mm))
    out = turn(0, crank_deg)
    return {"output_shaft": out, "wheel_37t": out, "pinion_15t": turn(AXIS_X, -crank_deg * T_WHEEL / T_PINION),
            "cover": down, "bearing_upper": down, **{f"cover_screw_{i}": down for i in (1, 2, 3, 4)}}


MATES = [
    {"type": "coincident", "parts": ["housing", "motor"], "note": "motor face on the underside of the floor"},
    {"type": "coincident", "parts": ["housing", "cover"], "note": "cover on the rim"},
    {"type": "coincident", "parts": ["output_shaft", "wheel_37t"], "note": "wheel on the shoulder"},
    {"type": "concentric", "parts": ["bearing_lower", "housing"]},
    {"type": "concentric", "parts": ["bearing_upper", "cover"]},
    {"type": "revolute", "parts": ["output_shaft", "bearing_lower"], "axis": [0, 0, 1]},
    {"type": "distance", "parts": ["housing", "bearing_lower"], "value_mm": LEDGE, "note": "ledge under the bearing"},
    {"type": "gear_ratio", "parts": ["pinion_15t", "wheel_37t"], "ratio": f"{T_WHEEL}:{T_PINION}"},
]


def printed_parts() -> dict[str, cq.Workplane]:
    """Each printed part as it lies on the plate. The cover is turned over: outside face down, bearing pocket up."""
    return {"housing": housing(), "cover": cover().rotate((0, 0, 0), (1, 0, 0), 180), "wheel_37t": wheel()}


if __name__ == "__main__":
    folder = HERE / "exports" / "stl"
    folder.mkdir(parents=True, exist_ok=True)
    for name, part in printed_parts().items():
        cq.exporters.export(part, str(folder / f"{name}.stl"), tolerance=0.02, angularTolerance=0.1)
        print(f"wrote exports/stl/{name}.stl")
