# LiveIndex Track A · Linux x86_64 · draft

Base `d6ef15242aba22bf8cb56a7ce8b2f8b79b96e9ed`. Verification by Vera, including ASan and UBSan, is pending. No release or merge.

## Reproduce

Run from the repository root with Linux CPUs 2, 3, 4 and 5 available. Use CPython 3.14 with development headers, GCC/G++, Git, tar and a new output directory. The four input digests are enforced by `qa_data.py` and `live_bench.py`.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-research.txt
mkdir -p local-results
(
  cd local-results
  curl -fsSLO https://korquad.github.io/dataset/KorQuAD_v1.0_train.json
  curl -fsSLO https://korquad.github.io/dataset/KorQuAD_v1.0_dev.json
  curl -fsSLO https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v1.1.json
  curl -fsSLO https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/fiqa.zip
)
bash track_a.sh local-results local-results/reproduction-1
python -m live_check
python -m render_report --check
```

On this host `ensurepip` and system headers were absent. We used `python3.14 -m venv --without-pip .venv`, extracted Ubuntu's matching `libpython3.14-dev` and `python3-pip-whl` under `local-results/toolchain`, then bootstrapped pip from the wheel via PYTHONPATH. For the existing venv on this machine, activate it and set the following from the repository root before building.

```bash
source .venv/bin/activate
export CPATH="$PWD/local-results/toolchain/usr/include/python3.14:$PWD/local-results/toolchain/usr/include"
python -m build_native --files --live
python -m unittest
```

## Measurement boundaries

- Intel i5-9400F, Linux 7.0.0-42-generic x86_64, Python 3.14.4, GCC 15.2, SQLite 3.46.1, NumPy 2.5.5, Zstd 1.5.7. Seed and Python hash seed 20261219. BLAS, MKL and OpenMP thread counts fixed at one. No OS cache flush. Parallel dataset jobs on separate pinned cores (ko 2, FiQA 3, en 4). CPU frequency and unrelated host load were uncontrolled.
- `before-*` and `after-*` contain the raw output of unchanged `live_bench` plus host metadata. Three rotating builds per mode, static FP32 native and live Zstd3 only, one first pass followed by four alternating warm passes. Seven committed marker edits including lookup. Live build includes analysis, postings and persistence. Open uses a separate process after imports, excludes query time and includes block reconstruction. RSS is absolute process memory after searching. No token counting. `summary.csv` gives medians for build, warm and total edit, single samples for fresh-process metrics.
- `paired-*` is supplemental. Six alternating pairs of fresh-process probes read the **same** v1 file created on main. `profile-before/after` times three materialized loads of the same file. Materialization changes memory pressure and lifetimes. Native ingestion includes hashing and posting updates. Finish includes word-pair sorting and deduplication. Intermediate `profile-first` and `profile-radix` are development observations only. The first FiQA profile shared a core with the pilot. Do not use it for speed claims.
- `pilot-*` uses a temporary SQLite schema, FULL commits and level 3 checksums, one build per cell, including full analysis, training and native change calls. It checks every frame and times seven single-marker **appends to existing texts** with lookup, distinct from marker swaps in live_bench. Training samples up to 8,192 rows with a fixed seed. Skip training below 256 rows or twice the requested dictionary bytes. Every 64-document fallback used zero dictionary bytes. Pilot timings are exploratory and some overlap development work. `prefix-*` gives an optimistic storage bound with ASCII word prefixes omitted and non-ASCII words escaped. It counts dictionary and frames only. All rows round-trip.
- `compact-*` compares identical copies of a committed deletion state on the branch. Removal count is floor(N × fraction). No compaction exists on main. Each mode reopens before rotating six warm passes. Fresh-process RSS excludes peak compaction memory. Time includes rewriting, native rebuild, capacity trimming, commit and VACUUM. Synthetic data uses 10,000 documents of 48 tokens and 1,000 three-token queries. The test uses the same seed at both deletion levels.
- `check-*` compares all ordered IDs and scores with both native and NumPy FP32 scoring, including old files, marker swaps, length changes, reopen and delete/append. The oracles read the same static contributions. Compaction compares both snapshots to the static native oracle with the appropriate ID mapping, and cross-checks that oracle against NumPy. Any mismatch aborts the run.

## API and recovery

`compact()` returns None. It preserves surviving IDs and may reuse deleted tail IDs on the next append. A full discarded block uses a SQLite integer zero sentinel. Missing rows and truncated BLOBs still fail. The new reader accepts original v1 files. An old binary cannot read a compacted file containing the sentinel. Dense `compact(preserve_ids=False)` returns `keep_ids[new_id] == old_id`. Reorder external texts with `[texts[i] for i in keep_ids]`. Close or reopen stale writers. The rewrite uses scratch storage and holds a write transaction through validation. A pre-commit interruption closes the handle and rolls back. SQLite requires VACUUM after commit. If it raises a database error, a warning reports incomplete page reclamation and the mapping is returned. An external interruption after commit can still prevent the caller receiving the mapping. Coordinate external state and back up the ID order before dense compaction.

## Decisions

Times are milliseconds. MB denotes 1,000,000 bytes. Each cell goes from main to the branch.

| Dataset | Open | Index MB | Build | Edit + lookup | Warm pass | Warm RSS MB |
|---|---:|---:|---:|---:|---:|---:|
| ko | 493.77 → 369.97 | 5.459 → 5.459 | 1636.10 → 1640.04 | 0.874 → 0.926 | 562.49 → 566.89 | 118.42 → 118.20 |
| fiqa | 1454.32 → 725.39 | 17.352 → 17.352 | 6666.47 → 6424.57 | 0.609 → 0.628 | 120.33 → 125.53 | 195.80 → 195.49 |
| en | 71.92 → 53.56 | 0.597 → 0.597 | 678.62 → 676.50 | 0.626 → 0.635 | 167.23 → 164.82 | 62.22 → 62.22 |

**H1 missed the joint target.** FiQA open fell 50.1%, ko 25.1% and en 25.5%. The target was 40% on both ko and FiQA. The Korean diagnostic median for Python feature conversion was 129.8 ms before. After batching, the dominant stage is still native ingestion (hash lookups, character expansion and postings, 312.2 ms), compared with decompression at 19.1 ms and finish at 6.9 ms. FiQA finish dropped from 344.1 to 91.5 ms with stable counting passes over right-hand IDs. Larger loading caches and sorting scratch consume temporary RAM. Edit medians rose 6.0%, 3.2% and 1.4% respectively. Warm passes on ko and FiQA rose 0.8% and 4.3%. Avoid significance claims from these samples.

The six alternating probe pairs confirmed the same decision. Median open times in ms were 539.0 → 401.9 (ko), 1519.2 → 763.4 (FiQA) and 74.1 → 56.4 (en). The ko ranges were 512.6–554.3 before and 356.2–436.0 after.

**H2 rejected.** The smallest FiQA pilot (64 rows and 112 KiB) used 15,048,704 bytes versus 17,351,680, saving 13.3%. Median edit plus lookup went from 0.514 to 0.886 ms (1.72×). Build went from 6.48 to 6.64 s (+2.5%). The same dictionary at 32 rows saved only 12.2% and cost 8.13 s to build. The smallest ko file saved 10.5% and build rose from 1.56 to 2.64 s. Even dropping prefixes and excluding all SQLite overhead left at least 14,069,502 FiQA bytes, above the 13,881,344-byte target. No production dictionary or v2 writer.

**H3 met the dense disk target and missed the warm-pass target.** Triples represent deleted, stable and dense. Compaction time lists stable and dense only.

| Dataset | Deleted fraction | Index MB | Open ms | Warm pass ms | Warm RSS MB | Compact ms |
|---|---:|---:|---:|---:|---:|---:|
| ko | 50% | 5.466 / 2.950 / 2.804 | 191.95 / 191.39 / 187.09 | 477.98 / 468.82 / 376.26 | 92.73 / 92.65 / 92.77 | 246.39 / 282.99 |
| ko | 80% | 5.462 / 1.316 / 1.151 | 95.84 / 94.98 / 89.38 | 373.23 / 374.79 / 248.52 | 75.72 / 75.65 / 75.50 | 106.08 / 118.90 |
| synthetic | 50% | 1.287 / 0.666 / 0.645 | 47.98 / 47.36 / 46.60 | 11.16 / 11.05 / 7.91 | 57.18 / 57.05 / 56.92 | 46.55 / 56.60 |
| synthetic | 80% | 1.287 / 0.334 / 0.259 | 33.16 / 33.59 / 31.30 | 10.60 / 10.40 / 5.35 | 54.04 / 53.86 / 53.69 | 24.40 / 25.09 |

At 80% deletion, dense space fell 78.9% and 79.9% but time fell only 33.4% and 49.5%. Stable mode trimmed 6 and 4 IDs, respectively. Stable ko warm time increased slightly. Fresh-process RSS barely moved. A separate diagnostic (`cost-*`) rebuilt the same survivors and rotated six passes each of analysis, pre-analyzed ranking and full queries. Korean medians were 88.9, 178.4 and 277.3 ms. Synthetic medians were 1.59, 3.49 and 5.36 ms. Reducing slot count leaves query analysis and scoring the same surviving postings. The timings use different cache conditions and should be interpreted separately.
