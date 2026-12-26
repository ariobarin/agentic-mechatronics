"""The one record every check returns."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

SEVERITIES = ("P0", "P1")               # P0 blocks a release, P1 is reported


@dataclass(frozen=True)
class Finding:
    id: str                             # stable, for example FAST-motor_mount
    gate: str
    severity: str                       # what it costs if ok is False
    ok: bool
    evidence: str                       # the numbers, in one line
    detail: dict = field(default_factory=dict)      # the same numbers for a program

    def as_dict(self) -> dict:
        return asdict(self)


def broken(id: str, gate: str, why: str) -> Finding:
    """A check that could not run. Always a P0: it must never read as a pass."""
    return Finding(id, gate, "P0", False, why, {"error": True})
