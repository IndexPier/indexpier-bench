"""Repeat samples taken before the switch from inherited ru_maxrss to VmHWM."""

import json
import subprocess

from native_rivals.run import NAMES

from .common import ROOT, dump, guard, load, now, shuffled, sys
from .fair import CONTROLS, MODES


def recover():
    for r in [-1, 0, 1, 2]:
        for name, mode in shuffled(
            [(n, e) for n in NAMES for e in MODES + CONTROLS], r
        ):
            f = ROOT / name / f"{mode}-{r}.json"
            original = load(f)
            if original.get("peak_source") == "VmHWM":
                continue
            print("repeat for VmHWM", name, mode, r, flush=True)
            if r < 0:
                args = ["wave2.build_samples", name, mode]
            else:
                args = ["wave2.fair", name, mode, str(r), str(now())]
            out = subprocess.check_output([sys.executable, "-m", *args])
            measured = json.loads(
                next(line for line in out.splitlines() if line.startswith(b"{"))
            )
            assert measured["peak_source"] == "VmHWM"
            if r >= 0:
                assert measured["ranking_sha256"] == original["ranking_sha256"]
            # The immutable primary build and original reader latencies are
            # the paired observations. Only their peak counters are invalid.
            key = "rss_peak" if r >= 0 else "build_rss_peak"
            result = dict(original)
            result["inherited_ru_maxrss"] = original[key]
            result["peak_replay"] = measured
            result["peak_source"] = "VmHWM"
            result[key] = measured[key]
            dump(f, result)


if __name__ == "__main__":
    guard()
    recover()
