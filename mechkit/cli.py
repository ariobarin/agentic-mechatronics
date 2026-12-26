"""The mechkit command.

    mechkit init [dir]          a starter project
    mechkit gate [dir]          run the gates; exit 0 only if no P0 is open and every gate that ran finished
    mechkit inspect [dir]       PNG inspection sheets in out/inspect
    mechkit release [dir]       gates, then STEP, mates, tree and dossier in out/release; refuses if a gate fails
    mechkit video [dir]         assembly film in out/video (needs ffmpeg)

Exit codes: 0 passed, 1 failed, 2 wrong usage.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from importlib import resources
from pathlib import Path

from . import __version__
from .contract import ContractError, load_contract
from .gates import GATES, NotConfigured, Project, explain, run_gates

COLORS = {"PASS": "32", "FAIL": "31", "SKIP": "90", "P0": "31", "P1": "33"}


# =============================================================================
# Text output
# =============================================================================
def _paint(word: str, text: str | None = None) -> str:
    text = word if text is None else text
    use = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    return f"\033[{COLORS[word]}m{text}\033[0m" if use else text


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'s' * (n != 1)}"


def _title(command: str, project_dir: str) -> None:
    print(f"mechkit {__version__} {command}: {Path(project_dir).as_posix()}\n")


def _table_head() -> None:
    print(f"{'GATE':<10}{'STATUS':<8}{'CHECKS':>6}{'P0':>5}{'P1':>5}{'TIME':>9}", flush=True)


def _table_row(g: dict) -> None:
    print(f"{g['gate']:<10}{_paint(g['status'], format(g['status'], '<8'))}{g['checks']:>6}{g['p0']:>5}{g['p1']:>5}{g['elapsed_s']:>7.2f} s"
          + (f"   {g['reason']}" if g["reason"] else ""), flush=True)


def _summary(r: dict) -> None:
    bad = sorted((f for g in r["gates"] for f in g["findings"] if not f["ok"]), key=lambda f: f["severity"])
    if bad:
        print(f"\nFINDINGS ({len(bad)})")
        for f in bad:
            print(f"  {_paint(f['severity'])}  {f['id']}: {f['evidence']}")
    if r["hold_points"]:
        print(f"\nHOLD POINTS, measure before print ({len(r['hold_points'])})")
        for h in r["hold_points"]:
            print(f"  {h['id']} = {h['value']} ({h['source']})" + (f"\n      {h['note']}" if h["note"] else ""))
    if r["skipped"]:
        print(f"\nSKIPPED, not verified ({len(r['skipped'])})")
        for s in r["skipped"]:
            print(f"  {s['gate']}: {s['what']} ({s['reason']})")
    cad = f", {r['cad_load_s']:.1f} s of it loading the CAD" if r["cad_load_s"] >= 0.1 else ""
    word = "PASS" if r["ok"] else "FAIL"
    print(f"\n{_paint(word)}  {r['checks']} checks, {r['p0']} P0, {r['p1']} P1, {_count(len(r['hold_points']), 'hold point')}, {len(r['skipped'])} skipped"
          f"  [{r['elapsed_s']:.1f} s{cad}]")


@contextlib.contextmanager
def _only_json_on_stdout():
    """CAD scripts print, and so do native libraries and worker processes. With --json all of that goes to stderr."""
    sys.stdout.flush()
    try:
        saved = os.dup(1)
    except OSError:                                                 # no real stdout, for example under a GUI
        saved = None
    try:
        if saved is not None:
            os.dup2(2, 1)
        with contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        if saved is not None:
            os.dup2(saved, 1)
            os.close(saved)


# =============================================================================
# Commands
# =============================================================================
def cmd_init(a) -> int:
    root = Path(a.dir)
    files = {f.name: f.read_bytes() for f in resources.files("mechkit").joinpath("template").iterdir() if f.is_file()}
    there = [n for n in files if (root / n).exists()]
    if there:
        print(f"mechkit init: {', '.join(sorted(there))} already in {root}, nothing was written", file=sys.stderr)
        return 1
    root.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (root / name).write_bytes(data)
        print(f"wrote {(root / name).as_posix()}")
    print(f"\nNext: mechkit gate {root.as_posix()}")
    return 0


def _write_report(report: dict, path: str | None) -> None:
    if path:
        p = Path(path)
        p = p / "gate_report.json" if p.is_dir() else p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, indent=1), encoding="utf-8")


def cmd_gate(a) -> int:
    if a.json:
        with _only_json_on_stdout():
            report, _ = run_gates(a.dir, a.only, a.skip)
        print(json.dumps(report, indent=1))
    else:
        _title("gate", a.dir)
        _table_head()
        report, _ = run_gates(a.dir, a.only, a.skip, on_gate=_table_row)
        _summary(report)
    _write_report(report, a.report)
    return report["exit_code"]


def cmd_release(a) -> int:
    from .release import STATUS, release
    if a.json:
        with _only_json_on_stdout():
            report, done = release(a.dir)
        print(json.dumps({**report, "release": done}, indent=1))
    else:
        _title("release", a.dir)
        _table_head()
        report, done = release(a.dir, on_gate=_table_row)
        _summary(report)
        if done["released"]:
            print(f"\nSTATUS: {STATUS}")
            for f in done["files"]:
                print(f"  {Path(f).as_posix()}")
        else:
            print(f"\nRELEASE REFUSED: {done['reason']}. Nothing was written; files from an earlier release describe an earlier design.")
    return 0 if done["released"] else 1


def cmd_inspect(a) -> int:
    t = time.perf_counter()
    p = Project(load_contract(a.dir))
    if not p.has_cad:
        raise ContractError("nothing to draw: no [assembly]")
    cfg = p.contract.section("inspect")
    parts = {n: (q.shape, q.rgb) for n, q in p.parts.items()}
    load = time.perf_counter() - t
    from .inspect import render_inspection
    try:
        steps = p.steps
    except NotConfigured:
        steps = []
        print("no exploded view: [assembly] has no steps")
    cuts = {x: p.contract.num(cfg[f"section_{x}"], f"section_{x}") for x in "xyz" if f"section_{x}" in cfg}
    r = render_inspection(parts, a.out or p.contract.out / "inspect", p.contract.name, steps=steps, sections=cuts or None, cell_px=int(cfg.get("cell_px", 640)))
    for f in r["files"]:
        print(Path(f).as_posix())
    print(f"\n{len(r['files'])} sheets of {len(parts)} parts in {r['elapsed_s']:.1f} s, after {load:.1f} s loading the CAD")
    return 0


def film_steps(p: Project) -> list[dict]:
    """The build steps with what the film shows on its cards, taken from the metadata of the first part of each step."""
    cams = p.contract.section("video").get("camera", {})
    unknown = set(cams) - {s["part_label"] for s in p.steps}
    if unknown:
        raise ContractError(f"[video.camera] names steps that do not exist: {sorted(unknown)}")
    out = []
    for s in p.steps:
        names = [n for m in s.get("moves", [s]) for n in m["names"]]
        first = p.parts[names[0]] if names else None
        meta = first.meta if first else {}
        if meta.get("source") not in ("MAKE", "BUY"):
            raise ContractError(f"step {s['part_label']!r}: the film needs metadata source MAKE or BUY on {names[0] if names else 'a named part'}")
        cam = cams.get(s["part_label"], {})
        row = {"group_name": first.group[0], "source_type": meta["source"], "process": meta.get("process"), "vendor": meta.get("vendor"), "sku": meta.get("sku"),
               "price": meta.get("price"), "tags": [meta["material"]] if meta.get("material") else [], **s}
        row |= {f"camera_{k}": cam[k] for k in ("azimuth", "elevation") if k in cam} | ({"view_radius": cam["view_radius"]} if "view_radius" in cam else {})
        out.append(row)
    return out


def cmd_video(a) -> int:
    from .verify import check_build_sequence
    from .video import need_ffmpeg, render_piece_by_piece_video
    need_ffmpeg()                                                   # before minutes of work, not after
    p = Project(load_contract(a.dir))
    cfg = p.contract.section("video")
    steps = film_steps(p)
    out = p.contract.out / "video" / f"{p.contract.name}.mp4"
    kw = {k: cfg[k] for k in ("fps", "step_seconds") if k in cfg}
    if a.quick:
        kw |= {"resolution": (640, 360), "fps": 10, "step_seconds": 0.5, "intro_seconds": 0.3, "outro_seconds": 0.3}
    elif "resolution" in cfg:
        kw["resolution"] = tuple(cfg["resolution"])
    r = render_piece_by_piece_video(steps, out, cfg.get("title", p.contract.name), cfg.get("subtitle", ""), path_results=check_build_sequence(steps), **kw)
    print(f"{Path(r['mp4']).as_posix()}\n{Path(r['contact_sheet']).as_posix()}\n\n{r['steps']} steps, {r['seconds']:.1f} s of film in {r['elapsed_s']:.1f} s")
    return 0


def _gate_list(text: str) -> list[str]:
    names = [n.strip() for n in text.split(",") if n.strip()]
    unknown = [n for n in names if n not in GATES]
    if unknown or not names:
        raise argparse.ArgumentTypeError(f"{', '.join(unknown) or 'empty'}: choose from {', '.join(GATES)}")
    return names


def _parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="mechkit", description="Gate runner and design contract toolchain for parametric CAD assemblies.")
    top.add_argument("--version", action="version", version=f"mechkit {__version__}")
    sub = top.add_subparsers(dest="command", required=True, metavar="command")

    def command(name, fn, text):
        c = sub.add_parser(name, help=text, description=text)
        c.add_argument("dir", nargs="?", default=".", help="project folder (default: here)")
        c.set_defaults(run=fn)
        return c

    command("init", cmd_init, "write a starter project")
    g = command("gate", cmd_gate, "run the gates; exit 1 if any P0 is open or a gate could not run")
    g.add_argument("--only", type=_gate_list, metavar="GATES", help=f"comma-separated: {','.join(GATES)}")
    g.add_argument("--skip", type=_gate_list, default=[], metavar="GATES", help="gates to leave out; they are reported as skipped")
    g.add_argument("--json", action="store_true", help="print the report as JSON and nothing else")
    g.add_argument("--report", metavar="PATH", help="also write the JSON report to this file, or as gate_report.json into this folder")
    i = command("inspect", cmd_inspect, "render inspection sheets as PNG")
    i.add_argument("--out", help="folder for the sheets (default: out/inspect in the project)")
    r = command("release", cmd_release, "run every gate, then write STEP, mates, tree and dossier")
    r.add_argument("--json", action="store_true", help="print the report as JSON and nothing else")
    v = command("video", cmd_video, "render the assembly film (needs ffmpeg)")
    v.add_argument("--quick", action="store_true", help="small and short, to check the camera")
    return top


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            # pipes and files get UTF-8 on every system, and no character can fail a gate
            stream.reconfigure(errors="replace", **({} if stream.isatty() or "PYTHONIOENCODING" in os.environ else {"encoding": "utf-8"}))
    parser = _parser()
    a = parser.parse_args(argv)
    if a.command == "gate" and not [n for n in (a.only or GATES) if n not in a.skip]:
        parser.error("--only and --skip leave no gate to run")
    try:
        return a.run(a)
    except KeyboardInterrupt:
        raise
    except (Exception, SystemExit) as e:                            # inspect and video have no report to put a failure in
        print(f"mechkit {a.command}: {explain(e)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
