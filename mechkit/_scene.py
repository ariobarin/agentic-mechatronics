"""Shared by the inspection sheets and the assembly film: shapes as VTK meshes, and a font."""

from __future__ import annotations

import numpy as np
from PIL import ImageFont


def font(size: float, bold: bool = False):
    for f in (("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(f, round(size))
        except OSError:
            pass
    return ImageFont.load_default(size=round(size))


def mesh(shapes, tol: float):
    """(one vtkPolyData of all shapes, lowest corner, highest corner). Faces share their points, so a solid gives a closed mesh."""
    import vtk
    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
    v, f, n = [], [], 0
    for s in shapes:
        a, b = s.tessellate(tol, 0.25)
        if b:
            v.append(np.array([p.toTuple() for p in a]))
            f.append(np.array(b, np.int64) + n)
            n += len(a)
    if not v:
        raise ValueError("nothing to draw")
    v, f = np.vstack(v), np.vstack(f)
    pts, cells = vtk.vtkPoints(), vtk.vtkCellArray()
    pts.SetDataTypeToDouble()
    pts.SetData(numpy_to_vtk(v, deep=True))
    cells.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.c_[np.full(len(f), 3), f].ravel(), deep=True))
    raw = vtk.vtkPolyData()
    raw.SetPoints(pts)
    raw.SetPolys(cells)
    clean = vtk.vtkCleanPolyData()
    clean.SetInputData(raw)
    clean.ToleranceIsAbsoluteOn()
    clean.SetAbsoluteTolerance(1e-4)
    clean.Update()
    return clean.GetOutput(), v.min(0), v.max(0)


def poly(shapes, tol: float):
    """(surface with split normals, feature edges, lowest corner, highest corner) of several shapes together."""
    import vtk
    data, lo, hi = mesh(shapes, tol)
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(data)
    normals.SetFeatureAngle(30.0)
    normals.SplittingOn()
    normals.ConsistencyOff()
    normals.Update()
    edges = vtk.vtkFeatureEdges()
    edges.SetInputData(data)
    edges.SetFeatureAngle(30.0)
    edges.BoundaryEdgesOff()
    edges.NonManifoldEdgesOff()
    edges.ManifoldEdgesOff()
    edges.ColoringOff()
    edges.Update()
    return normals.GetOutput(), edges.GetOutput(), lo, hi
