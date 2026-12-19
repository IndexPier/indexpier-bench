#!/usr/bin/env bash
# Run from the repository root with the research venv active, on Linux CPU 2.
# Argument 1 holds the four verified input files. Use a new directory for argument 2.
set -euo pipefail
export SEED=20261219 PYTHONHASHSEED=20261219 PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
# Pin this shell once. All children, including fresh probes, inherit the mask.
taskset -pc 2 "$$"
input=$(realpath "${1:?data directory}")
mkdir "${2:?fresh run directory}"
work=$(realpath "$2")
out="$work/results"
main="$work/main-code"
mkdir "$out" "$main"
for file in KorQuAD_v1.0_{train,dev}.json dev-v1.1.json fiqa.zip; do
    ln -s "$input/$file" "$work/$file"
done
git archive d6ef152 -- '*.py' '_*native.c*' examples | tar -x -C "$main"
cp track_a.py "$main/"
run_series() {
    local phase=$1 name
    shift
    for name in "$@"; do
        printf '%s %s\n' "$phase" "$name"
        case "$phase" in
            before|after)
                python -m live_bench "$name" "$work" --trials 3 --edits 7 \
                    --codecs zstd > "$work/$phase-$name.json" ;;
            *)
                python -m track_a "${phase%%-*}" "$name" "$work" > "$out/$phase-$name.json" ;;
        esac
    done
}
(
    cd "$main"
    python -m build_native --files --live
    python -m unittest -v
    run_series before ko fiqa en
    python - "$work" <<'PY'
from contextlib import closing
from pathlib import Path
import sys
from live_bench import corpus
from live_index import LiveIndex

folder = Path(sys.argv[1])
for name in ("ko", "fiqa", "en"):
    docs = corpus(name, folder)[0]
    with closing(LiveIndex(folder / ("v1-" + name))) as index:
        index.build(docs, codec="zstd")
PY
    run_series profile-before ko fiqa
    if [[ ${RUN_H2:-0} == 1 ]]; then run_series pilot ko fiqa; fi
)
python -m build_native --files --live
python -m unittest -v
if [[ ${RUN_H2:-0} == 1 ]]; then run_series prefix ko fiqa; fi
run_series compat v1
run_series after ko fiqa en
run_series profile-after ko fiqa
run_series compact ko synthetic
run_series paired ko fiqa en
run_series cost ko synthetic
run_series check ko fiqa en
python -m track_a_summary "$work" "$out"
