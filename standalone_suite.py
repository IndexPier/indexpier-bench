"""Run the release comparisons sequentially, with one fresh process per job."""
import argparse
from datetime import datetime
import json
import os
import platform
from pathlib import Path
import subprocess
import sys

from standalone_memory import PUBLIC, READERS, SYNTHETIC
from standalone_run import ENGINES


def host():
    """Record comparable host information without a name or personal path."""
    cpu = platform.machine()
    if sys.platform == "darwin":
        cpu = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return dict(cpu=cpu, ram_bytes=ram, system=platform.system(), release=platform.mac_ver()[0]
                or platform.release(), measured_on=datetime.now().astimezone().date().isoformat())


def run(root, data, jar, reference):
    (root / "host.json").write_text(json.dumps(host(), indent=2)+"\n")

    def job(relative, module, *args):
        file = root / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        if file.exists():
            raise FileExistsError(file)
        print(relative, flush=True)
        raw = subprocess.check_output([sys.executable, "-m", module, *map(str, args)])
        lines = raw.splitlines()
        if not lines:
            raise ValueError("empty output")
        for line in lines:
            json.loads(line)
        with file.open("xb") as out:
            out.write(raw)

    for source in (*reversed(SYNTHETIC), "fiqa", *(n for n in PUBLIC if n != "fiqa")):
        for name in READERS:
            job(f"readers/{name}-{source}.json", "standalone_memory",
                name, source, "--jar", jar, "--data", data)
        if source == "1000000":
            for name in READERS:
                for count in (1, 2):
                    job(f"concurrent/{name}-{count}.json", "standalone_memory",
                        name, source, "--jar", jar, "--workers", count)
    subprocess.run([sys.executable, "-m", "standalone_run", str(root / "m4"),
                    "--jar", str(jar)], check=True)
    for name in ENGINES:
        job(f"quality/{name}.jsonl", "standalone_quality", name, data, "--jar", jar)
    job("parity.jsonl", "standalone_parity", reference, data)
    for name in READERS:
        job(f"sustained/{name}.json", "standalone_memory",
            name, "1000000", "--jar", jar, "--sustained")
    subprocess.run([sys.executable, "-m", "standalone_report", str(root), str(root)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="a new results directory")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--jar", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True, help="compiled checkout at 1662530")
    args = parser.parse_args()
    if not args.data.is_dir() or not args.jar.is_file() or not (args.reference / "live_index.py").is_file():
        parser.error("missing corpus directory, Lucene JAR or reference checkout")
    args.output.mkdir(parents=True)
    run(args.output, args.data, args.jar, args.reference)
