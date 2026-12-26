"""The gate runner: loads a project, runs its gates from fast to slow and returns one report.

    contract   specs are sourced, exports are newer than their sources     standard library
    lint       fasteners, tolerance stacks, wiring                         standard library
    bom        BOM quantities against the parts in the CAD
    dfm        every printed part, as exported, on the configured machine
    clashes    every pair of parts in every pose, control poses included
    sequence   every part goes in along its path, in build order
    step       nested STEP written, read back and compared; mates measured

A gate that crashes, finds no input or was asked for and is not configured is a P0. What was left out is listed as skipped.
"""

from __future__ import annotations

import json
import platform
import sys
import tempfile
import time
import traceback
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import cached_property
from pathlib import Path
from typing import Any, Callable, Iterable

from . import __version__
from .contract import CONFIG, Contract, ContractError, load_contract
from .findings import Finding, broken
from .lint import check_bom, count_items, read_bom, run_lint

GATES = ("contract", "lint", "bom", "dfm", "clashes", "sequence", "step")
# not `pip install mechkit[cad]`: on PyPI that name belongs to an unrelated project
INSTALL_CAD = 'pip install "mechkit[cad] @ git+https://github.com/ariobarin/agentic-mechatronics"'
CAD_MODULES = {"cadquery", "OCP", "numpy", "scipy", "trimesh", "numba", "vtk", "vtkmodules", "PIL"}


class NotConfigured(Exception):
    """The project does not ask for this gate."""


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)    # (what, reason)


@dataclass(frozen=True)
class Part:
    group: tuple[str, ...]
    shape: Any
    rgb: tuple[float, float, float]
    meta: dict


class Project:
    """A contract with the CAD behind it. The CAD module is imported on first use."""

    def __init__(self, contract: Contract):
        self.contract = contract
        self._failure: BaseException | None = None

    @property
    def has_cad(self) -> bool:
        return bool(self.contract.section("assembly"))

    @property
    def module_path(self) -> Path:
        name = self.contract.section("assembly").get("module")
        if not name:
            raise NotConfigured("no [assembly] module")
        path = self.contract.path(name)
        if not path.is_file():
            raise ContractError(f"[assembly] module {name} does not exist")
        return path

    @cached_property
    def module(self):
        if self._failure:                                           # five gates need it; import a broken module once
            raise self._failure
        try:
            path = self.module_path
            from .verify import _load_module
            sys.modules.pop(path.stem, None)                        # it may have been edited since
            return _load_module(str(path))
        except Exception as e:
            self._failure = e
            raise
        except SystemExit as e:                                     # sys.exit(0) in a CAD script must not end the gate as a success
            self._failure = RuntimeError(f"{path.name} called sys.exit({e.code!r}) while it was imported")
            raise self._failure from e

    def _named(self, key: str, default: str | None = None) -> Any:
        name = self.contract.section("assembly").get(key, default)
        if name is None:
            return None
        if not hasattr(self.module, name):
            raise ContractError(f"{self.module_path.name} has no {name!r}, named by [assembly] {key}")
        obj = getattr(self.module, name)
        return obj() if callable(obj) else obj

    @cached_property
    def groups(self) -> dict:
        got = self._named("groups", "groups")
        if not isinstance(got, dict) or not got:
            raise ContractError(f"[assembly] groups must be a dict of subassemblies, got {type(got).__name__}")
        return got

    @cached_property
    def parts(self) -> dict[str, Part]:
        from .step_tree import _collect
        return {n: Part(p["path"], p["shape"], p["rgb"], p["metadata"]) for n, p in _collect(self.contract.name, self.groups).items()}

    @cached_property
    def steps(self) -> list[dict]:
        """[[assembly.steps]], or what the named function returns. Part names are kept in "names" and resolved to shapes in "parts"."""
        raw = self.contract.section("assembly").get("steps")
        raw = self._named("steps") if isinstance(raw, str) else raw
        if not raw:
            raise NotConfigured("no steps in [assembly]")

        def resolve(row: dict, label: str) -> dict:
            row = dict(row)
            if "moves" in row:
                row["moves"] = [resolve(m, label) for m in row["moves"]]
                return row
            if not row.get("parts"):
                raise ContractError(f"step {label!r} has no parts")
            unknown = [p for p in row["parts"] if isinstance(p, str) and p not in self.parts]
            if unknown:
                raise ContractError(f"step {label!r}: no such part {unknown}")
            row["names"] = [p for p in row["parts"] if isinstance(p, str)]
            row["parts"] = [(self.parts[p].shape, self.parts[p].rgb) if isinstance(p, str) else p for p in row["parts"]]
            return row

        out = []
        for i, s in enumerate(raw):
            label = s.get("part_label") or f"step {i + 1}"
            if "insertion_vector" not in s and "moves" not in s:
                raise ContractError(f"step {label!r} has no insertion_vector")
            out.append({"step_num": i + 1, **resolve(s, label), "part_label": label})
        return out

    @cached_property
    def mates(self) -> list[dict]:
        return list(self._named("mates") or ())


