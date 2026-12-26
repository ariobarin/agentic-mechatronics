"""Deterministic hardware lint: fasteners, tolerance stacks, wiring and BOM parity. Standard library only.

Each check_* function takes plain numbers and returns Findings. run_lint() and run_bom() feed them from a contract, where any
number may also be a reference such as "bearing_608.od_mm" or "params.floor_mm".
"""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Iterable, Sequence

from .contract import Contract, ContractError, is_number
from .findings import SEVERITIES, Finding, broken

EPS = 1e-9                              # 8.0 - 4.0 - 0.0 must meet a limit of 4.0 whatever the rounding


def _need(**numbers: float) -> None:
    bad = [f"{k} = {v!r}" for k, v in numbers.items() if not is_number(v) or v < 0]
    if bad:
        raise ValueError(f"must be a number >= 0: {', '.join(bad)}")


# =============================================================================
# Fasteners
# =============================================================================
def check_fastener(id: str, *, screw_mm: float, clamped_mm: float, hole_mm: float, min_engage_mm: float, washer_mm: float = 0.0,
                   bottom_clearance_mm: float = 0.5, head_d_mm: float | None = None, tool_d_mm: float | None = None,
                   corridor_d_mm: float | None = None, access_clearance_mm: float = 0.5) -> list[Finding]:
    """Enough thread, no bottoming, and optionally a straight way in for the head and the tool.

    depth = screw - clamped - washer, and min_engage <= depth <= hole - bottom_clearance. hole_mm = inf is a through hole.
    """
    _need(screw_mm=screw_mm, clamped_mm=clamped_mm, washer_mm=washer_mm, hole_mm=hole_mm, min_engage_mm=min_engage_mm, bottom_clearance_mm=bottom_clearance_mm)
    depth, most = screw_mm - clamped_mm - washer_mm, hole_mm - bottom_clearance_mm
    sum_ = f"{screw_mm:g} - {clamped_mm:g} clamped" + (f" - {washer_mm:g} washer" if washer_mm else "") + f" = {depth:.2f} mm deep"
    if depth > most + EPS:
        text = f"bottoms out: {sum_}, but only {most:.2f} mm is usable in a {hole_mm:g} mm hole"
    elif depth < min_engage_mm - EPS:
        text = f"short bite: {sum_}, needs {min_engage_mm:g} mm of thread"
    else:
        text = f"{sum_}, allowed {min_engage_mm:g} to {most:.2f}"
    ok = min_engage_mm - EPS <= depth <= most + EPS
    out = [Finding(f"FAST-{id}", "lint", "P0", ok, text, {"depth_mm": round(depth, 4), "min_mm": min_engage_mm, "max_mm": round(most, 4) if math.isfinite(most) else None})]
    if corridor_d_mm is not None:
        across = {k: v for k, v in (("head", head_d_mm), ("tool", tool_d_mm)) if v is not None}
        if not across:
            raise ValueError("corridor_d_mm needs head_d_mm or tool_d_mm to compare with")
        _need(corridor_d_mm=corridor_d_mm, access_clearance_mm=access_clearance_mm, **across)
        who = max(across, key=across.get)
        need = across[who] + access_clearance_mm
        ok = corridor_d_mm >= need - EPS
        out.append(Finding(f"FAST-{id}-ACCESS", "lint", "P0", ok, f"{who} {across[who]:g} mm + {access_clearance_mm:g} mm clearance "
                           f"{'passes' if ok else 'does not pass'} a {corridor_d_mm:g} mm corridor", {"needs_mm": round(need, 4), "corridor_mm": corridor_d_mm}))
    elif head_d_mm is not None or tool_d_mm is not None:
        raise ValueError("head_d_mm and tool_d_mm are only checked together with corridor_d_mm")
    return out


