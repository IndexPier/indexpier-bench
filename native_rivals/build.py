"""Build the Apple Silicon adapters or the Linux AArch64 PISA control locally."""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import platform
import subprocess
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent


def run(*command, cwd=None):
    subprocess.run(command, cwd=cwd, check=True)


def verify(archive, digest):
    with archive.open("rb") as f:
        if file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"checksum mismatch for {archive.name}")


def extract(cache, offline):
    cache.mkdir(parents=True, exist_ok=True)
    for name, pin in json.loads((HERE / "sources.json").read_text()).items():
        archive = cache / (name + ".tgz")
        if not archive.exists() and not offline:
            url = f"https://codeload.github.com/{pin['repo']}/tar.gz/{pin['revision']}"
            with NamedTemporaryFile(dir=cache) as tmp:
                run("curl", "-fsSL", "--retry", "2", "--max-time", "360", url, "-o", tmp.name)
                verify(Path(tmp.name), pin["sha256"])
                os.link(tmp.name, archive)
        verify(archive, pin["sha256"])
        dest = Path("build") / name
        dest.mkdir()
        run("tar", "-xzf", archive, "--strip-components=1", "-C", dest)


def replace(path, old, new, n=1):
    src = path.read_text()
    if src.count(old) != n:
        raise ValueError(f"unexpected source for {path}")
    path.write_text(src.replace(old, new))


def prepare_pisa():
    # 0.8.2 calls pop_heap on a range that need not be a heap. See PISA issue 504.
    header = Path("build/pisa/include/pisa")
    pop = "std::pop_heap(m_q.begin(), m_q.end(), min_heap_order);"
    replace(header / "topk_queue.hpp", pop, pop.replace("pop_heap", "push_heap") + "\n            " + pop)
    # The ARM intrinsic is a macro. Evaluate the increment once, outside the macro.
    replace(Path("build/simdcomp/src/simdbitpacking.c"), "shift++) , mask);",
            "shift) , mask); ++shift;", 4)
    arm = Path("build/arm")
    arm.mkdir()
    for name in ("emmintrin", "x86intrin", "immintrin", "tmmintrin", "smmintrin"):
        (arm / (name + ".h")).write_text('#include "sse2neon.h"\n')
    # Use the pinned upstream implementation without pulling in unrelated index codecs.
    query = Path("build/pisa/src/query/queries.cpp").read_text()
    start = query.index("term_freq_vec query_freqs(")
    (arm / "query_freqs.inc").write_text("namespace pisa {\n" + query[start:])


def apple_tbb(jobs):
    run("cmake", "-S", "build/onetbb", "-B", "build/tbb", "-GNinja",
        "-DCMAKE_BUILD_TYPE=Release", "-DTBB_TEST=OFF", "-DTBB_STRICT=OFF",
        "-DTBBMALLOC_BUILD=OFF")
    run("cmake", "--build", "build/tbb", "-j", jobs, "--target", "tbb")
    return next(Path("build/tbb").resolve().rglob("libtbb.dylib")).parent


def pisa(boost, jobs, linux=False):
    prepare_pisa()
    if linux:
        cc, arch, shared = "gcc", ["-fPIC", "-march=armv8-a+crypto+crc"], "-shared"
        link = ["-l:libtbb.so.12", "-o", "bin/pisa.so"]
    else:
        tbb = apple_tbb(jobs)
        cc, arch, shared = "clang", ["-mcpu=native"], "-dynamiclib"
        link = [f"-L{tbb}", "-ltbb", f"-Wl,-rpath,{tbb}", "-o", "bin/pisa.dylib"]
    flags = ["-O3", "-DNDEBUG", *arch, "-Ibuild/arm",
             "-Ibuild/iresearch/external/sse2neon"]
    objects = []
    for unit in ("simdcomputil", "simdbitpacking"):
        obj = f"build/{unit}.o"
        run(cc, *flags, "-Ibuild/simdcomp/include", "-c",
            f"build/simdcomp/src/{unit}.c", "-o", obj)
        objects.append(obj)
    run(cc, *flags, "-Ibuild/simdcomp/include", HERE / "codec_check.c",
        *objects, "-o", "bin/codec_check")
    run("bin/codec_check")
    includes = [f"-Ibuild/{lib}/include" for lib in
                ("onetbb", "spdlog", "fmt", "GSL", "range-v3", "mio", "Porter2", "KrovetzStemmer")]
    run("g++" if linux else "clang++", *flags, "-std=c++17", "-Ibuild/pisa/include/pisa", "-Ibuild/pisa/include",
        f"-I{boost}", "-Ibuild", *includes, "-DFMT_HEADER_ONLY", "-DSPDLOG_FMT_EXTERNAL",
        "-fvisibility=hidden", shared, HERE / "pisa.cpp", *objects, *link)


