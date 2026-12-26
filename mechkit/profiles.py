"""FDM machine profiles. Data only, so this module imports nothing but the standard library."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace


@dataclass(frozen=True)
class FdmProfile:
    """Machine envelope, process settings and verdict limits. Lengths in mm, areas in mm2, stresses in MPa."""
    name: str = "FDM 256"
    build_volume: tuple[float, float, float] = (256.0, 256.0, 256.0)
    keepout: tuple[float, float] | None = None      # x, y size of a blocked plate corner at the origin
    brim: float = 5.0
    layer: float = 0.20
    contact_z: float = 0.15
    overhang_z: float = 0.40
    overhang_deg: float = 45.0
    overhang_tol: float = 5e-3                      # on the cosine: cones drawn at exactly the limit tessellate shallower
    thin: float = 1.6                               # walls thinner than this are reported
    thin_hard: float = 0.8                          # below this there is no real wall
    skin: float = 0.8
    skin_warn: float = 20.0
    island_fail: float = 0.5
    cant_fail_reach: float = 3.0
    cant_fail_area: float = 10.0
    cant_warn_reach: float = 1.0
    cant_warn_area: float = 1.5
    patch_warn: float = 150.0
    ledge: float = 2.0
    bridge_fail: float = 25.0
    bridge_warn: float = 10.0
    bridge_min_area: float = 3.0
    hole_max: float = 26.0
    contact_warn: float = 0.25
    slender_warn: float = 5.0
    strength_z: float = 20.0                        # short term, across layers
    creep: float = 10.0
    kt: float = 2.5
    fos_peak: float = 3.0
    fos_creep: float = 1.38

    def as_dict(self) -> dict:
        return asdict(self)


FDM = {
    "generic_256": FdmProfile(),
    "generic_256_keepout": FdmProfile(name="FDM 256 with blocked corner", keepout=(18.0, 28.0)),
}


def profile_from_config(table: dict | None) -> FdmProfile:
    """[dfm.profile] of mechkit.toml: `base` names an entry of FDM, every other key replaces one field of it."""
    table = dict(table or {})
    base = table.pop("base", "generic_256")
    if base not in FDM:
        raise ValueError(f"dfm.profile: no base profile {base!r}, known: {sorted(FDM)}")
    known = {f.name for f in fields(FdmProfile)}
    unknown = sorted(set(table) - known)
    if unknown:
        raise ValueError(f"dfm.profile: unknown {unknown}, known: {sorted(known)}")
    for key, value in table.items():
        if key == "name":
            continue
        size = {"build_volume": 3, "keepout": 2}.get(key)
        values = value if size and isinstance(value, list) else [value]
        if len(values) != (size or 1) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not v >= 0 for v in values):
            raise ValueError(f"dfm.profile.{key}: {value!r} is not {f'a list of {size} numbers' if size else 'a number'} >= 0")
        table[key] = tuple(float(v) for v in values) if size else float(value)
    return replace(FDM[base], **table)
