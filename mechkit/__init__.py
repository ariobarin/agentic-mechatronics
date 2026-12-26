"""mechkit: gate runner and design contract toolchain for parametric CAD assemblies.

    contract, lint     mechkit.toml + specs.json, fasteners, tolerance stacks, wiring, BOM     standard library only
    verify, dfm_fdm    insertion paths, build order, multi-pose clashes, FDM makeability       needs mechkit[cad]
    step_tree          nested STEP AP214 with colors, read back and compared; mate catalog     needs mechkit[cad]
    inspect, video     inspection sheets; optional assembly film (ffmpeg)                      needs mechkit[cad]

Names are loaded on first use, so importing mechkit never imports the CAD kernel.
"""

from importlib import import_module

__version__ = "0.2.0"

_API = {
    "findings": ("Finding",),
    "contract": ("Contract", "ContractError", "load_contract"),
    "lint": ("check_fastener", "check_tolerance", "check_wire", "check_rail", "check_bom"),
    "profiles": ("FdmProfile",),
    "verify": ("parallel_dfm_check", "check_insertion_path", "check_build_sequence", "parallel_pose_clash_check", "common_volume"),
    "step_tree": ("export_hierarchical_step", "verify_step_tree", "read_step_tree"),
    "inspect": ("render_inspection",),
    "video": ("render_piece_by_piece_video", "make_contact_sheet"),
}
_WHERE = {name: mod for mod, names in _API.items() for name in names}
__all__ = sorted(_WHERE)


def __getattr__(name: str):
    if name in _WHERE:
        return getattr(import_module(f".{_WHERE[name]}", __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