def iresearch(boost, jobs, icu, lz4):
    # Build libstemmer separately. The bundled CMake recipe expects another generator.
    snow = Path("build/snowball").resolve()
    stem = Path("build/stemmer").resolve()
    for path in (stem / "lib", stem / "include", stem / "obj"):
        path.mkdir(parents=True)
    run("make", "-C", snow, "-j", jobs, "libstemmer/libstemmer.o", "runtime/api.o",
        "runtime/utilities.o")
    os.link(snow / "include/libstemmer.h", stem / "include/libstemmer.h")
    run("clang", "-O2", "-c", *sorted((snow / "src_c").glob("*.c")), cwd=stem / "obj")
    lib = stem / "lib/libstemmer.a"
    run("ar", "rcs", lib, snow / "libstemmer/libstemmer.o", snow / "runtime/api.o",
        snow / "runtime/utilities.o", *sorted((stem / "obj").glob("stem_*.o")))
    run("clang", "-dynamiclib", f"-Wl,-force_load,{lib}", "-o", stem / "lib/libstemmer.dylib")

    base = Path("build/iresearch")
    replace(base / "external/openfst/fst/bi-table.h", "selector_(table.s_)",
            "selector_(table.selector_)")
    flags = base / "core/CMakeLists.txt"
    flags.write_text("add_compile_options(-Wno-missing-template-arg-list-after-template-kw)\n"
                     + flags.read_text())
    with (base / "CMakeLists.txt").open("a") as f:
        f.write('\ninclude("${BENCH_CMAKE}")\n')
    cmake = Path("build/flags.cmake").resolve()
    cmake.write_text("include(CheckCCompilerFlag)\n")
    run("cmake", "-S", base, "-B", "build/irs", "-GNinja", "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_POLICY_VERSION_MINIMUM=3.5", "-DCMAKE_POLICY_DEFAULT_CMP0167=OLD",
        f"-DCMAKE_PROJECT_INCLUDE={cmake}", "-DUSE_IPO=OFF", "-DUSE_UTILS=OFF",
        "-DUSE_CCACHE=OFF", "-DUSE_SIMDCOMP=ON", "-DUSE_TESTS=OFF",
        f"-DABSL_ROOT={Path('build/abseil-cpp').resolve()}",
        f"-DVPACK_ROOT={Path('build/velocypack').resolve()}",
        f"-DBOOST_ROOT={boost}", f"-DICU_ROOT={icu}", f"-DLZ4_ROOT={lz4}",
        f"-DSNOWBALL_ROOT={stem}", f"-DBENCH_SOURCE={HERE}",
        f"-DBENCH_CMAKE={HERE / 'iresearch.cmake'}", f"-DBENCH_OUTPUT={Path('bin').resolve()}")
    run("cmake", "--build", "build/irs", "--target", "indexpier_control", "-j", jobs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path, help="new, disposable build directory")
    p.add_argument("--cache", type=Path, help="directory for pinned source archives")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--linux-pisa", action="store_true", help="Linux AArch64 with GCC and libtbb.so.12")
    p.add_argument("--boost", type=Path, default=Path("/opt/homebrew/opt/boost/include"))
    p.add_argument("--icu", type=Path, default=Path("/opt/homebrew/opt/icu4c@78"))
    p.add_argument("--lz4", type=Path, default=Path("/opt/homebrew/opt/lz4"))
    p.add_argument("--jobs", type=int, default=4)
    args = p.parse_args()
    target = ("Linux", "aarch64") if args.linux_pisa else ("Darwin", "arm64")
    if (platform.system(), platform.machine()) != target:
        p.error(f"selected recipe requires {' '.join(target)}")
    if not (args.boost / "boost/version.hpp").is_file() or args.jobs < 1:
        p.error("provide --boost pointing to an include directory and positive --jobs")
    cache = (args.cache or args.folder / "pkgs").resolve()
    boost, icu, lz4 = (p.absolute() for p in (args.boost, args.icu, args.lz4))
    args.folder.mkdir(parents=True)
    os.chdir(args.folder)
    Path("bin").mkdir()
    Path("build").mkdir()
    extract(cache, args.offline)
    pisa(boost, str(args.jobs), args.linux_pisa)
    if not args.linux_pisa:
        iresearch(boost, str(args.jobs), icu, lz4)


if __name__ == "__main__":
    main()
