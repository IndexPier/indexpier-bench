"""Generate benchmark-only scorer switches in private copies of the pinned source."""

import shutil
import subprocess
import sys

from native_rivals.controls import compile_java

from .common import BASE, NEW, ROOT


def variant(source, mode):
    assert mode in ("A0", "A1", "A2", "A3", "A4")

    def sub(old, new):
        nonlocal source
        assert source.count(old) == 1, old
        source = source.replace(old, new)

    if mode not in ("A1", "A4"):
        sub(
            "case Kind::Word: weight = std::pow(weight, 1.25); family = 0; break;",
            "case Kind::Word: break;",
        )
        sub("case Kind::Hangul: family = 1; break;", "case Kind::Hangul: break;")
    if mode not in ("A3", "A4"):
        sub(
            "case Kind::Character: weight *= .5; break;", "case Kind::Character: break;"
        )
        sub("if (searching && extra)", "if (false && searching && extra)")
    if mode not in ("A2", "A4"):
        sub("if (left) left->pairs.append", "if (false && left) left->pairs.append")
        sub(
            "if (left && (!left->pairs.empty()",
            "if (false && left && (!left->pairs.empty()",
        )
    return source


if __name__ == "__main__":
    for commit in (BASE, NEW):
        target = ROOT / commit[:7]
        target.mkdir(exist_ok=True)
        assert (
            subprocess.check_output(
                ["git", "-C", ROOT / "core", "rev-parse", commit[:7]], text=True
            ).strip()
            == commit
        )
        subprocess.run(
            ["bash", "-ec", f"git -C core archive {commit} | tar -x -C {commit[:7]}"],
            cwd=ROOT,
            check=True,
        )
        subprocess.run(
            [sys.executable, "setup.py", "build_ext", "--inplace", "--force"],
            cwd=target,
            check=True,
        )
    (ROOT / "bin").mkdir(exist_ok=True)
    compile_java(ROOT / "lucene-core-10.6.1.jar", ROOT / "bin")
    for mode in ("A0", "A1", "A2", "A3"):
        folder = ROOT / mode
        src = ROOT / NEW[:7]
        shutil.copytree(
            src / "src",
            folder / "src",
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("*.so"),
        )
        for name in ("setup.py", "pyproject.toml", "README.md", "LICENSE"):
            if (src / name).exists():
                shutil.copy(src / name, folder)
        file = folder / "src/indexpier/_native.cpp"
        file.write_text(variant(file.read_text(), mode))
        subprocess.run(
            [sys.executable, "setup.py", "build_ext", "--inplace", "--force"],
            cwd=folder,
            check=True,
        )