# =============================================================================
# 1D tolerance stacks
# =============================================================================
def check_tolerance(id: str, contributors: Iterable[tuple[str, float, float, int]], target_mm: Sequence[float], *, mode: str = "worst-case",
                    k: float = 1.0, severity: str = "P0") -> Finding:
    """contributors: (name, nominal_mm, tol_mm, sign). Worst case is nom +/- sum(|tol|), RSS is nom +/- k * sqrt(sum(tol^2)).

    k scales the RSS band only. The band of the chosen mode must lie inside target_mm = [min, max].
    """
    rows = list(contributors)
    if not rows:
        raise ValueError("no contributors")
    if mode not in ("worst-case", "rss"):
        raise ValueError(f"mode must be worst-case or rss, got {mode!r}")
    if severity not in SEVERITIES:
        raise ValueError(f"severity must be one of {SEVERITIES}, got {severity!r}")
    if len(target_mm) != 2 or not all(is_number(t) for t in target_mm) or target_mm[0] > target_mm[1]:
        raise ValueError(f"target_mm must be [min, max], got {target_mm!r}")
    if not is_number(k) or k <= 0:
        raise ValueError(f"k must be positive, got {k!r}")
    for name, nominal, tol, sign in rows:
        if sign not in (1, -1) or not all(is_number(v) and math.isfinite(v) for v in (nominal, tol)):
            raise ValueError(f"{name}: nominal and tolerance must be finite numbers and sign 1 or -1")
    nom = math.fsum(s * n for _, n, _, s in rows)
    wc = math.fsum(abs(t) for _, _, t, _ in rows)
    rss = k * math.sqrt(math.fsum(t * t for _, _, t, _ in rows))
    low, high = target_mm
    fits = {"worst-case": low - EPS <= nom - wc and nom + wc <= high + EPS, "rss": low - EPS <= nom - rss and nom + rss <= high + EPS}
    biggest = max(rows, key=lambda r: abs(r[2]))
    text = (f"nominal {nom:.3f}, worst case {nom - wc:.3f} to {nom + wc:.3f}, RSS {nom - rss:.3f} to {nom + rss:.3f}, "
            f"{'inside' if fits[mode] else 'OUTSIDE'} {low:g} to {high:g} mm ({mode})")
    if not fits[mode]:
        text += f"; largest contributor {biggest[0]} +/-{abs(biggest[2]):g}"
    elif not fits["worst-case"]:
        text += "; the worst case is outside"
    return Finding(f"TOL-{id}", "lint", severity, fits[mode], text,
                   {"nominal_mm": nom, "worst_case_mm": [nom - wc, nom + wc], "rss_mm": [nom - rss, nom + rss], "k": k, "target_mm": [low, high], "mode": mode,
                    "contributors": [{"name": n, "nominal_mm": v, "tol_mm": abs(t), "sign": s} for n, v, t, s in rows]})


# =============================================================================
# Wiring
# =============================================================================
def check_wire(id: str, *, load_a: float, fuse_a: float, wire_rated_a: float, length_m: float | None = None, ohm_per_m: float | None = None,
               max_vdrop_v: float | None = None) -> list[Finding]:
    """The fuse carries the load and blows before the wire overheats: load < fuse <= wire. Optional drop over both conductors."""
    _need(load_a=load_a, fuse_a=fuse_a, wire_rated_a=wire_rated_a)
    why = [t for bad, t in ((load_a >= fuse_a, "the fuse blows in normal use"), (fuse_a > wire_rated_a, "the wire burns before the fuse blows")) if bad]
    out = [Finding(f"ELEC-{id}", "lint", "P0", not why, f"load {load_a:g} A < fuse {fuse_a:g} A <= wire {wire_rated_a:g} A" + (": " + ", ".join(why) if why else ""),
                   {"load_a": load_a, "fuse_a": fuse_a, "wire_rated_a": wire_rated_a})]
    drop = {"length_m": length_m, "ohm_per_m": ohm_per_m, "max_vdrop_v": max_vdrop_v}
    if any(v is not None for v in drop.values()):
        _need(**drop)
        v = 2 * length_m * load_a * ohm_per_m
        out.append(Finding(f"ELEC-{id}-VDROP", "lint", "P0", v <= max_vdrop_v + EPS,
                           f"2 x {length_m:g} m x {load_a:g} A x {ohm_per_m:g} ohm/m = {v:.3f} V, limit {max_vdrop_v:g} V", {"vdrop_v": v, "limit_v": max_vdrop_v}))
    return out


