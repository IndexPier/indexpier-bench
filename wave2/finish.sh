#!/bin/bash
# Resume scored measurements once the serial retrieval jobs have completed.
set -eu
status=0
for step in agents quality build_samples recheck; do
    if ! python -m "wave2.$step"; then
        echo "Failed stage: $step" >&2
        status=1
    fi
done
if [ "$status" != 0 ]; then exit "$status"; fi
python -m wave2.report
python -m wave2.report --check
python -m unittest -v
echo "all checks passed"
