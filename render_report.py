"""Refresh or check the compact data embedded in the self-contained lab report."""

import argparse
import json
from pathlib import Path

from research_check import ROOT, check

REPORT = Path(__file__).parent / "research" / "2026-12-19.html"
TAG = '<script id="measurements" type="application/json">'


def render(source, values):
    left, tag, rest = source.partition(TAG)
    _, end, right = rest.partition("</script>")
    check(tag and end, "missing measurements in report")
    payload = json.dumps(values, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return left+tag+payload+end+right


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = json.loads((ROOT / "summary.json").read_text())
    source = REPORT.read_text()
    result = render(source, data)
    if args.check:
        check(result == source, "refresh the report with python3 -m render_report")
    else:
        REPORT.write_text(result)
    print("Report data verified" if args.check else "Report updated")
