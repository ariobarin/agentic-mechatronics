"""Layer 0: the design contract. mechkit.toml holds what you decide, specs.json what you buy.

    c = load_contract("examples/geared_actuator")
    c.value("params.floor_mm")                  a decision, from [params]
    c.value("bearing_608.od_mm")                a vendor dimension, from specs.json
    c.hold_points()                             every dimension somebody still has to measure

CAD code and lint rules read the same references, so a number exists once. Standard library only.
"""

from __future__ import annotations

import json
import math
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from .findings import Finding, broken

CONFIG = "mechkit.toml"
STATUSES = ("datasheet", "measured", "measure-before-print")
PART_TEXT = {"mpn", "vendor", "description", "note", "url"}         # plain text keys of a part, not dimensions

# Every key mechkit reads. Anything else is an error, because a misspelled table would be a check that silently never runs.
KEYS: dict[str, set[str]] = {
    "project": {"name", "specs", "out"},
    "assembly": {"module", "groups", "steps", "mates"},
    "freshness": {"sources", "artifacts", "slack_s", "rebuild"},
    "fastener": {"id", "note", "screw_mm", "clamped_mm", "washer_mm", "hole_mm", "min_engage_mm", "bottom_clearance_mm",
                 "head_d_mm", "tool_d_mm", "corridor_d_mm", "access_clearance_mm"},
    "tolerance": {"id", "note", "target_mm", "mode", "k", "severity", "contributors"},
    "wire": {"id", "note", "load_a", "fuse_a", "wire_rated_a", "length_m", "ohm_per_m", "max_vdrop_v"},
    "rail": {"id", "note", "loads", "supply_rated_a", "derate"},
    "bom": {"file", "cad", "map", "non_cad"},
    "dfm": {"stl", "profile", "load_reviews"},
    "clashes": {"builder", "placer", "intended", "tol_mm3", "pose"},
    "inspect": {"section_x", "section_y", "section_z", "cell_px"},
    "video": {"title", "subtitle", "resolution", "fps", "step_seconds", "camera"},
    "release": {"not_verified"},
}
NESTED: dict[tuple[str, str], set[str]] = {
    ("tolerance", "contributors"): {"name", "spec", "nominal_mm", "tol_mm", "sign"},
    ("rail", "loads"): {"name", "a"},
    ("clashes", "pose"): {"tag", "args", "expect_clash"},
    ("assembly", "steps"): {"step_num", "part_label", "parts", "insertion_vector", "via", "moves", "path_check", "skip_reason",
                            "allow_overlap_mm3", "qty", "callout", "seconds"},
}
LISTS = ("fastener", "tolerance", "wire", "rail")


class ContractError(ValueError):
    """The contract cannot be read or a reference in it leads nowhere."""


@dataclass(frozen=True)
class Dim:
    ref: str
    value: Any
    tol_mm: float | None = None
    status: str = "decided"
    source: str = CONFIG
    note: str = ""


def is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(x)


