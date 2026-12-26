"""Four mistakes that look fine on screen, made on purpose. Each one must turn the gate red.

    python break_demo.py

Every case copies this project to a temporary folder, changes one thing and runs `mechkit gate` on the copy. Exit code 0 means
that all four were caught, each by the finding that names it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

# name, file, text, replacement, gates to run, id of the finding that must fail, words its evidence must hold
CASES = [
    ("Trapped gear: a 3.2 mm dust lip under the rim", "mechkit.toml", "dust_lip_mm = 0.0", "dust_lip_mm = 3.2", "clashes,sequence", "SEQ-07", ("trapped", "0.0 mm3 overlap where installed")),
    ("Bottomed screw: M3x10 instead of M3x8", "specs.json", '"length_mm": {"value": 8.0,', '"length_mm": {"value": 10.0,', "lint", "FAST-motor", ("bottoms out",)),
    ("Failed stack: bearing seat 0.1 mm smaller", "mechkit.toml", "bearing_seat_d_mm = { value = 22.12", "bearing_seat_d_mm = { value = 22.02", "lint", "TOL-bearing_seat", ("OUTSIDE",)),
    ("Blind control: the pose that must clash does not", "mechkit.toml", "cover_drop_mm = 2.0 }, expect_clash", "cover_drop_mm = 0.0 }, expect_clash", "clashes", "CTRL-BLIND", ("0 clashes",)),
]


def main() -> int:
    caught = 0
    for name, file, old, new, gates, want, words in CASES:
        with tempfile.TemporaryDirectory(prefix="mechkit_break_", ignore_cleanup_errors=True) as tmp:
            copy = Path(tmp) / HERE.name
            shutil.copytree(HERE, copy, ignore=shutil.ignore_patterns("out", "__pycache__"))
            text = (copy / file).read_text(encoding="utf-8")
            if text.count(old) != 1:
                raise SystemExit(f"{file} no longer holds {old!r} exactly once: update CASES")
            (copy / file).write_text(text.replace(old, new), encoding="utf-8")
            run = subprocess.run([sys.executable, "-m", "mechkit", "gate", str(copy), "--only", gates, "--json"], capture_output=True, text=True, encoding="utf-8")
        report = json.loads(run.stdout)
        failed = [f for g in report["gates"] for f in g["findings"] if not f["ok"]]
        hit = run.returncode == 1 and any(f["id"] == want and all(w in f["evidence"] for w in words) for f in failed)
        caught += hit
        print(f"\n{'CAUGHT' if hit else 'MISSED'}  {name}\n        mechkit gate --only {gates}  ->  exit {run.returncode}")
        for f in failed:
            print(f"        {f['severity']}  {f['id']}: {f['evidence']}")
        for g in report["gates"]:
            if g["status"] == "PASS":
                print(f"        the {g['gate']} gate alone passes this design")
    print(f"\n{caught} of {len(CASES)} caught")
    return 0 if caught == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
