"""Everything that needs no CAD kernel: contract, lint, BOM, freshness, exit codes and the JSON report."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mechkit import __version__
from mechkit.cli import main
from mechkit.contract import ContractError, load_contract
from mechkit.gates import GATES, run_gates
from mechkit.lint import check_bom, check_fastener, check_rail, check_tolerance, check_wire, count_items, read_bom
from mechkit.profiles import FDM, FdmProfile, profile_from_config

HEAVY = ("cadquery", "OCP", "numpy", "scipy", "trimesh", "numba", "vtk", "vtkmodules", "PIL")
SPECS = {
    "bearing_608": {"mpn": "608-2RS",
                    "od_mm": {"value": 21.9955, "tol_mm": 0.0045, "source": "ISO 492", "status": "datasheet"},
                    "width_mm": {"value": 7.0, "source": "ISO 15", "status": "datasheet"}},
    "motor": {"mpn": "M-1", "hole_mm": {"value": 4.5, "source": "seller photo", "status": "measure-before-print", "note": "use a screw"}},
}


@pytest.fixture
def project(tmp_path):
    """project(toml, specs) writes a project and returns its folder."""
    def write(toml: str, specs: dict | None = SPECS, **files: str) -> Path:
        (tmp_path / "mechkit.toml").write_text(toml, encoding="utf-8")
        if specs is not None:
            (tmp_path / "specs.json").write_text(json.dumps(specs), encoding="utf-8")
        for name, text in files.items():
            (tmp_path / name.replace("__", ".")).write_text(text, encoding="utf-8")
        return tmp_path
    return write


def failed(report: dict) -> dict[str, dict]:
    return {f["id"]: f for g in report["gates"] for f in g["findings"] if not f["ok"]}


def gate(folder, *args) -> dict:
    return run_gates(folder, *args)[0]


# =============================================================================
# The package stays light
# =============================================================================
def test_core_never_imports_the_cad_stack(project):
    """In a fresh interpreter in which importing any CAD module is an error, the pure gates run and the CAD gates say what to install."""
    folder = project('[params]\na = 1\n[assembly]\nmodule = "assembly.py"\n[bom]\nfile = "bom.csv"\ncad = "cad.json"\n',
                     bom__csv="item,qty\nX,2\n", cad__json='{"X": 2}', assembly__py="import cadquery\n")
    code = (f"import sys\nfor m in {HEAVY!r}: sys.modules[m] = None\n"
            "import mechkit.lint, mechkit.contract, mechkit.gates, mechkit.release\nfrom mechkit.cli import main\n"
            "pure = main(['gate', sys.argv[1], '--only', 'contract,bom'])\nsys.exit(10 * pure + main(['gate', sys.argv[1], '--only', 'step']))")
    r = subprocess.run([sys.executable, "-c", code, str(folder)], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])})
    assert r.returncode == 1, r.stdout + r.stderr                   # pure gates 0, CAD gate 1
    assert "needs the CAD extra" in r.stdout and "agentic-mechatronics" in r.stdout


# =============================================================================
# Fasteners
# =============================================================================
@pytest.mark.parametrize("screw, ok, word", [(8, True, "allowed"), (10, False, "bottoms out"), (6, False, "short bite")])
def test_fastener_depth(screw, ok, word):
    f, = check_fastener("m", screw_mm=screw, clamped_mm=4, hole_mm=4.5, min_engage_mm=3)
    assert (f.id, f.severity, f.ok) == ("FAST-m", "P0", ok)
    assert word in f.evidence and f.detail["depth_mm"] == screw - 4


def test_fastener_limits_are_inclusive_and_survive_rounding():
    assert check_fastener("a", screw_mm=12.1, clamped_mm=4.1, hole_mm=8.5, min_engage_mm=8.0)[0].ok          # 12.1 - 4.1 is not 8.0 in floats
    assert not check_fastener("a", screw_mm=12.1, clamped_mm=4.0, hole_mm=8.5, min_engage_mm=8.0)[0].ok


def test_fastener_washer_clearance_and_through_hole():
    assert check_fastener("a", screw_mm=10, clamped_mm=4, washer_mm=0.5, hole_mm=6, min_engage_mm=5)[0].detail["depth_mm"] == 5.5
    assert not check_fastener("a", screw_mm=10, clamped_mm=4, hole_mm=6.5, min_engage_mm=5, bottom_clearance_mm=1)[0].ok
    assert check_fastener("a", screw_mm=60, clamped_mm=4, hole_mm=math.inf, min_engage_mm=5)[0].ok


def test_fastener_access():
    base = dict(screw_mm=8, clamped_mm=4, hole_mm=5, min_engage_mm=3, head_d_mm=5.5)
    assert [f.ok for f in check_fastener("a", **base, corridor_d_mm=6.0)] == [True, True]
    depth, access = check_fastener("a", **base, tool_d_mm=7, corridor_d_mm=6.5)
    assert depth.ok and not access.ok and access.id == "FAST-a-ACCESS" and "tool 7 mm" in access.evidence
    with pytest.raises(ValueError):
        check_fastener("a", **base)                                 # a head diameter that nothing compares


@pytest.mark.parametrize("bad", [math.nan, -1, "8"])
def test_fastener_refuses_bad_numbers(bad):
    with pytest.raises(ValueError):
        check_fastener("a", screw_mm=bad, clamped_mm=4, hole_mm=5, min_engage_mm=3)


# =============================================================================
# Tolerance stacks
# =============================================================================
STACK = [("a", 10.0, 0.3, 1), ("b", 4.0, 0.4, -1), ("c", 5.0, 1.2, -1)]     # 0.3-0.4-1.2: the root sum square is exactly 1.3


def test_tolerance_math_is_exact():
    d = check_tolerance("t", STACK, [-1, 3]).detail
    assert d["nominal_mm"] == pytest.approx(1.0, abs=1e-12)
    assert d["worst_case_mm"] == pytest.approx([1 - 1.9, 1 + 1.9], abs=1e-12)
    assert d["rss_mm"] == pytest.approx([1 - 1.3, 1 + 1.3], abs=1e-12)
    assert check_tolerance("t", STACK, [-9, 9], k=1.5).detail["rss_mm"] == pytest.approx([1 - 1.95, 1 + 1.95], abs=1e-12)


def test_tolerance_modes():
    target = [-0.4, 2.4]                                            # RSS (-0.3 to 2.3) fits, worst case (-0.9 to 2.9) does not
    worst, rss = check_tolerance("t", STACK, target), check_tolerance("t", STACK, target, mode="rss", severity="P1")
    assert not worst.ok and worst.severity == "P0" and "largest contributor c" in worst.evidence
    assert rss.ok and rss.severity == "P1" and "the worst case is outside" in rss.evidence
    assert not check_tolerance("t", STACK, target, mode="rss", k=1.5).ok
    assert check_tolerance("t", STACK, [-0.9, 2.9]).ok              # exactly on the limit


@pytest.mark.parametrize("kw", [{"mode": "sigma"}, {"severity": "P5"}, {"k": 0}, {"target_mm": [2, 1]}, {"contributors": []}, {"contributors": [("a", 1, 0.1, 2)]}])
def test_tolerance_refuses_nonsense(kw):
    with pytest.raises(ValueError):
        check_tolerance("t", **{"contributors": STACK, "target_mm": [-1, 3], **kw})


def test_tolerance_reads_specs_and_params(project):
    folder = project("""
