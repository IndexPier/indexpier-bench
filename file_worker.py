"""Read an immutable benchmark snapshot. Each input line contains one normalized term.

The benchmark uses generated relative paths with no newlines or NULs. A text response
holds NUL-separated paths. Binary responses give a byte count and little-endian IDs.
The resident process writes READY after loading.
"""
from array import array
from contextlib import closing
import os
from pathlib import Path
import sys

from exact_index import PackedIndex, ResidentIndex


def frame(ids, count):
    values = array("H" if count <= 65536 else "I", ids)
    if sys.byteorder == "big":
        values.byteswap()
    body = values.tobytes()
    return len(body).to_bytes(4, "little") + body


def serve_ids(root):
    # The worker needs the file count. Only the client needs to reconstruct paths.
    count = (root / "names.bin").read_bytes().count(b"\0") + 1
    with closing(PackedIndex(root, [range(count)])) as index:
        index.open()
        frames = {term: frame(ids, count) for term, ids in index.entries()}
    out = sys.stdout.fileno()
    os.write(out, b"READY\n")
    for line in sys.stdin.buffer:
        response = frames.get(line.removesuffix(b"\n"), b"\0"*4)
        sent = os.write(out, response)
        while sent < len(response):
            sent += os.write(out, response[sent:])


def serve(root, once):
    names = (root / "names.bin").read_bytes().split(b"\0")
    reader = PackedIndex if once else ResidentIndex
    with closing(reader(root, [names])) as index:
        inp, out = sys.stdin.buffer, sys.stdout.buffer
        if once:
            index.open()
            term = inp.readline().removesuffix(b"\n")
            out.write(b"\0".join(names[i] for i in index.lookup(term)) + b"\n")
            return
        index.open(labels=names)
        out.write(b"READY\n")
        out.flush()
        for line in inp:
            hits = index.lookup(line.removesuffix(b"\n"))
            out.write(b"\0".join(hits) + b"\n")
            out.flush()


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("once", "pipe", "pipe-ids"):
        sys.exit("usage: python -m file_worker once|pipe|pipe-ids SNAPSHOT_FOLDER")
    if sys.argv[1] == "pipe-ids":
        serve_ids(Path(sys.argv[2]))
    else:
        serve(Path(sys.argv[2]), sys.argv[1] == "once")
