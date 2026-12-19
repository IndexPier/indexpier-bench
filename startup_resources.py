"""Profile the first file search session in fresh processes on macOS or Linux."""
import argparse
from itertools import chain
import json
from pathlib import Path
import platform
import random
import resource
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

from file_exact_bench import inputs, measure
from indexpier_bench import QUERIES

METHODS = ("ram1", "ram4", "memory", "fts5-ram")


def child():
    # Only paths and expected matches enter this process. It never loads the source JSON.
    method, folder, filenames, expected = json.load(sys.stdin)
    root = Path(folder)
    names = [root / name for name in filenames]
    cases = [(term, {("./"+filenames[i]).encode() for i in ids}) for term, ids in expected]
    del filenames, expected
    before = resource.getrusage(resource.RUSAGE_SELF)
    measure(method, root, [names], cases)
    after = resource.getrusage(resource.RUSAGE_SELF)
    scale = 1 if sys.platform == "darwin" else 1024
    print(json.dumps(dict(before_peak_bytes=before.ru_maxrss*scale,
                          peak_bytes=after.ru_maxrss*scale,
                          user_us=round((after.ru_utime-before.ru_utime)*1e6),
                          system_us=round((after.ru_stime-before.ru_stime)*1e6))))


def run(args):
    if sys.platform not in ("darwin", "linux"):
        raise RuntimeError("check maximum RSS units on this platform first")
    trials = []
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        paths, trace, meta = inputs(args, root)
        filenames = [path.relative_to(root).as_posix() for path in chain.from_iterable(paths)]
        expected = [(term.decode(), ids) for term, _, ids in trace]
        cmd = [sys.executable, "-S", str(Path(__file__).resolve()), "--child"]
        for i in range(args.trials):
            order = list(METHODS)
            random.Random(args.seed+i).shuffle(order)
            results = {}
            for method in order:
                data = json.dumps([method, tmp, filenames, expected]).encode()
                row = json.loads(subprocess.check_output(cmd, input=data))
                row["cpu_us"] = row["user_us"] + row["system_us"]
                results[method] = row
            trials.append(results)
            print(args.corpus, "resource trial", i+1, file=sys.stderr, flush=True)
    summary = {m: {k: median(t[m][k] for t in trials) for k in trials[0][m]} for m in METHODS}
    return dict(corpus=args.corpus, files=len(filenames), queries=len(trace), seed=args.seed,
                hits=[len(ids) for _, ids in expected], python=platform.python_version(),
                os=platform.platform(), trials=trials, median=summary, **meta)


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        child()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("corpus", choices=("synthetic", "korquad", "squad"))
        parser.add_argument("source", type=Path, nargs="?")
        parser.add_argument("--trials", type=int, default=3)
        parser.add_argument("--seed", type=int, default=20261219)
        parser.add_argument("--per-group", type=int, default=12)
        parser.add_argument("--files-per-folder", type=int, default=5000)
        args = parser.parse_args()
        if (args.corpus == "synthetic") != (args.source is None):
            parser.error("give a source only for squad or korquad")
        if args.files_per_folder < QUERIES or min(args.trials, args.per_group) < 1:
            parser.error(f"use at least {QUERIES} files per folder and positive trials and group sizes")
        print(json.dumps(run(args), indent=2))
