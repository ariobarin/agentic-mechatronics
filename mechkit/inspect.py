"""Headless inspection sheets of an assembly, made for a reviewer who can only look: a vision model or a person.

    ortho_6view.png                front, back, left, right, top, bottom and iso in one scale, with a legend
    exploded.png                   parts moved out along their insertion vectors, each one named
    section_x.png, _y, _z          cut at a plane, cut faces in the full color of the part, outlined in red

VTK off screen and Pillow. No window, no ffmpeg.
"""

from __future__ import annotations

import math
import os
import sys
import time
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image, ImageDraw

from ._scene import font, mesh, poly

PAPER, INK, SOFT, RULE = (255, 255, 255), (24, 30, 38), (104, 114, 128), (206, 212, 220)
CUT = (0.86, 0.22, 0.18)                # outline of a cut face
# name -> (direction from the model to the camera, up)
VIEWS = {"FRONT": ((0, -1, 0), (0, 0, 1)), "BACK": ((0, 1, 0), (0, 0, 1)), "LEFT": ((-1, 0, 0), (0, 0, 1)), "RIGHT": ((1, 0, 0), (0, 0, 1)),
         "TOP": ((0, 0, 1), (0, 1, 0)), "BOTTOM": ((0, 0, -1), (0, 1, 0)), "ISO": ((0.62, -0.72, 0.52), (0, 0, 1))}
LOOKS_ALONG = {"FRONT": "+Y", "BACK": "-Y", "LEFT": "+X", "RIGHT": "-X", "TOP": "-Z", "BOTTOM": "+Z"}


class _Stage:
    """One off-screen window for all pictures, because opening one is slow. Parallel projection, lights that follow the camera."""

    def __init__(self):
        if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
            os.environ.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
        import vtk
        self.vtk, self.w, self.h = vtk, 0, 0
        self.ren = vtk.vtkRenderer()
        self.ren.SetBackground(1, 1, 1)
        self.ren.AutomaticLightCreationOff()
        for pos, power in (((-0.5, 0.8, 1.2), 0.72), ((1.2, 0.2, 0.8), 0.30), ((0, 0, 1), 0.30)):
            lamp = vtk.vtkLight()
            lamp.SetLightTypeToCameraLight()
            lamp.SetPosition(*pos)
            lamp.SetFocalPoint(0, 0, 0)
            lamp.SetIntensity(power)
            self.ren.AddLight(lamp)
        self.win = vtk.vtkRenderWindow()
        self.win.SetOffScreenRendering(1)
        self.win.SetMultiSamples(8)
        self.win.AddRenderer(self.ren)
        self.ren.GetActiveCamera().ParallelProjectionOn()

    def add(self, data, color, *, line: float = 0.0, offset=(0, 0, 0)):
        mapper = self.vtk.vtkPolyDataMapper()
        mapper.SetInputData(data)
        mapper.ScalarVisibilityOff()
        actor = self.vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.SetPosition(*offset)
        p = actor.GetProperty()
        p.SetColor(*color)
        if line:
            p.SetLineWidth(line)
            p.LightingOff()
            mapper.SetResolveCoincidentTopologyToPolygonOffset()
        else:
            p.SetInterpolationToPhong()
            p.SetAmbient(0.30)
            p.SetDiffuse(0.72)
            p.SetSpecular(0.12)
            p.SetSpecularPower(24)
        self.ren.AddActor(actor)
        return actor

    def solid(self, polys, rgb, offset=(0, 0, 0)) -> None:
        dark = sum(rgb) / 3 < 0.3
        self.add(polys[0], rgb, offset=offset)
        self.add(polys[1], [min(1, c + 0.25) for c in rgb] if dark else [c * 0.35 for c in rgb], line=1.4, offset=offset)

    def start(self, width: int, height: int) -> None:
        """An empty scene of this size."""
        self.ren.RemoveAllViewProps()
        self.w, self.h = width, height
        self.win.SetSize(width, height)

    def look(self, direction, up, corners: np.ndarray, fill: float = 0.86, scale: float | None = None) -> float:
        """Fit the points `corners` (n, 3) into the picture. Returns the parallel scale (half the height in mm)."""
        d = np.array(direction, float) / np.linalg.norm(direction)
        right = np.cross(up, d)
        right = right / np.linalg.norm(right)
        true_up = np.cross(d, right)
        x, y = corners @ right, corners @ true_up
        need = max(np.ptp(y) / 2, np.ptp(x) / 2 * self.h / self.w) / fill
        mid = right * (x.max() + x.min()) / 2 + true_up * (y.max() + y.min()) / 2 + d * float((corners @ d).mean())
        cam = self.ren.GetActiveCamera()
        cam.SetFocalPoint(*mid)
        cam.SetPosition(*(mid + d * 10 * max(need, 1.0)))
        cam.SetViewUp(*true_up)
        cam.SetParallelScale(scale or need)
        self.ren.ResetCameraClippingRange()
        return scale or need

    def shot(self) -> Image.Image:
        from vtkmodules.util.numpy_support import vtk_to_numpy
        self.win.Render()
        grab = self.vtk.vtkWindowToImageFilter()
        grab.SetInput(self.win)
        grab.SetInputBufferTypeToRGB()
        grab.ReadFrontBufferOff()
        grab.Update()
        return Image.fromarray(vtk_to_numpy(grab.GetOutput().GetPointData().GetScalars()).reshape(self.h, self.w, 3)[::-1].copy())

    def pixel(self, point) -> tuple[float, float]:
        self.ren.SetWorldPoint(*point, 1.0)
        self.ren.WorldToDisplay()
        x, y, _ = self.ren.GetDisplayPoint()
        return x, self.h - y

    def close(self) -> None:
        self.win.Finalize()


