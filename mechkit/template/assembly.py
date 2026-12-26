"""Starter project: a base, a lid and two screws. mechkit reads groups() and MATES through mechkit.toml."""

from pathlib import Path

import cadquery as cq

from mechkit import load_contract

dim = load_contract(Path(__file__).resolve().parent).value
BASE, LID, CAVITY, HOLE = dim("params.base_mm"), dim("params.lid_mm"), dim("params.cavity_mm"), dim("params.hole_depth_mm")
SCREW_L, HEAD_D = dim("screw_m3x10.length_mm"), dim("screw_m3x10.head_d_mm")
SPOTS = [(-25, 0), (25, 0)]


def base():
    body = cq.Workplane("XY").box(60, 40, BASE, centered=(True, True, False))
    body = body.cut(cq.Workplane("XY", origin=(0, 0, BASE - CAVITY)).rect(38, 34).extrude(CAVITY))
    return body.cut(cq.Workplane("XY", origin=(0, 0, BASE - HOLE)).pushPoints(SPOTS).circle(1.5).extrude(HOLE))


def lid(z):
    return cq.Workplane("XY", origin=(0, 0, z)).rect(60, 40).pushPoints(SPOTS).circle(1.7).extrude(LID)


def screw(x, y):
    top = BASE + LID
    return cq.Workplane("XY", origin=(x, y, top - SCREW_L)).circle(1.5).extrude(SCREW_L).union(cq.Workplane("XY", origin=(x, y, top)).circle(HEAD_D / 2).extrude(3))


def groups(lid_drop_mm=0.0):
    """Nested subassemblies of (name, shape, rgb, metadata). Arguments are the poses of [clashes]."""
    printed = {"source": "MAKE", "process": "FDM", "material": "PETG"}
    return {
        "01_Box": [("base", base(), (0.72, 0.75, 0.79), {**printed, "bom": "BASE"}),
                   ("lid", lid(BASE - lid_drop_mm), (0.12, 0.62, 0.56), {**printed, "bom": "LID"})],
        "02_Fasteners": [(f"screw_{i}", screw(x, y), (0.78, 0.80, 0.84), {"source": "BUY", "bom": "SCR-M3X10"}) for i, (x, y) in enumerate(SPOTS, 1)],
    }


MATES = [{"type": "coincident", "parts": ["base", "lid"]}]
