"""mechkit release: every gate, and only if all of them hold a STEP file, a mate catalog and a dossier that says what was not checked."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from .contract import CONFIG
from .gates import Project, run_gates

STATUS = "SOFTWARE-VERIFIED — READY FOR PROTOTYPE BUILD"
# True for every project, whatever its gates say.
NOT_VERIFIED = (
    "That vendor dimensions are true: a wrong datasheet value passes every gate at once",
    "Strength, stiffness, fatigue, creep and resonance (no FEA is run)",
    "Temperatures, in normal use and with a driver or heater stuck on",
    "Real process capability: tolerances are the ones you declared, not measured on parts",
    "Behaviour of flexible parts, adhesives, lubricants and heat-set inserts",
    "Circuit function, firmware, EMC, electrical safety and any certification",
)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _cell(x) -> str:
    return str(x).replace("|", "/").replace("\n", " ")


def inputs_of(project: Project) -> list[Path]:
    c = project.contract
    found = [c.path(CONFIG), c.path(c.section("project").get("specs", "specs.json")), project.module_path]
    if c.section("bom"):
        found.append(c.path(c.section("bom").get("file", "bom.csv")))
    f = c.section("freshness")
    found += [p for pattern in (*f.get("sources", ()), *f.get("artifacts", ())) for p in sorted(c.root.glob(pattern))]
    return [p for p in dict.fromkeys(found) if p.is_file()]


def dossier(report: dict, project: Project, files: list[str]) -> str:
    c = project.contract
    findings = [f for g in report["gates"] for f in g["findings"]]
    out = [f"# {report['project']}: verification dossier", "", f"**`STATUS: {STATUS}`**", "",
           f"Every configured gate passed: {report['checks']} checks, 0 P0, {report['p1']} P1, {len(report['hold_points'])} open hold point{'s' * (len(report['hold_points']) != 1)}, {len(report['skipped'])} skipped. "
           "This says the design agrees with its own inputs. No part has been built or measured.", "",
           f"Generated {report['time_utc']} by mechkit {report['mechkit']} (Python {report['python']}). Files: {', '.join(f'`{f}`' for f in files)}.", "",
           "## Hold points", "", "Measure these before you make or connect anything that depends on them.", ""]
    if report["hold_points"]:
        out += ["| Dimension | Value used | Where it came from | What to do |", "|---|---|---|---|"]
        out += [f"| [ ] `{h['id']}` {_cell(h['mpn'])} | {h['value']} | {_cell(h['source'])} | {_cell(h['note']) or 'measure it, then set status to measured'} |" for h in report["hold_points"]]
    else:
        out.append("None: no entry of specs.json is `measure-before-print`.")
    out += ["", "## Gates", "", "| Gate | Status | Checks | P0 | P1 |", "|---|---|---:|---:|---:|"]
    out += [f"| {g['gate']} | {g['status']}{' (' + _cell(g['reason']) + ')' if g['reason'] else ''} | {g['checks']} | {g['p0']} | {g['p1']} |" for g in report["gates"]]
    if report["p1"]:
        out += ["", "### Open P1 findings", ""] + [f"- `{f['id']}` {f['evidence']}" for f in findings if not f["ok"]]
    out += ["", "## Evidence", "", "| Check | Result |", "|---|---|"]
    out += [f"| `{f['id']}` | {_cell(f['evidence'])} |" for f in findings if f["ok"] and not f["id"].startswith("SPEC-")]
    out += ["", "## Skipped", ""]
    out += [f"- **{s['gate']}**: {s['what']} ({s['reason']})" for s in report["skipped"]] or ["Nothing."]
    out += ["", "## Not Verified In Software", ""]
    out += [f"- {t}" for t in (*c.section("release").get("not_verified", ()), *NOT_VERIFIED)]
    out += ["", "## Inputs", "", "The dossier is valid for exactly these files.", "", "| File | SHA-256 (first 16) |", "|---|---|"]
    out += [f"| `{p.relative_to(c.root).as_posix() if p.is_relative_to(c.root) else p.name}` | `{_hash(p)}` |" for p in inputs_of(project)]
    return "\n".join([*out, ""])


def release(project_dir: str | Path = ".", on_gate: Callable[[dict], None] | None = None) -> tuple[dict, dict]:
    """Returns (gate report, {"released", "reason", "dir", "files"}). Nothing is written unless every gate holds."""
    with tempfile.TemporaryDirectory(prefix="mechkit_release_", ignore_cleanup_errors=True) as tmp:
        stage = Path(tmp)
        report, project = run_gates(project_dir, step_dir=stage, on_gate=on_gate)
        step = next(g for g in report["gates"] if g["gate"] == "step")
        why = "a gate failed" if not report["ok"] else f"there is no STEP file: {step['reason']}" if step["status"] != "PASS" else ""
        if why:
            return report, {"released": False, "reason": why, "dir": None, "files": []}
        (stage / "gate_report.json").write_text(json.dumps({**report, "root": "."}, indent=1), encoding="utf-8")
        names = [f"{project.contract.name}.step", "ASSEMBLY_TREE.md", "mates_and_joints.json", "gate_report.json", "VERIFICATION_DOSSIER.md"]
        (stage / names[-1]).write_text(dossier(report, project, names[:-1]), encoding="utf-8")
        out = project.contract.out / "release"
        out.mkdir(parents=True, exist_ok=True)
        for n in names:
            shutil.copyfile(stage / n, out / n)
        return report, {"released": True, "reason": "", "dir": str(out), "files": [str(out / n) for n in names]}
