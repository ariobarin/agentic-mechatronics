"""Optional smoke test of the assembly film. Needs mechkit[cad] and ffmpeg."""

import shutil

import pytest

pytest.importorskip("cadquery")

from conftest import EXAMPLE  # noqa: E402

from mechkit.cli import film_steps, main  # noqa: E402
from mechkit.contract import load_contract  # noqa: E402
from mechkit.gates import Project  # noqa: E402

pytestmark = [pytest.mark.video, pytest.mark.slow]


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg is not on PATH")
def test_film_of_the_example(example_copy):
    from PIL import Image, ImageStat

    from mechkit.video import probe
    folder = example_copy()
    assert main(["video", str(folder), "--quick"]) == 0
    p = probe(folder / "out" / "video" / "Geared_Actuator.mp4")
    assert (p["video"], p["width"], p["height"], p["pix_fmt"], p["audio"], p["faststart"]) == ("h264", 640, 360, "yuv420p", "aac", True)
    assert p["seconds"] == pytest.approx(0.3 + 10 * 0.5 + 0.3, abs=0.15)
    im = Image.open(folder / "out" / "video" / "Geared_Actuator_contact_sheet.png")
    cells = [ImageStat.Stat(im.crop((x * im.width // 3, y * im.height // 3, (x + 1) * im.width // 3, (y + 1) * im.height // 3)).convert("L")).stddev[0] for y in range(3) for x in range(3)]
    assert min(cells) > 8                                           # no blank frame


def test_camera_overrides_and_missing_ffmpeg(monkeypatch, capsys):
    steps = {s["part_label"]: s for s in film_steps(Project(load_contract(EXAMPLE)))}
    assert steps["Motor screws"]["camera_elevation"] == 55 and "camera_elevation" not in steps["Housing"]
    assert steps["Motor screws"]["source_type"] == "BUY" and steps["Housing"]["group_name"] == "01_Housing"
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert main(["video", str(EXAMPLE), "--quick"]) == 1
    assert "ffmpeg is not on PATH" in capsys.readouterr().err
