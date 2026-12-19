"""Build the optional CPython search extensions locally, without a package install."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory


def build(*, files=False, live=False):
    if sys.implementation.name != "cpython" or sys.platform not in ("darwin", "linux"):
        raise RuntimeError("the optional build command supports CPython on Linux and macOS")
    if sys.byteorder != "little":
        raise RuntimeError("the native reader requires a little-endian CPU")
    root = Path(__file__).resolve().parent
    source = root / ("_file_native.cpp" if files else "_impact_native.c")
    if live:
        source = root / "_live_native.cpp"
    output = root / (source.stem + sysconfig.get_config_var("EXT_SUFFIX"))
    compiler = "CXX" if files or live else "CC"
    cmd = shlex.split(os.environ.get(compiler) or sysconfig.get_config_var(compiler))
    cmd += ["-std=c++17"] if files or live else ["-std=c11"]
    if files:
        cmd += ["-pthread"]
    if live:
        cmd += ["-ffp-contract=off"]  # Match Python's separate multiply and add.
    cmd += ["-O3", "-fPIC", "-Wall", "-Wextra"]
    cmd += ["-I" + sysconfig.get_path(k) for k in ("include", "platinclude")]
    cmd += ["-bundle", "-undefined", "dynamic_lookup"] if sys.platform == "darwin" else ["-shared"]
    # Compile into a new file. Keep a working library in place if compilation fails.
    with TemporaryDirectory(dir=root) as temp:
        compiled = Path(temp) / output.name
        subprocess.run([*cmd, str(source), "-o", str(compiled)], check=True)
        compiled.replace(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", action="store_true", help="also build the C++17 RAM index")
    parser.add_argument("--live", action="store_true", help="also build the mutable evidence index")
    args = parser.parse_args()
    print(build())
    if args.files:
        print(build(files=True))
    if args.live:
        print(build(live=True))