def _no_duplicates(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        names = [k for k, _ in pairs]
        raise ValueError(f"repeated key {sorted({k for k in names if names.count(k) > 1})}")
    return out


class Contract:
    def __init__(self, root: Path, data: dict, specs: dict):
        self.root, self.data, self.specs = root, data, specs
        self.name = str(self.section("project").get("name") or root.name)

    def section(self, key: str) -> dict:
        return self.data.get(key, {})

    def rows(self, key: str) -> list[dict]:
        return self.data.get(key, [])

    def path(self, relative: str | Path) -> Path:
        return self.root / relative

    @property
    def out(self) -> Path:
        return self.path(self.section("project").get("out", "out"))

    # --- references
    def dims(self) -> Iterator[tuple[str, Any]]:
        """(reference, raw entry) of every dimension in specs.json, valid or not."""
        for part, entry in self.specs.items():
            if not isinstance(entry, dict) or "value" in entry:
                yield part, entry
                continue
            for key, dim in entry.items():
                if key not in PART_TEXT:
                    yield f"{part}.{key}", dim

    def lookup(self, ref: str) -> Dim:
        head, _, key = ref.partition(".")
        if head == "params":
            params = self.section("params")
            if key not in params:
                raise ContractError(f"no {ref!r} in {CONFIG}")
            p = params[key]
            return Dim(ref, p.get("value"), p.get("tol_mm")) if isinstance(p, dict) else Dim(ref, p)
        for name, entry in self.dims():
            if name == ref:
                if not isinstance(entry, dict) or "value" not in entry:
                    raise ContractError(f"{ref} in specs.json has no value")
                return Dim(ref, entry["value"], entry.get("tol_mm"), str(entry.get("status")), str(entry.get("source")), str(entry.get("note", "")))
        raise ContractError(f"no {ref!r} in specs.json")

    def value(self, ref: str) -> Any:
        return self.lookup(ref).value

    def num(self, x: Any, what: str = "value") -> float:
        """A number, or a reference to one. inf is allowed (a through hole has no bottom), nan is not."""
        got = self.value(x) if isinstance(x, str) else x
        if not is_number(got):
            raise ContractError(f"{what} is {got!r}, not a number")
        return float(got)

    # --- the contract gate
    def hold_points(self) -> list[dict]:
        out = []
        for ref, entry in self.dims():
            if isinstance(entry, dict) and entry.get("status") == "measure-before-print":
                part = self.specs.get(ref.partition(".")[0], {})
                out.append({"id": ref, "value": entry.get("value"), "source": entry.get("source", ""), "note": entry.get("note", ""), "mpn": part.get("mpn", "")})
        return out

    def check(self) -> list[Finding]:
        return [*self._check_specs(), *self._check_params(), *self._check_freshness()]

    def _check_specs(self) -> Iterator[Finding]:
        for ref, d in self.dims():
            if not isinstance(d, dict):
                yield broken(f"SPEC-{ref}", "contract", f"{d!r} needs value, source and status, so nobody can tell where it came from")
                continue
            why = []
            if not (isinstance(d.get("value"), str) and d["value"]) and not (is_number(d.get("value")) and math.isfinite(d["value"])):
                why.append(f"value is {d.get('value')!r}")
            if not str(d.get("source") or "").strip():
                why.append("no source")
            if d.get("status") not in STATUSES:
                why.append(f"status is {d.get('status')!r}, must be one of {', '.join(STATUSES)}")
            if "tol_mm" in d and not (is_number(d["tol_mm"]) and 0 <= d["tol_mm"] < math.inf):
                why.append(f"tol_mm is {d['tol_mm']!r}")
            unknown = sorted(set(d) - {"value", "tol_mm", "source", "status", "note"})
            if unknown:
                why.append(f"unknown {unknown}")
            yield Finding(f"SPEC-{ref}", "contract", "P0", not why, "; ".join(why) or f"{d['value']} ({d['status']}: {d['source']})")

    def _check_params(self) -> Iterator[Finding]:
        for key, p in self.section("params").items():
            v, t = (p.get("value"), p.get("tol_mm", 0)) if isinstance(p, dict) else (p, 0)
            if v is None or isinstance(v, (dict, list)) or (isinstance(v, float) and not math.isfinite(v)) or not (is_number(t) and 0 <= t < math.inf) \
                    or (isinstance(p, dict) and set(p) - {"value", "tol_mm", "note"}):
                yield broken(f"PARAM-{key}", "contract", f"{p!r} is not a value or {{ value, tol_mm, note }}")

    def _check_freshness(self) -> Iterator[Finding]:
        """An artifact older than any of its sources is evidence about a design that no longer exists."""
        f = self.section("freshness")
        if not f:
            return
        slack = f.get("slack_s", 2.0)                               # a fresh git checkout writes sources and artifacts in any order
        if not f.get("sources") or not f.get("artifacts") or not is_number(slack):
            yield broken("FRESH-config", "contract", "[freshness] needs sources and artifacts")
            return
        found: dict[str, list[Path]] = {}
        for kind in ("sources", "artifacts"):
            for pattern in f[kind]:
                hits = sorted(p for p in self.root.glob(pattern) if p.is_file())
                found.setdefault(kind, []).extend(hits)
                if not hits:
                    yield Finding(f"FRESH-{pattern}", "contract", "P0", False, f"missing {kind[:-1]}: nothing matches {pattern}" + self._rebuild(f))
        if not found["sources"]:
            return
        newest = max(found["sources"], key=lambda p: p.stat().st_mtime)
        for p in dict.fromkeys(found["artifacts"]):
            late = newest.stat().st_mtime - p.stat().st_mtime
            ok, name = late <= slack, p.relative_to(self.root).as_posix()
            text = f"exported {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(p.stat().st_mtime))}"
            yield Finding(f"FRESH-{name}", "contract", "P0", ok, text if ok else f"stale: {newest.relative_to(self.root).as_posix()} is {_ago(late)} newer" + self._rebuild(f),
                          {"behind_s": round(late, 1), "newest_source": newest.relative_to(self.root).as_posix()})

    @staticmethod
    def _rebuild(f: dict) -> str:
        return f" (rebuild: {f['rebuild']})" if f.get("rebuild") else ""


def _ago(s: float) -> str:
    return f"{s:.0f} s" if s < 120 else f"{s / 60:.0f} min" if s < 7200 else f"{s / 3600:.0f} h" if s < 172800 else f"{s / 86400:.0f} days"


def _check_keys(data: dict) -> None:
    def unknown(where: str, table: Any, allowed: set[str]) -> None:
        if not isinstance(table, dict):
            raise ContractError(f"{CONFIG}: {where} must be a table")
        extra = sorted(set(table) - allowed)
        if extra:
            raise ContractError(f"{CONFIG}: {where} has unknown {extra}, known: {sorted(allowed)}")

    unknown("the file", data, {*KEYS, "params"})
    for key, value in data.items():
        if key == "params":
            if not isinstance(value, dict):
                raise ContractError(f"{CONFIG}: params must be a table")
            continue
        if isinstance(value, list) != (key in LISTS):
            raise ContractError(f"{CONFIG}: write {f'[[{key}]]' if key in LISTS else f'[{key}]'}")
        for row in value if key in LISTS else [value]:
            unknown(key, row, KEYS[key])
            for (table, sub), allowed in NESTED.items():
                if table != key or not isinstance(row.get(sub), list):
                    continue
                for item in row[sub]:
                    if isinstance(item, dict):
                        unknown(f"{key}.{sub}", item, allowed)
                    elif (table, sub) != ("rail", "loads"):         # a load may be a bare number
                        raise ContractError(f"{CONFIG}: {key}.{sub} must hold tables, got {item!r}")
    for key in LISTS:
        ids = [r.get("id") for r in data.get(key, [])]
        if None in ids or "" in ids:
            raise ContractError(f"{CONFIG}: every [[{key}]] needs an id")
        if len(set(ids)) != len(ids):
            raise ContractError(f"{CONFIG}: [[{key}]] ids must be unique, repeated: {sorted({i for i in ids if ids.count(i) > 1})}")


def load_contract(project: str | Path = ".") -> Contract:
    """Read and validate mechkit.toml and specs.json. project is the folder, or the path of the toml file."""
    p = Path(project).resolve()
    file = p if p.suffix == ".toml" else p / CONFIG
    if not file.is_file():
        raise ContractError(f"no {CONFIG} in {file.parent}")
    try:
        data = tomllib.loads(file.read_text(encoding="utf-8-sig"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ContractError(f"{file.name}: {e}") from e
    _check_keys(data)
    named = data.get("project", {}).get("specs")
    spec_file = file.parent / (named or "specs.json")
    specs: Any = {}
    if spec_file.is_file():
        try:
            specs = json.loads(spec_file.read_text(encoding="utf-8-sig"), object_pairs_hook=_no_duplicates)
        except ValueError as e:
            raise ContractError(f"{spec_file.name}: {e}") from e
        if not isinstance(specs, dict):
            raise ContractError(f"{spec_file.name}: must hold one object with a part per key")
        if "params" in specs:
            raise ContractError(f"{spec_file.name}: 'params' is reserved for the [params] table of {CONFIG}")
    elif named:
        raise ContractError(f"no {spec_file.name} in {file.parent}")
    return Contract(file.parent, data, specs)