[params]
seat = { value = 22.12, tol_mm = 0.10 }
[[tolerance]]
id = "seat"
target_mm = [0.0, 0.25]
contributors = [{ name = "hole", spec = "params.seat" }, { name = "ring", spec = "bearing_608.od_mm", sign = -1 }]
""")
    f = gate(folder, ["lint"])["gates"][1]["findings"][0]
    assert f["ok"] and f["detail"]["worst_case_mm"] == pytest.approx([22.12 - 21.9955 - 0.1045, 22.12 - 21.9955 + 0.1045])
    specs = json.loads(json.dumps(SPECS))
    specs["bearing_608"]["od_mm"]["value"] = 22.1                   # layer 0 drives the stack: only specs.json changes
    (folder / "specs.json").write_text(json.dumps(specs))
    assert "TOL-seat" in failed(gate(folder, ["lint"]))


@pytest.mark.parametrize("row, why", [
    ('{ spec = "bearing_608.width_mm" }', "Unknown is not zero"),
    ('{ spec = "bearing_608.nope" }', "no 'bearing_608.nope'"),
    ('{ name = "x", tol_mm = 0.1 }', "either spec or nominal_mm"),
    ('{ spec = "bearing_608.od_mm", nominal_mm = 22 }', "either spec or nominal_mm"),
])
def test_tolerance_that_cannot_be_evaluated_is_p0(project, row, why):
    f = failed(gate(project(f'[[tolerance]]\nid = "t"\ntarget_mm = [0, 1]\ncontributors = [{row}]\n'), ["lint"]))["TOL-t"]
    assert f["severity"] == "P0" and why in f["evidence"]


# =============================================================================
# Wiring
# =============================================================================
@pytest.mark.parametrize("load, fuse, wire, ok", [(1.5, 2, 3, True), (2, 2, 3, False), (1.5, 3, 3, True), (1.5, 5, 3, False)])
def test_fuse_protects_the_wire(load, fuse, wire, ok):
    assert check_wire("w", load_a=load, fuse_a=fuse, wire_rated_a=wire)[0].ok is ok


def test_voltage_drop():
    base = dict(load_a=2, fuse_a=3, wire_rated_a=5, length_m=1.5, ohm_per_m=0.05)
    drop = check_wire("w", **base, max_vdrop_v=0.3)[1]
    assert drop.ok and drop.detail["vdrop_v"] == pytest.approx(2 * 1.5 * 2 * 0.05)
    assert not check_wire("w", **base, max_vdrop_v=0.29)[1].ok
    with pytest.raises(ValueError):
        check_wire("w", **base)                                     # no limit given


def test_rail_budget():
    loads = [("motor", 1.5), ("logic", 0.5)]
    assert check_rail("r", loads, 2.5).ok                           # 2.0 A at the limit of 2.5 A x 0.8
    assert not check_rail("r", loads, 2.4).ok and check_rail("r", loads, 2.4, derate=1.0).ok
    with pytest.raises(ValueError):
        check_rail("r", loads, 2.5, derate=1.2)


# =============================================================================
# BOM
# =============================================================================
def test_bom_parity():
    got = {f.id: f for f in check_bom({"screw": 8, "nut": 3, "ghost": 1, "grease": 1}, {"screw": 8, "nut": 4, "plate": 1}, ["grease"])}
    assert got["BOM-screw"].ok and got["BOM-grease"].ok
    assert not got["BOM-nut"].ok and "1 short" in got["BOM-nut"].evidence
    assert not got["BOM-plate"].ok and got["BOM-plate"].severity == "P0"
    assert not got["BOM-ghost"].ok and got["BOM-ghost"].severity == "P1"
    assert not check_bom({"screw": 1}, {"screw": 1}, ["screw"])[0].ok                    # declared absent, but modelled


def test_bom_files_and_names(tmp_path):
    (tmp_path / "a.csv").write_text("item,qty\nscrew,4\nscrew,4\n", encoding="utf-8-sig")
    (tmp_path / "a.json").write_text('[{"item": "screw", "qty": 8}]')
    assert read_bom(tmp_path / "a.csv") == read_bom(tmp_path / "a.json") == {"screw": 8}
    for bad in ("item,qty\nscrew,\n", "item,qty\nscrew,0\n", "item,qty\n,3\n", "item,qty\n", "part,count\nscrew,1\n"):
        (tmp_path / "a.csv").write_text(bad)
        with pytest.raises(ValueError):
            read_bom(tmp_path / "a.csv")
    parts = [("screw_1", {}), ("screw_2", {}), ("plate", {"bom": "PLATE"}), ("bearing_608", {})]
    assert count_items(parts, {"SCR": r"screw_\d+"}) == {"SCR": 2, "PLATE": 1, "bearing_608": 1}


def test_bom_gate_exit_codes(project):
    folder = project('[bom]\ncad = "cad.json"\n', bom__csv="item,qty\nA,1\nB,1\n", cad__json='{"A": 1}')
    r = gate(folder, ["bom"])
    assert (r["exit_code"], r["p0"], r["p1"]) == (0, 0, 1)          # an orphan is a P1 and does not block
    (folder / "bom.csv").unlink()
    assert gate(folder, ["bom"])["exit_code"] == 1


# =============================================================================
# Contract, hold points, freshness
# =============================================================================
def test_hold_points_are_always_reported(project, capsys):
    folder = project('[[fastener]]\nid = "m"\nscrew_mm = 8\nclamped_mm = 4\nhole_mm = "motor.hole_mm"\nmin_engage_mm = 3\n')
    r = gate(folder)
    assert r["ok"] and [h["id"] for h in r["hold_points"]] == ["motor.hole_mm"]
    assert "[unmeasured: motor.hole_mm]" in r["gates"][1]["findings"][0]["evidence"]
    assert gate(folder, ["lint"])["hold_points"] == r["hold_points"]                    # even if the contract gate is not asked for
    assert main(["gate", str(folder)]) == 0
    assert "motor.hole_mm = 4.5" in capsys.readouterr().out


@pytest.mark.parametrize("entry, why", [
    ({"value": 1, "status": "datasheet"}, "no source"),
    ({"value": 1, "source": "x", "status": "guess"}, "status is 'guess'"),
    ({"source": "x", "status": "datasheet"}, "value is None"),
    ({"value": 1, "tol_mm": -1, "source": "x", "status": "datasheet"}, "tol_mm is -1"),
    (5, "needs value, source and status"),
])
def test_unsourced_dimensions_fail(project, entry, why):
    f = failed(gate(project("[params]\n", {"p": {"mpn": "x", "d_mm": entry}}), ["contract"]))["SPEC-p.d_mm"]
    assert f["severity"] == "P0" and why in f["evidence"]


@pytest.mark.parametrize("toml, why", [
    ("[[fastner]]\nid = 'x'\n", "fastner"),                         # a misspelled table must not be a check that never runs
    ("[[fastener]]\nid = 'x'\nscrew = 8\n", "screw"),
    ("[[fastener]]\nscrew_mm = 8\n", "needs an id"),
    ("[[wire]]\nid = 'a'\n[[wire]]\nid = 'a'\n", "unique"),
    ("[clashes]\npose = [{ tag = 'a', expected_clash = true }]\n", "expected_clash"),
    ("[params\n", "mechkit.toml"),
])
def test_config_mistakes_fail_the_gate(project, toml, why):
    r = gate(project(toml))
    assert r["exit_code"] == 1 and why in r["gates"][0]["findings"][0]["evidence"]
    assert [g["status"] for g in r["gates"]] == ["FAIL"] + ["SKIP"] * 6


def test_missing_project_and_bad_specs(tmp_path, project):
    assert gate(tmp_path)["exit_code"] == 1
    folder = project("[params]\n", None, specs__json='{"a": {"mpn": "x"}, "a": {"mpn": "y"}}')
    with pytest.raises(ContractError, match="repeated key"):
        load_contract(folder)


def test_missing_lint_fields_are_p0(project):
    bad = failed(gate(project('[[fastener]]\nid = "f"\nscrew_mm = 8\n[[wire]]\nid = "w"\nload_a = "motor.nope"\n[[rail]]\nid = "r"\nloads = []\nsupply_rated_a = 1\n'), ["lint"]))
    assert set(bad) == {"FAST-f", "ELEC-w", "ELEC-r"} and all(f["severity"] == "P0" for f in bad.values())


def test_freshness(project):
    folder = project('[freshness]\nsources = ["a.py"]\nartifacts = ["out/*.stl"]\nrebuild = "python a.py"\n', a__py="")
    missing = failed(gate(folder, ["contract"]))["FRESH-out/*.stl"]
    assert "missing artifact" in missing["evidence"] and "python a.py" in missing["evidence"]
    (folder / "out").mkdir()
    stl, src, now = folder / "out" / "p.stl", folder / "a.py", time.time()
    stl.write_text("")
    os.utime(src, (now, now))
    for behind, ok in ((-60, True), (1, True), (60, False)):        # one second is what a checkout can do, a minute is an edit
        os.utime(stl, (now - behind, now - behind))
        r = gate(folder, ["contract"])
        assert r["ok"] is ok, behind
    assert "stale: a.py is 60 s newer" in failed(r)["FRESH-out/p.stl"]["evidence"]
    src.unlink()
    assert "missing source" in failed(gate(folder, ["contract"]))["FRESH-a.py"]["evidence"]


# =============================================================================
# Command line
# =============================================================================
def test_init_gives_a_project_that_passes(tmp_path, capsys):
    folder = tmp_path / "new"
    assert main(["init", str(folder)]) == 0
    assert {p.name for p in folder.iterdir()} == {"mechkit.toml", "specs.json", "assembly.py", "bom.csv"}
    assert main(["gate", str(folder), "--only", "contract,lint"]) == 0
    (folder / "bom.csv").write_text("mine")
    assert main(["init", str(folder)]) == 1 and (folder / "bom.csv").read_text() == "mine"      # never overwrites
    assert "already in" in capsys.readouterr().err


def test_json_report_schema(project, capsys, tmp_path):
    folder = project('[[wire]]\nid = "w"\nload_a = 5\nfuse_a = 4\nwire_rated_a = 6\n')
    out = tmp_path / "reports" / "r.json"
    assert main(["gate", str(folder), "--json", "--report", str(out)]) == 1
    r = json.loads(capsys.readouterr().out)                         # nothing else is on stdout
    assert r == json.loads(out.read_text())
    assert (r["schema"], r["mechkit"], r["ok"], r["exit_code"], r["p0"]) == ("mechkit.gate/1", __version__, False, 1, 1)
    assert [g["gate"] for g in r["gates"]] == list(GATES)
    assert all(set(g) == {"gate", "status", "checks", "p0", "p1", "elapsed_s", "reason", "findings"} for g in r["gates"])
    f = failed(r)["ELEC-w"]
    assert set(f) == {"id", "gate", "severity", "ok", "evidence", "detail"} and "the fuse blows in normal use" in f["evidence"]
    assert main(["gate", str(folder), "--report", str(tmp_path)]) == 1 and (tmp_path / "gate_report.json").is_file()


def test_skipping_is_visible_and_asking_for_nothing_fails(project, capsys):
    folder = project("[params]\n")
    r = gate(folder, None, ["lint"])
    assert r["ok"] and {"gate": "lint", "what": "gate lint", "reason": "left out with --skip"} in r["skipped"]
    assert gate(folder)["ok"]                                       # an unconfigured gate is skipped ...
    asked = gate(folder, ["bom"])
    assert not asked["ok"] and "BOM-CONFIG" in failed(asked)        # ... unless somebody asked for it
    for args in (["--only", "nope"], ["--only", "lint", "--skip", "lint"]):
        with pytest.raises(SystemExit) as e:
            main(["gate", str(folder), *args])
        assert e.value.code == 2


def test_a_crash_is_a_failure(project, monkeypatch):
    from mechkit import gates
    monkeypatch.setitem(gates.RUN, "lint", lambda *_: 1 / 0)
    r = gate(project("[params]\n"), ["lint"])
    assert r["exit_code"] == 1 and "ZeroDivisionError" in failed(r)["LINT-ERROR"]["evidence"]


def test_sys_exit_in_the_cad_script_is_a_failure(project, capsys):
    pytest.importorskip("numpy")                                    # the loader lives next to the geometry
    folder = project('[assembly]\nmodule = "quits.py"\n', quits__py="import sys\nsys.exit(0)\n")
    assert main(["gate", str(folder)]) == 1 and "called sys.exit(0)" in capsys.readouterr().out
    assert main(["inspect", str(folder)]) == 1


def test_unmeasured_mark_only_where_the_dimension_is_used(project):
    folder = project('[[fastener]]\nid = "m"\nscrew_mm = 8\nclamped_mm = 4\nhole_mm = "motor.hole_mm"\nmin_engage_mm = 3\nhead_d_mm = 5.5\ncorridor_d_mm = 7\n')
    depth, access = gate(folder, ["lint"])["gates"][1]["findings"]
    assert depth["detail"]["unmeasured"] == ["motor.hole_mm"] and "unmeasured" not in access["detail"]


def test_release_refuses_without_a_passing_gate(project, capsys):
    folder = project('[[wire]]\nid = "w"\nload_a = 5\nfuse_a = 4\nwire_rated_a = 6\n')
    assert main(["release", str(folder)]) == 1 and "RELEASE REFUSED: a gate failed" in capsys.readouterr().out
    (folder / "mechkit.toml").write_text("[params]\n")
    assert main(["release", str(folder)]) == 1 and "no STEP file" in capsys.readouterr().out     # passes, but there is nothing to release
    assert not (folder / "out").exists()


# =============================================================================
# Machine profiles
# =============================================================================
def test_profiles_from_config():
    p = profile_from_config({"base": "generic_256_keepout", "name": "X", "build_volume": [180, 180, 180], "layer": 0.16})
    assert (p.name, p.build_volume, p.layer, p.keepout) == ("X", (180.0, 180.0, 180.0), 0.16, (18.0, 28.0))
    assert profile_from_config(None) == FdmProfile() == FDM["generic_256"]
    for bad in ({"base": "nope"}, {"layr": 0.2}, {"build_volume": [1, 2]}, {"layer": "0.2"}, {"layer": -1}):
        with pytest.raises(ValueError):
            profile_from_config(bad)