def check_rail(id: str, loads: Sequence[tuple[str, float]], supply_rated_a: float, derate: float = 0.8) -> Finding:
    """sum(loads) <= supply_rated * derate. 0.8 is the usual limit for a supply that runs continuously."""
    if not loads:
        raise ValueError("no loads")
    _need(supply_rated_a=supply_rated_a, **{f"load {n}": a for n, a in loads})
    if not is_number(derate) or not 0 < derate <= 1:
        raise ValueError(f"derate must be above 0 and at most 1, got {derate!r}")
    total, limit = math.fsum(a for _, a in loads), supply_rated_a * derate
    return Finding(f"ELEC-{id}", "lint", "P0", total <= limit + EPS, f"{total:.2f} A of loads, limit {supply_rated_a:g} A x {derate:g} = {limit:.2f} A",
                   {"total_a": total, "limit_a": limit, "loads": dict(loads)})


# =============================================================================
# BOM against CAD
# =============================================================================
def check_bom(bom_qty: dict[str, float], cad_qty: dict[str, int], non_cad: Iterable[str] = ()) -> list[Finding]:
    """bom_qty >= cad_qty > 0 for every item. non_cad: BOM items that are not modelled on purpose, such as wire or grease."""
    non_cad = set(non_cad)
    out = []
    for item in sorted(bom_qty.keys() | cad_qty.keys() | non_cad):
        cad, bom = cad_qty.get(item, 0), bom_qty.get(item, 0)
        severity, ok, text = "P0", True, f"BOM {bom:g}, CAD {cad}"
        if item in non_cad:
            ok = bom > 0 and not cad
            text += ", declared as not modelled" if ok else ": listed in non_cad, but " + ("it is in the CAD" if cad else "it is not on the BOM")
        elif not cad:
            severity, ok, text = "P1", False, text + ": orphan, bought but not in the CAD"
        elif not bom:
            ok, text = False, text + ": in the CAD but nobody buys or makes it"
        elif bom < cad:
            ok, text = False, text + f": {cad - bom:g} short"
        out.append(Finding(f"BOM-{item}", "bom", severity, ok, text, {"bom": bom, "cad": cad}))
    return out


