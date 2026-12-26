"""Named machine profiles. Data only: the engines take a profile as an argument and know no machine by name."""

from __future__ import annotations

from ._fdm import FdmProfile

FDM = {
    "generic_256": FdmProfile(),
    "generic_256_keepout": FdmProfile(name="FDM 256 with blocked corner", build_volume=(256.0, 256.0, 256.0), keepout=(18.0, 28.0)),
}