# =============================================================================
# Gates
# =============================================================================
def gate_contract(p: Project, _: Path) -> Result:
    c = p.contract
    r = Result(c.check())
    if not c.section("freshness"):
        r.skipped.append(("freshness of exports", "no [freshness] in " + CONFIG))
    if not c.specs:
        r.skipped.append(("vendor dimensions", "no specs.json"))
    r.findings.insert(0, Finding("CONTRACT", "contract", "P0", True, f"{CONFIG} is valid, {sum(1 for _ in c.dims())} vendor dimensions, {len(c.section('params'))} decisions"))
    return r


def gate_lint(p: Project, _: Path) -> Result:
    found = run_lint(p.contract)
    if not found:
        raise NotConfigured("no [[fastener]], [[tolerance]], [[wire]] or [[rail]]")
    return Result(found)


def gate_bom(p: Project, _: Path) -> Result:
    cfg = p.contract.section("bom")
    if not cfg:
        raise NotConfigured("no [bom]")
    bom = read_bom(p.contract.path(cfg.get("file", "bom.csv")))
    source = cfg.get("cad", "assembly")
    if source == "assembly":
        parts = [(n, q.meta) for n, q in p.parts.items()]
    elif source.endswith(".json"):                                  # {item: qty}, or the mates_and_joints.json of a release
        data = json.loads(p.contract.path(source).read_text(encoding="utf-8-sig"))
        parts = [(n, q.get("metadata", {})) for n, q in data["parts"].items()] if "parts" in data else [(n, {}) for n, q in data.items() for _ in range(q)]
    else:
        from .step_tree import read_step_tree

        def leaves(node):
            return [x for c in node["children"] for x in leaves(c)] if "children" in node else [(node["name"], {})]
        parts = leaves(read_step_tree(p.contract.path(source)))
    non_cad = cfg.get("non_cad", [])
    return Result(check_bom(bom, count_items(parts, cfg.get("map")), non_cad), [(item, "bought but not modelled in the CAD") for item in non_cad])


def gate_dfm(p: Project, _: Path) -> Result:
    cfg = p.contract.section("dfm")
    if not cfg:
        raise NotConfigured("no [dfm]")
    from .profiles import profile_from_config
    from .verify import parallel_dfm_check
    folder = p.contract.path(cfg.get("stl", "exports/stl"))
    reviews = json.loads(p.contract.path(cfg["load_reviews"]).read_text(encoding="utf-8")) if cfg.get("load_reviews") else None
    profile = profile_from_config(cfg.get("profile"))
    r, seen = Result(), {}
    for part in parallel_dfm_check(folder, profile=profile, load_reviews=reviews)["parts"]:
        stem = Path(part["stl"]).stem
        seen[stem] = part
        fit = part.get("bed_fit", {})
        if part["fail"]:
            r.findings.append(Finding(f"DFM-{stem}", "dfm", "P0", False, "; ".join(part["fail"]), {"fail": part["fail"], "warn": part["warn"]}))
        else:
            r.findings.append(Finding(f"DFM-{stem}", "dfm", "P0", True, f"makeable on {profile.name}: {' x '.join(f'{v:g}' for v in fit['extents_mm'])} mm, "
                                      f"{part['volume_cm3']:g} cm3, {part['slices']['layers']} layers", {"extents_mm": fit["extents_mm"], "volume_cm3": part["volume_cm3"]}))
        r.findings += [Finding(f"DFM-{stem}-WARN", "dfm", "P1", False, w) for w in part["warn"]]
    if reviews is None:
        r.skipped.append(("strength across layers", "no [dfm] load_reviews"))
    if p.has_cad:                                                   # the files must be all the printed parts, and these versions of them
        for name, q in p.parts.items():
            process = str(q.meta.get("process", "")).upper()
            if q.meta.get("source") != "MAKE" and process != "FDM":
                continue
            if process != "FDM":
                r.skipped.append((name, f"no DFM rules for process {process or 'unknown'}"))
                continue
            stem = q.meta.get("stl", name)
            if stem not in seen:
                r.findings.append(Finding(f"DFM-{name}-EXPORT", "dfm", "P0", False, f"printed part has no {stem}.stl in {cfg.get('stl', 'exports/stl')}"))
            elif "volume_mm3" in seen[stem]:
                cad, stl = sum(s.Volume() for s in q.shape.Solids()), seen[stem]["volume_mm3"]
                ok = abs(cad - stl) <= max(0.01 * cad, 1.0)
                r.findings.append(Finding(f"DFM-{name}-EXPORT", "dfm", "P0", ok, f"{stem}.stl holds {stl:.0f} mm3, the CAD part {cad:.0f} mm3" + ("" if ok else ": export it again"),
                                          {"stl_mm3": stl, "cad_mm3": round(cad, 3)}))
    return r