def _corners(lo, hi) -> np.ndarray:
    return np.array([[(lo, hi)[i][0], (lo, hi)[j][1], (lo, hi)[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)], float)


def _scale_bar(d: ImageDraw.ImageDraw, x: float, y: float, px_per_mm: float, width: float) -> None:
    size = max((s for s in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000) if s * px_per_mm <= width * 0.25), default=1)
    w = size * px_per_mm
    d.line((x, y, x + w, y), fill=INK, width=3)
    for e in (x, x + w):
        d.line((e, y - 5, e, y + 5), fill=INK, width=3)
    d.text((x + w + 10, y), f"{size} mm", font=font(18), fill=INK, anchor="lm")


# =============================================================================
# The pictures
# =============================================================================
def _ortho(stage: _Stage, items: list, lo, hi, title: str, cell: int) -> Image.Image:
    """4 x 2 cells: six orthographic views in one common scale, iso, and the legend."""
    w, h, head = cell, round(cell * 0.86), 64
    sheet = Image.new("RGB", (4 * w, 2 * h + head), PAPER)
    d = ImageDraw.Draw(sheet)
    d.text((24, head / 2), title, font=font(30, True), fill=INK, anchor="lm")
    size = np.subtract(hi, lo)
    d.text((4 * w - 24, head / 2), f"envelope {size[0]:.1f} x {size[1]:.1f} x {size[2]:.1f} mm (X x Y x Z)", font=font(22), fill=SOFT, anchor="rm")
    stage.start(w, h)
    for polys, rgb, _ in items:
        stage.solid(polys, rgb)
    box = _corners(lo, hi)
    six = [n for n in VIEWS if n != "ISO"]
    common = max(stage.look(*VIEWS[n], box, 0.78) for n in six)
    for i, name in enumerate(("FRONT", "RIGHT", "TOP", "ISO", "BACK", "LEFT", "BOTTOM")):
        x, y = (i % 4) * w, head + (i // 4) * h
        scale = stage.look(*VIEWS[name], box, 0.78, None if name == "ISO" else common)
        sheet.paste(stage.shot(), (x, y))
        d.text((x + 18, y + 12), name, font=font(26, True), fill=INK)
        if name in LOOKS_ALONG:
            d.text((x + 18, y + 44), f"looking {LOOKS_ALONG[name]}", font=font(17), fill=SOFT)
            if name == "FRONT":
                _scale_bar(d, x + 18, y + h - 26, h / 2 / scale, w)
    x0, y0 = 3 * w + 24, head + h + 16                              # legend: a color, the names that have it
    d.text((x0, y0), f"{sum(len(names) for *_, names in items)} parts", font=font(22, True), fill=INK)
    y, step = y0 + 38, 26
    rows: list[tuple] = []
    for _, rgb, names in items:
        stems: dict[str, int] = {}
        for n in names:
            stem = n.rstrip("0123456789").rstrip("_-") if n[-1:].isdigit() and "_" in n else n
            stems[stem] = stems.get(stem, 0) + 1
        rows += [(rgb, s if k == 1 else f"{s} x{k}") for s, k in stems.items()]
    room = int((h - 70) / step)
    for i, (rgb, text) in enumerate(rows):
        if i == room - 1 and len(rows) > room:
            d.text((x0, y), f"and {len(rows) - i} more", font=font(17), fill=SOFT)
            break
        d.rectangle((x0, y + 3, x0 + 18, y + 19), fill=tuple(round(255 * c) for c in rgb), outline=INK)
        d.text((x0 + 28, y), text, font=font(17), fill=INK)
        y += step
    for i in range(5):
        d.line((i * w, head, i * w, sheet.height), fill=RULE)
    for y in (head, head + h):
        d.line((0, y, sheet.width, y), fill=RULE)
    return sheet


def _explode(parts: dict, steps: Sequence[dict]) -> list[tuple[list[str], np.ndarray]]:
    """[(part names, offset)]: each step moves out along its insertion vector until it is clear of every earlier step in its way."""
    from .verify import _box, _frame, moves_of
    size = np.linalg.norm(np.ptp(np.array([_box(s) for s, _ in parts.values()]).reshape(-1, 3), axis=0))
    gap, placed, out = 0.06 * size, [], []
    for m in (m for s in steps for m in moves_of(s)):
        names = [n for n in m.get("names", ()) if n in parts]
        if not names:
            continue
        u = np.array(m["insertion_vector"], float)
        u /= np.linalg.norm(u)
        rot = _frame(u)
        mine = [_corners(*_box(parts[n][0])) for n in names]
        shift = 0.0
        for a in mine:
            pa = a @ rot.T
            for b in placed:
                pb = b @ rot.T
                if (np.minimum(pa.max(0), pb.max(0)) - np.maximum(pa.min(0), pb.min(0)))[:2].min() > 0:     # in line with each other
                    shift = max(shift, pb[:, 2].max() - pa[:, 2].min() + gap)
        placed += [a + u * shift for a in mine]
        out.append((names, u * shift))
    return out


def _exploded(stage: _Stage, polys: dict, parts: dict, moved: list, title: str, cell: int) -> Image.Image:
    w, h, side, head = 2 * cell, round(2.1 * cell), round(0.55 * cell), 64
    stage.start(w, h)
    points, labels = [], []
    from .verify import _box
    for names, off in moved:
        for n in names:
            stage.solid(polys[n], parts[n][1], off)
            a = _corners(*_box(parts[n][0])) + off
            points.append(a)
            labels.append((n, a.mean(0)))
    stage.look(*VIEWS["ISO"], np.concatenate(points), 0.94)
    sheet = Image.new("RGB", (w + 2 * side, h + head), PAPER)
    sheet.paste(stage.shot(), (side, head))
    d, small = ImageDraw.Draw(sheet), font(18)
    d.text((24, head / 2), f"{title}: exploded along the insertion vectors", font=font(28, True), fill=INK, anchor="lm")
    at = [(n, *stage.pixel(p)) for n, p in labels]
    order = sorted(at, key=lambda a: a[1])
    for left, half in ((True, order[:len(order) // 2]), (False, order[len(order) // 2:])):
        half = sorted(half, key=lambda a: a[2])
        pitch = min(30.0, (h - 40) / max(len(half), 1))
        ys: list[float] = []                                        # labels next to their part, pushed apart where they would overlap
        for _, _, y in half:
            ys.append(max(y, ys[-1] + pitch if ys else 20.0))
        for i in range(len(ys) - 1, -1, -1):
            ys[i] = min(ys[i], h - 20 - (len(ys) - 1 - i) * pitch)
        for (n, x, y), ly in zip(half, ys):
            lx = side - 14 if left else side + w + 14
            d.line((lx, ly + head, x + side, y + head), fill=SOFT, width=1)
            d.ellipse((x + side - 3, y + head - 3, x + side + 3, y + head + 3), fill=INK)
            d.text((lx + (-6 if left else 6), ly + head), n, font=small, fill=INK, anchor="rm" if left else "lm")
    return sheet


def _section(stage: _Stage, solids: list, lo, hi, axis: int, at: float, title: str, cell: int) -> Image.Image:
    """The half behind the plane, seen from the side that was taken away. solids: [(triangles, rgb)], closed meshes."""
    import vtk
    w, h, head = 2 * cell, round(1.5 * cell), 64
    # keep the side the usual drawing view looks into: from +X, from -Y, from +Z
    toward = np.eye(3)[axis] * (-1 if axis == 1 else 1)
    origin = np.eye(3)[axis] * at
    plane = vtk.vtkPlane()
    plane.SetOrigin(*origin)
    plane.SetNormal(*(-toward))
    planes = vtk.vtkPlaneCollection()
    planes.AddItem(plane)
    stage.start(w, h)
    cut_any = False
    for data, rgb in solids:
        b = data.GetBounds()
        if min((b[2 * axis] - at) * toward[axis], (b[2 * axis + 1] - at) * toward[axis]) >= 0:
            continue                                                # all of it lies on the side that is taken away
        clip = vtk.vtkClipClosedSurface()
        clip.SetInputData(data)
        clip.SetClippingPlanes(planes)
        clip.SetScalarModeToLabels()                                # cell labels: 0 the old surface, 1 the cut faces
        clip.GenerateFacesOn()
        clip.Update()

        def pick(label):
            t = vtk.vtkThreshold()
            t.SetInputConnection(clip.GetOutputPort())
            t.SetInputArrayToProcess(0, 0, 0, vtk.vtkDataObject.FIELD_ASSOCIATION_CELLS, "Labels")
            t.SetLowerThreshold(label - 0.5)
            t.SetUpperThreshold(label + 0.5)
            g = vtk.vtkGeometryFilter()
            g.SetInputConnection(t.GetOutputPort())
            g.Update()
            return g.GetOutput()

        def outline(poly_data, boundary: bool):
            e = vtk.vtkFeatureEdges()
            e.SetInputData(poly_data)
            e.SetFeatureAngle(30)
            e.SetBoundaryEdges(boundary)
            e.SetFeatureEdges(not boundary)
            e.NonManifoldEdgesOff()
            e.ManifoldEdgesOff()
            e.ColoringOff()
            e.Update()
            return e.GetOutput()

        shell, face = pick(0), pick(1)
        if shell.GetNumberOfCells():
            n = vtk.vtkPolyDataNormals()
            n.SetInputData(shell)
            n.SetFeatureAngle(30)
            n.Update()
            stage.add(n.GetOutput(), [0.55 * c + 0.45 for c in rgb])            # paler, so the cut stands out
            stage.add(outline(shell, False), [0.55 * c for c in rgb], line=1.0)
        if face.GetNumberOfCells():
            cut_any = True
            actor = stage.add(face, rgb)
            actor.GetProperty().LightingOff()
            stage.add(outline(face, True), CUT, line=2.6)
    if not cut_any:
        raise ValueError(f"the section at {'XYZ'[axis]} = {at:g} mm cuts nothing")
    up = (0, 1, 0) if axis == 2 else (0, 0, 1)
    scale = stage.look(toward, up, _corners(lo, hi), 0.9)
    sheet = Image.new("RGB", (w, h + head), PAPER)
    sheet.paste(stage.shot(), (0, head))
    d = ImageDraw.Draw(sheet)
    look = ("-" if toward[axis] > 0 else "+") + "XYZ"[axis]
    d.text((24, head / 2), f"{title}: section at {'XYZ'[axis]} = {at:g} mm, looking {look}", font=font(28, True), fill=INK, anchor="lm")
    d.text((w - 24, head / 2), "red outline = cut material", font=font(20), fill=SOFT, anchor="rm")
    _scale_bar(d, 24, h + head - 28, h / 2 / scale, w)
    return sheet


def render_inspection(parts: dict, out_dir: str | Path, title: str = "Assembly", *, steps: Sequence[dict] = (), sections: dict[str, float] | None = None,
                      cell_px: int = 640, tolerance: float = 0.08) -> dict:
    """Write the inspection sheets and return {"files": [...], "elapsed_s"}.

    parts     {name: (shape, (r, g, b))} in installed position
    steps     build steps with "names" and "insertion_vector". Without them there is no exploded view.
    sections  {"x": mm, "y": mm, "z": mm}, any subset. None cuts through the middle on all three axes.
    """
    from .verify import _box, as_shape
    t0 = time.perf_counter()
    if not parts:
        raise ValueError("no parts to draw")
    parts = {n: (as_shape(s), tuple(rgb)) for n, (s, rgb) in parts.items()}
    boxes = np.array([_box(s) for s, _ in parts.values()])
    lo, hi = boxes[:, 0].min(0), boxes[:, 1].max(0)
    sections = {a: float((lo[i] + hi[i]) / 2) for i, a in enumerate("xyz")} if sections is None else dict(sections)
    if set(sections) - set("xyz") or not all(math.isfinite(v) for v in sections.values()):
        raise ValueError(f"sections must be {{'x' / 'y' / 'z': mm}}, got {sections}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    polys = {n: poly([s], tolerance)[:2] for n, (s, _) in parts.items()}
    files = []

    def save(name: str, im: Image.Image) -> None:
        im.save(out / name)
        files.append(str(out / name))

    by_color: dict[tuple, list[str]] = {}
    for n, (_, rgb) in parts.items():
        by_color.setdefault(rgb, []).append(n)
    merged = [(poly([parts[n][0] for n in names], tolerance)[:2], rgb, names) for rgb, names in by_color.items()]
    stage = _Stage()
    try:
        save("ortho_6view.png", _ortho(stage, merged, lo, hi, title, cell_px))
        moved = _explode(parts, steps)
        if moved:
            save("exploded.png", _exploded(stage, polys, parts, moved, title, cell_px))
        if sections:
            solids = [(mesh([s], tolerance)[0], rgb) for shape, rgb in parts.values() for s in shape.Solids()]
            for a in sorted(sections):
                save(f"section_{a}.png", _section(stage, solids, lo, hi, "xyz".index(a), sections[a], title, cell_px))
    finally:
        stage.close()
    return {"files": files, "elapsed_s": round(time.perf_counter() - t0, 2)}
