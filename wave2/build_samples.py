"""Two more independently shuffled builds. Keep the primary files immutable."""

import json
import subprocess
import sys
from tempfile import TemporaryDirectory

from native_rivals.run import NAMES

from .common import ENGINES, ROOT, SIZE, dump, guard, shuffled
from .fair import CONTROLS, MODES
from .fair import build as public_build
from .scale import build as scale_build


def build_one(name, mode):
    original = ROOT / name
    with TemporaryDirectory(dir=ROOT) as scratch:
        from pathlib import Path

        path = Path(scratch)
        if name in NAMES:
            for kind in ("terms", "runs"):
                f = "docs-" + kind + ".json"
                (path / f).symlink_to(original / f)
            return public_build(path.name, mode)
        for f in ("terms", "runs"):
            (path / f).symlink_to(original / f)
        if mode.startswith("indexpier-"):
            (path / "indexpier").mkdir()
            (path / "indexpier/live.sqlite").symlink_to(
                original / "indexpier/live.sqlite"
            )
        from .common import core

        core()
        return scale_build(path, mode, int(name.split("-")[1]))


def repeat():
    for r in (1, 2):
        for jobs in [
            [(n, m) for n in NAMES for m in MODES + CONTROLS],
            [(f"{t}-{n}", m) for t in ("S1", "S2") for n in SIZE for m in ENGINES],
        ]:
            for name, mode in shuffled(jobs, r):
                path = ROOT / name / f"{mode}-build{r}.json"
                if path.exists():
                    continue
                print("rebuild", r, name, mode, flush=True)
                try:
                    out = subprocess.check_output(
                        [sys.executable, "-m", "wave2.build_samples", name, mode],
                        timeout=300,
                    )
                    data = json.loads(
                        next(line for line in out.splitlines() if line.startswith(b"{"))
                    )
                except subprocess.TimeoutExpired:
                    data = {"status": "timeout", "limit_s": 300}
                dump(path, data)


if __name__ == "__main__":
    guard()
    if len(sys.argv) == 1:
        repeat()
    else:
        print(json.dumps(build_one(*sys.argv[1:])))