def _pairs(rows: list, most: int = 3) -> str:
    return ", ".join(f"{a} x {b} {v:g} mm3" for a, b, v in rows[:most]) + (f" and {len(rows) - most} more" if len(rows) > most else "")


def gate_clashes(p: Project, _: Path) -> Result:
    cfg = p.contract.section("clashes")
    if not cfg:
        raise NotConfigured("no [clashes]")
    from .verify import VOL_TOL, parallel_pose_clash_check
    p.parts                                                         # a bad tree is reported once, here
    poses = cfg.get("pose") or [{"tag": "installed"}]
    if not all(q.get("tag") for q in poses):
        raise ContractError("every pose in [clashes] needs a tag")
    controls = [q["tag"] for q in poses if q.get("expect_clash")]
    got = parallel_pose_clash_check(p.module_path, [(q["tag"], q.get("args", {})) for q in poses], cfg.get("intended", ()),
                                    builder=cfg.get("builder", p.contract.section("assembly").get("groups", "groups")), placer=cfg.get("placer"),
                                    expect_clash=controls, tol_mm3=cfg.get("tol_mm3", VOL_TOL))
    r = Result()
    for tag, q in got["poses"].items():
        detail = {"tag": tag, "clashes": q["clashes"], "intended": q["intended"], "errors": [e.strip().splitlines()[-1] for e in q["errors"]]}
        if q["errors"]:
            r.findings.append(Finding(f"CLASH-{tag}", "clashes", "P0", False, f"could not be checked: {'; '.join(detail['errors'][:3])}", detail))
        elif tag in controls:
            seen = q["control"] == "seen"
            r.findings.append(Finding(f"CTRL-{tag}" if seen else "CTRL-BLIND", "clashes", "P0", seen, f"control pose, clash seen as it must be: {_pairs(q['clashes'])}" if seen
                                      else f"control pose {tag!r} must clash, and 0 clashes were found: the check is blind", detail))
        else:
            r.findings.append(Finding(f"CLASH-{tag}", "clashes", "P0", q["ok"], f"{len(q['clashes'])} clashes: {_pairs(q['clashes'])}" if q["clashes"]
                                      else f"{q['parts']} parts, {q['candidates']} close pairs, 0 clashes", detail))
    if not controls:
        r.findings.append(Finding("CTRL-NONE", "clashes", "P1", False, "no pose has expect_clash = true, so nothing shows that this gate can fail"))
    return r


