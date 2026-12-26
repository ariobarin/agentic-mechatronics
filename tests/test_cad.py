"""Geometry against shapes with known answers, then the whole tool on examples/geared_actuator. Needs mechkit[cad]."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

cq = pytest.importorskip("cadquery")
trimesh = pytest.importorskip("trimesh")
np = pytest.importorskip("numpy")

from conftest import EXAMPLE  # noqa: E402

from mechkit import (FdmProfile, check_build_sequence, check_insertion_path, common_volume, export_hierarchical_step, parallel_dfm_check,  # noqa: E402
                     parallel_pose_clash_check, read_step_tree, verify_step_tree)
from mechkit.cli import main  # noqa: E402
from mechkit.gates import GATES, run_gates  # noqa: E402

pytestmark = [pytest.mark.cad, pytest.mark.slow]


def disc(r, z0, z1, x=0.0, y=0.0):
    return cq.Workplane("XY", origin=(x, y, z0)).circle(r).extrude(z1 - z0)


def block(w, d, z0, z1):
    return cq.Workplane("XY", origin=(0, 0, z0)).rect(w, d).extrude(z1 - z0)


def failed(report: dict) -> dict[str, dict]:
    return {f["id"]: f for g in report["gates"] for f in g["findings"] if not f["ok"]}


# =============================================================================
# FDM measurements
# =============================================================================
def _box(x0, x1, y0, y1, z0, z1):
    return trimesh.creation.box((x1 - x0, y1 - y0, z1 - z0)).apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))


def _slices(*boxes):
    from mechkit.dfm_fdm import slice_metrics
    return slice_metrics(trimesh.util.concatenate(boxes), FdmProfile())[0]


def test_dfm_known_answers():
    bridge = _slices(_box(0, 5, 0, 10, 0, 10), _box(25, 30, 0, 10, 0, 10), _box(0, 30, 0, 10, 10, 13))
    assert bridge["bridges"]["max_span_mm"] == pytest.approx(20, abs=0.8)
    shelf = _slices(_box(0, 10, 0, 10, 0, 10), _box(0, 18, 0, 10, 10, 13))
    assert shelf["cantilevers"]["worst"][0]["reach_mm"] == pytest.approx(8, abs=0.4)
    floating = _slices(_box(0, 10, 0, 10, 0, 10), _box(20, 24, 0, 5, 4, 10))
    assert floating["islands"]["worst"][0]["area_mm2"] == pytest.approx(20, abs=1)
    wall = _slices(_box(0, 20, 0, 1.0, 0, 6), _box(0, 20, 1.0, 1.001, 0, 0.01))
    assert wall["thin_walls"]["min_persistent_mm"] == pytest.approx(1.0, abs=0.15)


def test_interlayer_bending_stress():
    """10 N at 50 mm on a 10 x 10 mm post: M / W = 500 / 166.7 = 3.0 MPa."""
    from mechkit.dfm_fdm import interlayer, slice_metrics
    s = slice_metrics(_box(-5, 5, -5, 5, 0, 60), FdmProfile())[1]
    r = interlayer(s, {"name": "t", "F": [10, 0, 0], "P": [0, 0, 55], "z": [5, 50], "free": "above", "sustained": True}, FdmProfile())
    assert r["sigma_z_nominal_mpa"] == pytest.approx(3.0, abs=0.1)


def test_dfm_verdicts_and_parallel_equals_serial(tmp_path):
    shapes = {"cone_post": cq.Workplane("XY").circle(45).workplane(offset=80).circle(14).loft(),
              "enclosure": block(60, 50, 0, 40).edges("|Z").fillet(8).faces(">Z").shell(-3),
              "bad_mushroom": disc(15, 0, 40).union(disc(45, 40, 48)),
              "bad_rail": cq.Workplane("XY").box(420, 30, 20)}
    for n, w in shapes.items():
        cq.exporters.export(w, str(tmp_path / f"{n}.stl"), tolerance=0.02, angularTolerance=0.1)
    (tmp_path / "bad_not_a_mesh.stl").write_text("nothing here")
    one, two, auto = parallel_dfm_check(tmp_path, 1), parallel_dfm_check(tmp_path, 2), parallel_dfm_check(tmp_path)
    assert (one["workers"], two["workers"], auto["workers"]) == (1, 2, 1)               # a small batch stays in one process
    for r in one["parts"] + two["parts"]:
        r.pop("check_s")
    assert one["parts"] == two["parts"] and not one["ok"]
    got = {r["stl"][:-4]: r for r in one["parts"]}
    assert all((r["verdict"] == "FAIL") == n.startswith("bad_") for n, r in got.items()), {n: r["fail"] for n, r in got.items()}
    for name, word in (("bad_mushroom", "cantilever 29."), ("bad_rail", "does not fit"), ("bad_not_a_mesh", "check failed")):
        assert word in "; ".join(got[name]["fail"])
    small = parallel_dfm_check([tmp_path / "cone_post.stl"], profile=FdmProfile(build_volume=(80, 80, 100)))
    assert "80 x 80 x 100" in small["parts"][0]["fail"][0]


# =============================================================================
# Insertion paths and build order
# =============================================================================
@pytest.fixture(scope="module")
def bays(actuator):
    gear = actuator.spur_gear(37, 8).translate((0, 0, 10))
    open_bay = block(60, 60, 0, 40).cut(disc(22, 5, 45))
    return gear, open_bay, open_bay.union(block(60, 60, 36, 40).cut(disc(15, 36, 40)))


def test_trapped_gear(bays):
    gear, open_bay, closed = bays
    free, stuck = (check_insertion_path(gear, h, (0, 0, 1), 60) for h in (open_bay, closed))
    assert free["status"] == "clear" and free["max_overlap_mm3"] == 0
    assert stuck["status"] == "trapped" and stuck["installed_overlap_mm3"] == 0.0 and stuck["max_overlap_mm3"] > 100
    assert stuck["first_contact_mm"] == pytest.approx(18, abs=0.3)  # gear top at Z 18, mouth at Z 36
    assert check_insertion_path(gear, closed, (0, 0, 1), 15)["ok"]
    full = check_insertion_path(gear, closed, (0, 0, 1), 60, full_profile=True)
    assert (full["status"], full["first_contact_mm"]) == (stuck["status"], stuck["first_contact_mm"])
    assert all(p["overlap_mm3"] is not None for p in full["positions"])


def test_lip_thinner_than_a_step_is_found():
    """A 0.6 mm lip that none of the 13 evenly spaced positions touches."""
    lip = block(40, 40, 14.5, 15.1).cut(disc(9, 14.5, 15.1))
    r = check_insertion_path(disc(10, 0, 2), lip, (0, 0, 1), 120, full_profile=True)
    assert not any(p["overlap_mm3"] for p in r["positions"] if p["mm"] % 10 == 0)
    assert r["status"] == "trapped" and r["first_contact_mm"] == pytest.approx(12.5, abs=0.1)


def test_equal_pin_and_press_fit():
    pin = disc(4, 0, 20)
    hole = block(20, 20, 0, 20).cut(pin)
    assert check_insertion_path(pin, hole, (0, 0, 1), 40)["status"] == "clear"
    r = check_insertion_path(disc(4.1, 0, 20), hole, (0, 0, 1), 40)
    assert r["status"] == "interferes" and r["installed_overlap_mm3"] == pytest.approx(math.pi * (4.1 ** 2 - 16) * 20, abs=0.05)


def test_sequence_needs_no_colors_and_no_cameras():
    """Steps are pure engineering data. (shape, rgb) pairs from v0.1 give the same result."""
    base, pin = block(20, 20, 0, 20).cut(disc(4, 5, 20)), disc(4, 5, 25)
    plain = [{"part_label": "Base", "parts": [base], "insertion_vector": (0, 0, 40)}, {"part_label": "Pin", "parts": [pin], "insertion_vector": (0, 0, 40)}]
    colored = [{**s, "parts": [(p, (0.5, 0.5, 0.5)) for p in s["parts"]]} for s in plain]
    a, b = check_build_sequence(plain), check_build_sequence(colored)
    assert a["ok"] and [s["status"] for s in a["steps"]] == [s["status"] for s in b["steps"]] == ["clear", "clear"]
    wrong = check_build_sequence([plain[0], {**plain[1], "insertion_vector": (0, 0, -40)}])["steps"][1]
    assert wrong["status"] == "trapped"
    cable = check_build_sequence([*plain, {"part_label": "Cable", "parts": [pin], "insertion_vector": (0, 0, 9), "path_check": False, "skip_reason": "flexible"}])
    assert cable["steps"][2]["status"] == "skipped" and cable["steps"][2]["skip_reason"] == "flexible" and cable["summary"]["skipped"] == 1


def test_sequence_moves():
    """A plate and then its two screws, each along its own axis: one step with three moves."""
    plate = block(40, 40, 0, 5).cut(disc(2, 0, 5)).cut(cq.Workplane("YZ").center(12, 2.5).circle(1).extrude(30))
    base = block(40, 40, -20, 0).cut(disc(2, -20, 0))
    down = disc(2, -8, 5).union(disc(4, 5, 8))
    side = cq.Workplane("YZ", origin=(12, 0, 0)).center(12, 2.5).circle(1).extrude(8).union(cq.Workplane("YZ", origin=(20, 0, 0)).center(12, 2.5).circle(2).extrude(2))

    def step(side_vector):
        return check_build_sequence([{"part_label": "Base", "insertion_vector": (0, 0, 50), "parts": [base]}, {"part_label": "Plate", "moves": [
            {"insertion_vector": (0, 0, 50), "parts": [plate]}, {"insertion_vector": (0, 0, 30), "parts": [down]}, {"insertion_vector": side_vector, "parts": [side]}]}])["steps"][1]
    good, bad = step((30, 0, 0)), step((0, 0, 30))
    assert good["status"] == "clear" and [m["status"] for m in good["moves"]] == ["clear"] * 3
    assert bad["status"] == "trapped" and [m["status"] for m in bad["moves"]] == ["clear", "clear", "trapped"]


def test_sequence_via_waypoints():
    """A ring on a pin with a lip: blocked straight off, free once it is lifted to the pin axis, blocked if lifted too far."""
    pin = cq.Workplane("YZ").circle(5).extrude(20).union(cq.Workplane("YZ", origin=(20, 0, 0)).circle(8).extrude(2))
    ring = cq.Workplane("YZ", origin=(4, 0, -4.9)).circle(14).circle(10).extrude(8)

    def way(out, **via):
        return check_build_sequence([{"part_label": "Pin", "insertion_vector": (0, 0, 50), "parts": [pin]}, {"part_label": "Ring", "insertion_vector": out, "parts": [ring], **via}])["steps"][1]["status"]
    assert [way((40, 0, 0)), way((40, 0, 4.9), via=[(0, 0, 4.9)]), way((40, 0, 9), via=[(0, 0, 9)])] == ["trapped", "clear", "trapped"]


def test_common_volume_of_free_form_solids():
    ball = cq.Workplane("XY").sphere(5)
    assert common_volume(ball.val(), cq.Workplane("XY").box(20, 20, 20).val()) == pytest.approx(4 / 3 * math.pi * 125, rel=1e-6)


# =============================================================================
# Poses
# =============================================================================
MESH = [("pinion_15t", "wheel_37t", 0.5)]
strip = lambda r: {k: {x: y for x, y in v.items() if x != "build_s"} for k, v in r["poses"].items()}  # noqa: E731


def test_poses_controls_and_errors():
    def run(poses, **kw):
        return parallel_pose_clash_check(EXAMPLE / "assembly.py", poses, MESH, builder="groups", placer="place", **kw)
    turn = [(f"crank {a}", {"crank_deg": a}) for a in (0, 2.5)]
    low = ("cover low", {"cover_drop_mm": 2})
    good = run([*turn, low], expect_clash=["cover low"])
    assert good["ok"] and good["poses"]["cover low"]["control"] == "seen" and good["pairs_computed"] < good["pairs_checked"]
    assert ("cover", "housing") in {c[:2] for c in good["poses"]["cover low"]["clashes"]}
    assert not run([*turn, low])["ok"]                              # the same clash is a defect if nobody expects it
    blind = run([*turn, ("not a control", {"cover_drop_mm": 0})], expect_clash=["not a control"])
    assert not blind["ok"] and blind["poses"]["not a control"]["control"] == "BLIND"
    broken = run([("bad argument", {"nope": 1})], expect_clash=["bad argument"])        # an error is not a clash that was seen
    assert not broken["ok"] and broken["poses"]["bad argument"]["control"] == "error"
    with pytest.raises(ValueError, match="do not exist"):
        run(turn, expect_clash=["typo"])


def test_rebuilt_placed_and_pooled_poses_agree(tmp_path):
    (tmp_path / "two_blocks.py").write_text(
        "import cadquery as cq\n"
        "def build_pose(x=0.0):\n    b = cq.Workplane('XY').box(10, 10, 10)\n    return [('a', b), ('b', b.translate((12 + x, 0, 0)))]\n"
        "def place_pose(x=0.0):\n    return {'b': cq.Location(cq.Vector(x, 0, 0))}\n")
    poses = [("apart", {"x": 0}), ("3 mm in", {"x": -5}), ("touching", {"x": -2})]
    runs = [parallel_pose_clash_check(tmp_path / "two_blocks.py", poses, **kw) for kw in ({}, {"max_workers": 2}, {"placer": "place_pose"})]
    assert strip(runs[0]) == strip(runs[1]) == strip(runs[2]) and runs[1]["workers"] == 2
    assert [p["clashes"] for p in runs[0]["poses"].values()] == [[], [("a", "b", 300.0)], []]


# =============================================================================
# STEP and mates
# =============================================================================
def test_step_round_trip_and_mates(actuator, tmp_path):
    g = actuator.groups()
    f = tmp_path / "a.step"
    r = export_hierarchical_step("Geared_Actuator", g, f, mates=actuator.MATES)
    v = r["verification"]
    assert v["ok"] and (v["schema"], v["subassemblies"], v["parts"], v["solids"]) == ("AP214", 5, 21, 21)
    assert [c["name"] for c in read_step_tree(f)["children"]] == ["01_Housing", "02_Motor", "03_Output"]
    assert len(cq.importers.importStep(str(f)).solids().vals()) == 21
    assert [m["geometry"] for m in json.loads(Path(r["mates_json"]).read_text(encoding="utf-8"))["mates"]] == ["confirmed"] * 7 + ["not measurable"]
    assert "03_Output/  (4 parts)" in Path(r["tree_md"]).read_text(encoding="utf-8")

    def changed(edit):
        g2 = actuator.groups()
        edit(g2)
        return verify_step_tree(f, "Geared_Actuator", g2)["problems"]

    def move_and_paint(t):
        n, s, _, meta = t["03_Output"][2]
        t["03_Output"][2] = (n, s.translate((0, 0.5, 0)), (1, 0, 0), meta)
    problems = changed(move_and_paint)
    assert len(problems) == 2 and "center" in problems[0] and "color" in problems[1]
    assert changed(lambda t: t["02_Motor"].append(t["03_Output"].pop()))                # a part in the wrong subassembly


def test_step_refuses_wrong_input(actuator, tmp_path):
    g = {"X": actuator.groups()["03_Output"]}
    wrong = export_hierarchical_step("A", g, tmp_path / "a.step", mates=[
        {"type": "coincident", "parts": ["bearing_upper", "output_shaft"]}, {"type": "distance", "parts": ["bearing_lower", "bearing_upper"], "value_mm": 39}])
    assert wrong["mates_not_found_in_geometry"] == ["M001", "M002"]
    with pytest.raises(ValueError, match="no such part"):
        export_hierarchical_step("A", g, tmp_path / "a.step", mates=[{"type": "concentric", "parts": ["output_shaft", "nope"]}])
    with pytest.raises(ValueError, match="unique"):
        export_hierarchical_step("A", {**g, "Y": g["X"][:1]}, tmp_path / "a.step")


# =============================================================================
# The whole tool on the example
# =============================================================================
def test_example_gate_passes(capfd):
    assert main(["gate", str(EXAMPLE), "--json"]) == 0
    r = json.loads(capfd.readouterr().out)
    assert [(g["gate"], g["status"]) for g in r["gates"]] == [(g, "PASS") for g in GATES]
    assert (r["p0"], r["p1"], [h["id"] for h in r["hold_points"]]) == (0, 0, ["motor.screw_hole_depth_mm"])
    seen = {f["id"]: f for g in r["gates"] for f in g["findings"]}
    assert "clash seen as it must be" in seen["CTRL-CONTROL cover 2 mm too low"]["evidence"]
    assert {"Motor cable", "mate M008", "output_shaft", "FUSE-2A"} <= {s["what"] for s in r["skipped"]}


def test_example_break_demo():
    r = subprocess.run([sys.executable, str(EXAMPLE / "break_demo.py")], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "4 of 4 caught" in r.stdout, r.stdout + r.stderr


def test_gate_sees_what_is_left_out(example_copy):
    """A part that no step installs, an export of an older shape and a mate that is not there. Only the matching finding may fail."""
    folder = example_copy(("mechkit.toml", 'parts = ["cover", "bearing_upper"]', 'parts = ["cover"]'),
                          ("assembly.py", '"parts": ["bearing_upper", "cover"]}', '"parts": ["motor", "output_shaft"]}'),
                          ("mechkit.toml", "hub_mm = { value = 13.5", "hub_mm = { value = 11.5"))
    bad = failed(run_gates(folder, ["dfm", "sequence", "step"])[0])
    assert set(bad) == {"SEQ-COVERAGE", "DFM-wheel_37t-EXPORT", "MATE-M005"}
    assert bad["SEQ-COVERAGE"]["detail"]["missing"] == ["bearing_upper"]
    stale = failed(run_gates(folder, ["contract"])[0])
    assert {"FRESH-exports/stl/wheel_37t.stl"} <= set(stale)


def test_broken_cad_fails_every_gate_that_needs_it(example_copy, capfd):
    folder = example_copy(("assembly.py", "def groups() -> dict:", "print('noise from the CAD script')\n\n\ndef groups_gone() -> dict:"))
    assert main(["gate", str(folder), "--json", "--only", "bom,dfm,clashes,sequence,step"]) == 1
    r = json.loads(capfd.readouterr().out)                          # what the script prints does not end up in the JSON
    assert {g["gate"] for g in r["gates"] if g["status"] == "FAIL"} == {"bom", "dfm", "clashes", "sequence", "step"}
    assert all("no 'groups'" in f["evidence"] for f in failed(r).values())


def test_worker_processes_cannot_write_into_the_json(tmp_path):
    """Two workers import a module that prints. All of it must arrive on stderr."""
    (tmp_path / "noisy.py").write_text("import cadquery as cq\nprint('NOISE')\ndef build_pose(x=0):\n    return [('a', cq.Workplane('XY').box(1, 1, 1 + x))]\n")
    (tmp_path / "run.py").write_text("import sys\nfrom mechkit import parallel_pose_clash_check\nfrom mechkit.cli import _only_json_on_stdout\n"
                                     "if __name__ == '__main__':\n    with _only_json_on_stdout():\n"
                                     "        r = parallel_pose_clash_check(sys.argv[1], [{'x': 0}, {'x': 1}], max_workers=2)\n    print(r['workers'], r['ok'])\n")
    r = subprocess.run([sys.executable, str(tmp_path / "run.py"), str(tmp_path / "noisy.py")], capture_output=True, text=True)
    assert r.stdout.split() == ["2", "True"] and r.stderr.count("NOISE") == 2, r.stdout + r.stderr


def test_inspect(tmp_path):
    from PIL import Image
    assert main(["inspect", str(EXAMPLE), "--out", str(tmp_path)]) == 0
    assert {p.name for p in tmp_path.iterdir()} == {"ortho_6view.png", "exploded.png", "section_x.png", "section_y.png", "section_z.png"}
    for p in tmp_path.iterdir():
        im = np.asarray(Image.open(p).convert("RGB")).astype(int)
        ink = (im.min(2) < 230).mean()
        assert im.mean() > 180 and 0.03 < ink < 0.7, (p.name, im.mean(), ink)            # bright, and not blank
    sheet = np.asarray(Image.open(tmp_path / "ortho_6view.png").convert("L")).astype(int)
    h, w = (sheet.shape[0] - 64) // 2, sheet.shape[1] // 4
    for row in range(2):
        for col in range(4):
            assert sheet[64 + row * h + 80:64 + (row + 1) * h - 50, col * w + 10:(col + 1) * w - 10].std() > 8, (row, col)


def test_section_area_is_right(tmp_path):
    """A 40 mm cube with a 20 mm bore, cut through the axis: two faces of 10 x 40 mm, measured in the picture."""
    from PIL import Image

    from mechkit import render_inspection
    red = (1.0, 0.0, 0.0)
    render_inspection({"cube": (block(40, 40, 0, 40).cut(disc(10, 0, 40)), red)}, tmp_path, sections={"y": 0.0}, cell_px=400)
    im = np.asarray(Image.open(tmp_path / "section_y.png"))[64:].astype(int)
    filled = (abs(im - [255, 0, 0]).sum(2) < 12).sum() + (abs(im - [219, 56, 46]).sum(2) < 12).sum()
    mm = 0.9 * 600 / 40                                             # the cube fills 90 % of a picture 600 px high
    assert filled / mm ** 2 == pytest.approx(800, rel=0.03)


def test_release(example_copy, capsys):
    folder = example_copy()
    assert main(["release", str(folder)]) == 0
    out = folder / "out" / "release"
    assert {p.name for p in out.iterdir()} == {"Geared_Actuator.step", "ASSEMBLY_TREE.md", "mates_and_joints.json", "gate_report.json", "VERIFICATION_DOSSIER.md"}
    text = (out / "VERIFICATION_DOSSIER.md").read_text(encoding="utf-8")
    for want in ("STATUS: SOFTWARE-VERIFIED — READY FOR PROTOTYPE BUILD", "motor.screw_hole_depth_mm", "Motor cable (flexible, routed by hand)", "## Not Verified In Software",
                 "no torque rating is claimed", "`assembly.py`"):
        assert want in text, want
    assert str(folder) not in text and json.loads((out / "gate_report.json").read_text(encoding="utf-8"))["root"] == "."
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    (folder / "bom.csv").write_text((folder / "bom.csv").read_text().replace("SCR-M3X8,8", "SCR-M3X8,7"))
    capsys.readouterr()
    assert main(["release", str(folder)]) == 1
    said = capsys.readouterr().out
    assert "BOM-SCR-M3X8: BOM 7, CAD 8: 1 short" in said and "RELEASE REFUSED" in said
    assert before == {p.name: p.read_bytes() for p in out.iterdir()}


def test_starter_project_passes(tmp_path):
    assert main(["init", str(tmp_path / "s")]) == 0
    assert main(["gate", str(tmp_path / "s")]) == 0