def read_bom(path: Path) -> dict[str, float]:
    """{item: qty} from a CSV with the columns item and qty, or from JSON: {item: qty} or a list of {"item", "qty"}."""
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = [{"item": k, "qty": v} for k, v in data.items()] if isinstance(data, dict) else data
    else:
        with path.open(newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    out: dict[str, float] = {}
    for n, row in enumerate(rows, 1):
        item = str(row.get("item") or "").strip()
        try:
            qty = float(row["qty"])
        except (KeyError, TypeError, ValueError):
            qty = math.nan
        if not item or not (0 < qty < math.inf):
            raise ValueError(f"{path.name}, entry {n}: needs item and a qty above 0, got item {item!r}, qty {row.get('qty')!r}")
        out[item] = out.get(item, 0) + qty
    if not out:
        raise ValueError(f"{path.name} lists nothing")
    return out


def count_items(parts: Iterable[tuple[str, dict]], patterns: dict[str, str] | None = None) -> dict[str, int]:
    """[(CAD part name, metadata)] -> {BOM item: count}. The item is metadata["bom"], else the [bom.map] pattern that matches
    the whole name, else the name itself."""
    rules = [(item, re.compile(p)) for item, p in (patterns or {}).items()]
    out: dict[str, int] = {}
    for name, meta in parts:
        item = meta.get("bom") or next((i for i, p in rules if p.fullmatch(name)), name)
        out[item] = out.get(item, 0) + 1
    return out


# =============================================================================
# From the contract
# =============================================================================
def _contributor(c: Contract, row: dict) -> tuple[str, float, float, int]:
    ref = row.get("spec")
    name = row.get("name") or ref or "?"
    if (ref is None) == ("nominal_mm" not in row):
        raise ContractError(f"{name}: needs either spec or nominal_mm")
    dim = c.lookup(ref) if ref else None
    tol = row.get("tol_mm", dim.tol_mm if dim else None)
    if tol is None:
        raise ContractError(f"{name}: no tolerance given" + (f", and {ref} has no tol_mm" if ref else "") + ". Unknown is not zero")
    return name, c.num(ref or row["nominal_mm"], name), c.num(tol, f"{name} tol_mm"), row.get("sign", 1)


# keys only the second finding of an entry reads; load_a belongs to both
EXTRA = {"-ACCESS": {"head_d_mm", "tool_d_mm", "corridor_d_mm", "access_clearance_mm"}, "-VDROP": {"load_a", "length_m", "ohm_per_m", "max_vdrop_v"}}


def _inputs(row: dict, finding: Finding) -> dict:
    """The part of a lint entry this finding was computed from."""
    for suffix, keys in EXTRA.items():
        if finding.id.endswith(f"-{row['id']}{suffix}"):
            return {k: v for k, v in row.items() if k in keys}
    return {k: v for k, v in row.items() if k == "load_a" or not any(k in keys for keys in EXTRA.values())}


def _open_refs(c: Contract, row) -> list[str]:
    """References in a lint entry that still wait for a measurement."""
    if isinstance(row, dict):
        return [r for v in row.values() for r in _open_refs(c, v)]
    if isinstance(row, list):
        return [r for v in row for r in _open_refs(c, v)]
    return [row] if isinstance(row, str) and row in {h["id"] for h in c.hold_points()} else []


def run_lint(c: Contract) -> list[Finding]:
    """Every [[fastener]], [[tolerance]], [[wire]] and [[rail]]. An entry that cannot be evaluated is a P0."""
    def fastener(r):
        return check_fastener(r["id"], **{k: c.num(v, k) for k, v in r.items() if k not in ("id", "note")})

    def tolerance(r):
        target = [c.num(t, "target_mm") for t in r["target_mm"]]
        return [check_tolerance(r["id"], [_contributor(c, x) for x in r["contributors"]], target, **{k: r[k] for k in ("mode", "k", "severity") if k in r})]

    def wire(r):
        return check_wire(r["id"], **{k: c.num(v, k) for k, v in r.items() if k not in ("id", "note")})

    def rail(r):
        loads = [(x["name"], c.num(x["a"], x["name"])) if isinstance(x, dict) else (f"load {i + 1}", c.num(x)) for i, x in enumerate(r["loads"])]
        return [check_rail(r["id"], loads, c.num(r["supply_rated_a"], "supply_rated_a"), **({"derate": c.num(r["derate"], "derate")} if "derate" in r else {}))]

    out: list[Finding] = []
    for kind, prefix, rule in (("fastener", "FAST", fastener), ("tolerance", "TOL", tolerance), ("wire", "ELEC", wire), ("rail", "ELEC", rail)):
        for row in c.rows(kind):
            try:
                found = rule(row)
            except KeyError as e:
                found = [broken(f"{prefix}-{row['id']}", "lint", f"[[{kind}]] is missing {e}")]
            except (ContractError, ValueError, TypeError) as e:
                found = [broken(f"{prefix}-{row['id']}", "lint", str(e))]
            for f in found:
                waits = sorted(set(_open_refs(c, _inputs(row, f))))
                if waits:                                           # correct only if the calipers agree
                    f = Finding(f.id, f.gate, f.severity, f.ok, f"{f.evidence} [unmeasured: {', '.join(waits)}]", {**f.detail, "unmeasured": waits})
                out.append(f)
    return out
