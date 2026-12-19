#!/usr/bin/env bash
# Run from the repository root with the research venv active, on Linux CPUs 2-5.
# Argument 1 holds the four verified input files. Use a new directory for argument 2.
set -euo pipefail
export SEED=20261219 PYTHONHASHSEED=20261219 PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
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
run_group() {
    local phase=$1 pair name cpu pid
    local -a pids=()
    shift
    for pair in "$@"; do
        name=${pair%:*}
        cpu=${pair#*:}
        case "$phase" in
            before|after)
                taskset -c "$cpu" python -m live_bench "$name" "$work" --trials 3 --edits 7 \
                    --codecs zstd > "$work/$phase-$name.json" & ;;
            *)
                taskset -c "$cpu" python -m track_a "${phase%%-*}" "$name" "$work" \
                    > "$out/$phase-$name.json" & ;;
        esac
        pids+=("$!")
    done
    for pid in "${pids[@]}"; do wait "$pid"; done
}
(
    cd "$main"
    python -m build_native --files --live
    python -m unittest
    run_group before ko:2 fiqa:3 en:4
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
    run_group profile-before ko:2 fiqa:3
    run_group pilot ko:2 fiqa:3
)
python -m build_native --files --live
python -m unittest
run_group prefix ko:2 fiqa:3
run_group after ko:2 fiqa:3 en:4
run_group profile-after ko:2 fiqa:3
run_group compact ko:2 synthetic:3
run_group check ko:2 fiqa:3 en:4
run_group paired ko:2 fiqa:3 en:4
run_group cost ko:4 synthetic:5
python -m track_a_summary "$work" "$out"