def gate_sequence(p: Project, _: Path) -> Result:
    if not p.has_cad:
        raise NotConfigured("no [assembly]")
    from .verify import check_build_sequence, moves_of
    steps = p.steps
    r = Result()
    for row in check_build_sequence(steps)["steps"]:
        for m in row.get("moves", [row]):
            label = row["part_label"] + (f", move {m['move']}" if m is not row else "")
            fid = f"SEQ-{row['step_num']:02d}" + (f".{m['move']}" if m is not row else "")
            if m["status"] == "skipped":
                why = m.get("skip_reason") or "no reason given"
                r.skipped.append((label, why))
                if not m.get("skip_reason"):
                    r.findings.append(Finding(fid, "sequence", "P1", False, f"{label}: path_check is false without a skip_reason"))
                continue
            if m["status"] == "error":
                text = m["error"]
            elif m["ok"]:
                text = f"clear over {m['travel_mm']:g} mm, {m['against']} earlier part{'s' * (m['against'] != 1)} along the way"
            else:
                text = (f"{m['status']}: {m['installed_overlap_mm3']:.1f} mm3 overlap where installed, first contact after {m['first_contact_mm']:g} mm, "
                        f"{m['max_overlap_mm3']:.1f} mm3 at {m['max_overlap_at_mm']:g} mm")
            r.findings.append(Finding(fid, "sequence", "P0", m["ok"], f"{label}: {text}",
                                      {"step": row["part_label"], **{k: m[k] for k in ("status", "against", "travel_mm", "installed_overlap_mm3", "max_overlap_mm3", "first_contact_mm") if k in m}}))
    moves = [m for s in steps for m in moves_of(s)]
    if all(len(m["names"]) == len(m["parts"]) for m in moves):
        used = Counter(n for m in moves for n in m["names"])
        lost, twice = sorted(set(p.parts) - set(used)), sorted(n for n, k in used.items() if k > 1)
        why = [f"{what}: {', '.join(names[:6])}" for what, names in (("never installed", lost), ("installed twice", twice)) if names]
        r.findings.append(Finding("SEQ-COVERAGE", "sequence", "P0", not why, "; ".join(why) or f"all {len(used)} parts of the CAD are installed once", {"missing": lost, "twice": twice}))
    else:
        r.skipped.append(("coverage of the build order", "steps hold shapes instead of part names, so they cannot be compared with the CAD tree"))
    return r


def gate_step(p: Project, out: Path) -> Result:
    if not p.has_cad:
        raise NotConfigured("no [assembly]")
    from .step_tree import export_hierarchical_step
    p.parts
    e = export_hierarchical_step(p.contract.name, p.groups, out / f"{p.contract.name}.step", mates=p.mates)
    v = e["verification"]
    r = Result([Finding("STEP-ROUNDTRIP", "step", "P0", True, f"{v['schema']}, {v['parts']} parts in {v['subassemblies']} subassemblies read back: names, colors, volumes and positions match",
                        {k: v[k] for k in ("schema", "subassemblies", "parts", "solids", "volume_mm3")})])
    for m in json.loads(Path(e["mates_json"]).read_text(encoding="utf-8"))["mates"]:
        text = f"{m['type']} {' / '.join(m['parts'])}"
        if m["geometry"] == "not measurable":
            r.skipped.append((f"mate {m['id']}", f"{text}: geometry cannot prove it"))
        else:
            ok = m["geometry"] == "confirmed"
            r.findings.append(Finding(f"MATE-{m['id']}", "step", "P0", ok, text + (": measured on the solids" if ok else ": NOT FOUND in the geometry")))
    if not p.mates:
        r.skipped.append(("mates", "none are declared"))
    return r


RUN: dict[str, Callable[[Project, Path], Result]] = {
    "contract": gate_contract, "lint": gate_lint, "bom": gate_bom, "dfm": gate_dfm, "clashes": gate_clashes, "sequence": gate_sequence, "step": gate_step}


# =============================================================================
# Runner
# =============================================================================
def explain(e: BaseException) -> str:
    """One line that says what to do about an exception."""
    if isinstance(e, ImportError) and (e.name or "").partition(".")[0] in CAD_MODULES:
        return f"needs the CAD extra ({e.name} is not installed): {INSTALL_CAD}"
    if isinstance(e, ContractError):
        return str(e)
    at = traceback.extract_tb(e.__traceback__)
    return f"{type(e).__name__}: {e}" + (f" ({Path(at[-1].filename).name}:{at[-1].lineno})" if at else "")


def _needs_cad(project: Project, names: Iterable[str]) -> bool:
    c = project.contract
    asks = {"bom": bool(c.section("bom")) and c.section("bom").get("cad", "assembly") == "assembly", "dfm": bool(c.section("dfm")),
            "clashes": bool(c.section("clashes")), "sequence": True, "step": True}
    return project.has_cad and any(asks.get(n) for n in names)


