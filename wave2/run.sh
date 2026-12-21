#!/bin/bash
# Invoke from the repository root in a dedicated environment.
set -eu
source wave2/env.sh
python -c 'from wave2.common import guard; guard()'
if [ ! -d local-results ]; then
    python -m native_rivals.inputs local-results
fi
if [ ! -d local-results/core ]; then
    git clone https://github.com/IndexPier/indexpier.git local-results/core
fi
python -m build_native --files --live
python -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
python -m wave2.variants
for n in 10000 100000 500000 1000000; do
    for s in S1 S2; do
        if [ ! -f "local-results/$s-$n/fixture.json" ]; then
            python -m wave2.synthetic "$s" "$n"
        fi
    done
done
python -m wave2.scale
python -m wave2.fair
bash wave2/finish.sh