def run_gates(project_dir: str | Path = ".", only: Iterable[str] | None = None, skip: Iterable[str] = (), *, step_dir: Path | None = None,
              on_gate: Callable[[dict], None] | None = None) -> tuple[dict, Project | None]:
    """Run the gates and return (report, project). report is plain JSON data, project is None if the contract is unreadable.

    only, skip  names from GATES. A gate named in `only` that the project does not configure fails instead of being skipped.
    step_dir    keeps the files of the step gate; without it they go to a temporary folder
    on_gate     called with each gate's part of the report as soon as it is done
    """
    t0 = time.perf_counter()
    asked = set(only or ())
    unknown = (asked | set(skip)) - set(GATES)
    if unknown:
        raise ValueError(f"no such gate: {sorted(unknown)}, known: {list(GATES)}")
    todo = [g for g in GATES if (not asked or g in asked) and g not in set(skip)]
    if not todo:
        raise ValueError("no gate is left to run")
    rows: list[dict] = []
    skipped: list[dict] = []
    load_s = 0.0

    def note(name: str, status: str, findings: list[Finding], seconds: float, reason: str = "") -> None:
        bad = Counter(f.severity for f in findings if not f.ok)
        rows.append({"gate": name, "status": status, "checks": len(findings), "p0": bad["P0"], "p1": bad["P1"], "elapsed_s": round(seconds, 2),
                     "reason": reason, "findings": [f.as_dict() for f in findings]})
        if on_gate:
            on_gate(rows[-1])

    try:
        contract = load_contract(project_dir)
        project: Project | None = Project(contract)
    except (ContractError, OSError) as e:
        contract = project = None
        note("contract", "FAIL", [broken("CONTRACT", "contract", str(e))], time.perf_counter() - t0)
        for g in todo:
            if g != "contract":
                note(g, "SKIP", [], 0.0, "the contract cannot be read")
                skipped.append({"gate": g, "what": f"gate {g}", "reason": "the contract cannot be read"})
    if project:
        with tempfile.TemporaryDirectory(prefix="mechkit_gate_", ignore_cleanup_errors=True) as tmp:
            if _needs_cad(project, todo):                           # timed apart, so that no gate is charged for importing the CAD
                t = time.perf_counter()
                try:
                    project.parts
                except (Exception, SystemExit):                     # every gate that needs the CAD reports it
                    pass
                load_s = time.perf_counter() - t
            for g in GATES:
                if g not in todo:
                    reason = "not in --only" if asked and g not in asked else "left out with --skip"
                    note(g, "SKIP", [], 0.0, reason)
                    skipped.append({"gate": g, "what": f"gate {g}", "reason": reason})
                    continue
                t, reason, r = time.perf_counter(), "", Result()
                try:
                    r = RUN[g](project, step_dir or Path(tmp))
                    status = "FAIL" if any(not f.ok and f.severity == "P0" for f in r.findings) else "PASS"
                except NotConfigured as e:
                    status, reason = "SKIP", f"not configured: {e}"
                    if g in asked:
                        status, r = "FAIL", Result([broken(f"{g.upper()}-CONFIG", g, f"asked for with --only, but {reason}")])
                    else:
                        r = Result(skipped=[(f"gate {g}", reason)])
                except (Exception, SystemExit) as e:                # a crash is a failure, whatever the reason
                    status = "FAIL"
                    f = broken(f"{g.upper()}-ERROR", g, explain(e))
                    r = Result([Finding(f.id, f.gate, f.severity, f.ok, f.evidence, {**f.detail, "traceback": traceback.format_exc(limit=-6)})])
                skipped += [{"gate": g, "what": what, "reason": why} for what, why in r.skipped]
                note(g, status, r.findings, time.perf_counter() - t, reason)
    p0, p1 = sum(x["p0"] for x in rows), sum(x["p1"] for x in rows)
    ok = p0 == 0 and all(x["status"] != "FAIL" for x in rows)
    report = {
        "schema": "mechkit.gate/1", "mechkit": __version__, "project": contract.name if contract else Path(project_dir).resolve().name,
        "root": str(contract.root if contract else Path(project_dir).resolve()), "time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(), "platform": platform.platform(),
        "ok": ok, "exit_code": 0 if ok else 1, "p0": p0, "p1": p1, "checks": sum(x["checks"] for x in rows),
        "cad_load_s": round(load_s, 2), "elapsed_s": round(time.perf_counter() - t0, 2),
        "gates": rows, "hold_points": contract.hold_points() if contract else [], "skipped": skipped}
    return report, project
