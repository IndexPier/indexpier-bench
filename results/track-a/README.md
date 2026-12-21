# LiveIndex Track A · Linux x86_64 · draft

Base `d6ef15242aba22bf8cb56a7ce8b2f8b79b96e9ed`. The Linux archive predates the Apple M4 edit comparison below. The updated writer still needs independent review.

## Reproduce

Run from the repository root with Linux CPU 2 available and ripgrep on PATH for the full test suite. Use CPython 3.14 with development headers, GCC/G++, Git, tar and a new output directory. The four input digests are enforced by `qa_data.py` and `live_bench.py`.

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
python -m live_check --html research/live-index.html
python -m render_report --check
```

On this host `ensurepip` and system headers were absent. We used `python3.14 -m venv --without-pip .venv`, extracted Ubuntu's matching `libpython3.14-dev` and `python3-pip-whl` under `local-results/toolchain`, then bootstrapped pip from the wheel via PYTHONPATH. For the existing venv on this machine, activate it and set the following from the repository root before building.

```bash
source .venv/bin/activate
export CPATH="$PWD/local-results/toolchain/usr/include/python3.14:$PWD/local-results/toolchain/usr/include"
python -m build_native --files --live
python -m unittest -v
```

To check the committed CSV without rebuilding the indexes, use a fresh directory for output.

```bash
src=results/track-a
dest=$(mktemp -d)
cp "$src"/{check,compat,compact,paired}-*.json "$dest/"
python -m track_a_summary "$src" "$dest"
cmp "$src/summary.csv" "$dest/summary.csv"
```

## Measurement boundaries

- Intel i5-9400F, Linux 7.0.0-42-generic x86_64, Python 3.14.4, GCC 15.2, SQLite 3.46.1, NumPy 2.5.5, Zstd 1.5.7. Seed and Python hash seed 20261219. BLAS, MKL and OpenMP thread counts fixed at one. No OS cache flush. All benchmark processes inherited a CPU 2 affinity mask. Each phase ran one corpus at a time (ko, FiQA, en for the full series). CPU frequency and unrelated host load were uncontrolled.
- `before-*` and `after-*` contain the raw output of unchanged `live_bench` plus host metadata. Three rotating builds per mode, static FP32 native and live Zstd3 only, one first pass followed by four alternating warm passes. Seven committed marker edits including lookup. Live build includes analysis, postings and persistence. Open uses a separate process after imports, excludes query time and includes block reconstruction. RSS is absolute process memory after searching. No token counting. `summary.csv` gives medians for build, warm and total edit, single samples for fresh-process metrics.
- `paired-*` is supplemental. Six alternating pairs of fresh-process probes read the **same** v1 file created on main. `profile-before/after` times three materialized loads of the same file. Materialization changes memory pressure and lifetimes. Native ingestion includes hashing and posting updates. Finish includes word-pair sorting and deduplication. Previously recorded `profile-first` and `profile-radix` are development observations only. The first FiQA profile shared a core with the pilot. Do not use it for speed claims.
- The rejected H2 pilot and prefix files are unchanged from `ff69cc7` and are excluded from the sequential comparison. Set `RUN_H2=1` to repeat them. Each `pilot-*` run uses a temporary SQLite schema, FULL commits and level 3 checksums, one build per cell, including full analysis, training and native change calls. It checks every frame and times seven single-marker **appends to existing texts** with lookup, distinct from marker swaps in live_bench. Training samples up to 8,192 rows with a fixed seed. Skip training below 256 rows or twice the requested dictionary bytes. Every 64-document fallback used zero dictionary bytes. Pilot timings are exploratory and some overlap development work. `prefix-*` gives an optimistic storage bound with ASCII word prefixes omitted and non-ASCII words escaped. It counts dictionary and frames only. All rows round-trip.
- `compact-*` compares identical copies of a committed deletion state on the branch. Removal count is floor(N × fraction). No compaction exists on main. Stable mode uses the default `trim_tail=False`. Each mode reopens before rotating six warm passes. Fresh-process RSS excludes peak compaction memory. Time includes rewriting, native rebuild, capacity trimming, commit and VACUUM. Synthetic data uses 10,000 documents of 48 tokens and 1,000 three-token queries. The test uses the same seed at both deletion levels.
- `check-*` compares all ordered IDs and scores with both native and NumPy FP32 scoring, including old files, marker swaps, length changes, reopen and delete/append. The oracles read the same static contributions. Compaction compares both snapshots to the static native oracle with the appropriate ID mapping, and cross-checks that oracle against NumPy. Any mismatch aborts the run.
- `compat-v1.json` records six cross-version trials. The branch compacted a database with a fully deleted interior block and a deleted tail. The archived main code opened it, returned the same ranking, replaced a document and appended one. The branch reopened it and verified both changes. Both zlib and Zstd passed for stable, trimmed and dense IDs. The next IDs were 97, 96 and 64, respectively.

## API and recovery

- `compact()` returns `None` and keeps all slots. Fully deleted blocks remain compressed v1 BLOBs, including partial final blocks. Missing blocks or integer payloads are invalid. Rebuild any experimental file containing the integer sentinel from draft `ff69cc7` using the original texts and ID order. The wire format remains `indexpier-runs-1-32`. Both Python and C++ split runs on ASCII spaces only.
- `compact(trim_tail=True)` keeps surviving IDs and truncates deleted tail slots. Call `del texts[index.slots:]` immediately afterwards. Future appends can reuse the trimmed IDs.
- `compact(preserve_ids=False)` ignores `trim_tail` and returns a list mapping each new ID to its previous ID. Persist the mapping before reclaiming pages if you keep source texts separately.

```python
keep = index.compact(preserve_ids=False, vacuum=False)
# Save keep and the reordered texts durably before reclaiming pages.
texts = [texts[i] for i in keep]
index.vacuum()
```

Use an open handle on its owning thread, outside a transaction. All three options require booleans. Stale writers roll back and retain a readable snapshot. Call `open()` to refresh it. If reconstruction fails after replacing the in-memory index, the handle closes and SQLite rolls back the uncommitted rewrite.

SQLite runs VACUUM after commit. A SQLite error in automatic VACUUM emits a warning. A separate `vacuum()` propagates errors and leaves IDs unchanged. Deferring VACUUM removes the wait for page reclamation before receiving the mapping. A crash between commit and saving the mapping still needs an external recovery plan. Back up the original ID order before dense compaction.

## Results

Times are in milliseconds. MB denotes 1,000,000 bytes. All 29,791 queries across ko, FiQA and en matched the native and NumPy FP32 references in each of seven states. Both compaction workloads matched before and after reopening in all modes. The baseline suite passed 68 tests and the branch passed 81, with no skips.

### H1 · Faster open, joint target missed

The table compares main → branch for Zstd. The single fresh-process open fell 27.7% on ko, 50.7% on FiQA and 24.6% on en. Only FiQA reached 40%. The gate requires both ko and FiQA.

| Dataset | Open | Index MB | Build | Edit + lookup | Warm pass | Warm RSS MB |
|---|---:|---:|---:|---:|---:|---:|
| ko | 485.51 → 351.05 | 5.459 → 5.459 | 1516.15 → 1512.01 | 0.879 → 0.962 | 540.01 → 543.14 | 118.43 → 118.16 |
| fiqa | 1392.96 → 687.02 | 17.352 → 17.352 | 6327.72 → 6038.90 | 0.635 → 0.616 | 114.98 → 114.25 | 195.78 → 195.53 |
| en | 65.12 → 49.08 | 0.597 → 0.597 | 637.04 → 633.86 | 0.642 → 0.640 | 148.44 → 146.14 | 62.30 → 62.33 |

Korean median edit latency rose 9.4% and the warm pass took 0.6% longer. FiQA and en edits fell 3.1% and 0.3%, respectively. The English warm RSS rose by 28,672 bytes. The index sizes were unchanged. Treat small differences cautiously given sample counts and uncontrolled host load.

Six alternating pairs on the same database gave the same decision. Each cell reports the median open time and range.

| Dataset | Main | Branch | Median change |
|---|---:|---:|---:|
| ko | 466.61 (465.22–467.84) | 346.91 (344.15–354.99) | -25.7% |
| fiqa | 1406.38 (1396.83–1419.91) | 695.64 (690.78–697.87) | -50.5% |
| en | 64.89 (64.38–65.24) | 49.18 (49.08–49.39) | -24.2% |

The materialized Korean profile measured 132.32 ms for Python feature conversion before batching. Native ingestion still dominates after batching at 270.77 ms, including hashing, character expansion and posting updates. Decompression took 18.74 ms and finalization took 6.55 ms. FiQA finalization fell from 341.87 to 92.14 ms with stable counting passes over right-hand IDs. Loading caches and sorting scratch require temporary RAM.

### Apple M4 edit comparison

The archived Linux comparison used `d6ef152` and the pre-update Track A code. The Korean run used seven marker swaps. Median time through commit rose from 871.46 to 954.41 µs. Median first lookup rose from 7.86 to 8.54 µs. Each median is computed separately. These samples locate most of the delay before the lookup. They do not identify the cause on Linux.

The writer uses `UPDATE` for existing SQLite blocks and `INSERT` for new blocks. This avoids a delete and insert for an existing row. SQLite still commits each edit with `synchronous=FULL`. The v1 format, 32-row blocks, Zstd level 3 checksums and native scoring code are unchanged from `014ab6e`.

Two complete runs on an Apple M4 gave these pooled medians for one edit through commit and first lookup. The order is main (`m`, `d6ef152`), draft (`d`, `014ab6e`) and the updated writer (`u`). The percentage and p95 comparison use the draft as the baseline.

- KorQuAD measured 1.066 → 1.096 → 0.996 ms (−9.1% vs draft). The p95 fell from 1.400 to 1.349 ms.
- SQuAD measured 0.857 → 0.854 → 0.863 ms (+1.0% vs draft). The p95 rose from 1.074 to 1.125 ms. Both repetitions showed a small slowdown.
- FiQA measured 0.850 → 0.851 → 0.772 ms (−9.3% vs draft). The p95 fell from 1.397 to 1.242 ms.

For KorQuAD and FiQA the updated writer had a lower median than the draft in all 12 sweeps. The median first marker lookup on KorQuAD took 3.25 µs on the draft and 3.21 µs after the change. Most of the gain occurred during the write. A preliminary comparison with one process at a time showed larger timing variations, so the paired test rotates the version order per document. Removing the native vocabulary reservation also reduced some edit costs in a local probe, but it slowed Korean index loading. We kept the reservation. These measurements cover this Mac and this marker workload. The Linux edit result still needs a repeat with the updated writer.

The three processes take turns on **each document**. They use the same 128 distinct IDs from `live_bench.marks` and swap the two markers six times per ID. Each version takes each position once per direction. A fresh index is built per version and corpus. Each timed interval starts just before `replace()` and ends after the first top-7 marker lookup. It excludes process communication, prechecks and validation. The two runs give 1,536 timings per version and corpus, including repeated IDs. They are not independent document samples. The host used macOS 26.5.2 arm64, CPython 3.14.4, SQLite 3.53.0, Zstd 1.5.7 and snowballstemmer 3.2.1. CPU frequency, other applications and OS cache state were uncontrolled.

The worker checks old and new marker visibility on every edit. After six sweeps it checks every marker after reopening. It also compares ordered IDs and scores for all 29,791 queries before and after reopening and across the three versions (top 7 for QA and top 11 for FiQA). Each JSON line records one corpus in one run. The raw file stores `[edit, first lookup]` in ns, input checksums and ranking digests. No source passages are stored.

Run with the research environment active and the four data files from the reproduction steps above. To recompute the summary only, use the last command.

```bash
export PYTHONHASHSEED=20261219 PYTHONDONTWRITEBYTECODE=1
export VECLIB_MAXIMUM_THREADS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
work=$(mktemp -d)
for revision in d6ef152 014ab6e; do
    mkdir "$work/$revision"
    git archive "$revision" | tar -x -C "$work/$revision"
    (cd "$work/$revision" && python -m build_native --live)
done
python -m build_native --live
for run in 1 2; do
    python -m track_a_edits local-results "$work/d6ef152" "$work/014ab6e" > "$work/run-$run.jsonl"
done
cat "$work/run-1.jsonl" "$work/run-2.jsonl" | python -m track_a_edits --summary
python -m track_a_edits --summary < results/track-a/edits-m4.jsonl
```

### H2 · Dictionary rejected, historical pilot retained

The smallest FiQA pilot (64 rows and 112 KiB) used 15,048,704 bytes versus 17,351,680, saving 13.3%. Median edit plus lookup went from 0.514 to 0.886 ms (1.72×). Build went from 6.48 to 6.64 s (+2.5%). The same dictionary at 32 rows saved only 12.2% and cost 8.13 s to build. The smallest ko file saved 10.5% and build rose from 1.56 to 2.64 s. Even dropping prefixes and excluding all SQLite overhead left at least 14,069,502 FiQA bytes, above the 13,881,344-byte target. No production dictionary or v2 writer.

### H3 · Dense disk target met, warm-pass target missed

Triples show the deleted snapshot, default stable compaction and dense compaction. Compact time is one sample each for stable and dense mode.

| Dataset | Deleted | Index MB | Open ms | Warm pass ms | Warm RSS MB | Compact ms |
|---|---:|---:|---:|---:|---:|---:|
| ko | 50% | 5.466 / 2.950 / 2.804 | 189.53 / 191.11 / 186.50 | 466.79 / 476.26 / 364.93 | 92.70 / 92.69 / 92.68 | 248.28 / 283.14 |
| ko | 80% | 5.462 / 1.316 / 1.151 | 95.74 / 94.23 / 89.25 | 369.53 / 363.98 / 248.94 | 75.69 / 75.59 / 75.37 | 105.46 / 116.72 |
| synthetic | 50% | 1.287 / 0.666 / 0.645 | 47.01 / 46.25 / 45.13 | 10.39 / 10.45 / 7.53 | 57.07 / 57.04 / 56.91 | 45.04 / 55.15 |
| synthetic | 80% | 1.287 / 0.334 / 0.259 | 33.09 / 32.88 / 30.51 | 9.81 / 10.15 / 4.90 | 54.11 / 53.97 / 53.69 | 22.10 / 24.46 |

Changes below are relative to the same deleted file on the branch.

| Dataset | Deleted | Stable bytes | Stable warm | Dense bytes | Dense warm |
|---|---:|---:|---:|---:|---:|
| ko | 50% | -46.0% | +2.0% | -48.7% | -21.8% |
| ko | 80% | -75.9% | -1.5% | -78.9% | -32.6% |
| synthetic | 50% | -48.3% | +0.6% | -49.9% | -27.6% |
| synthetic | 80% | -74.1% | +3.4% | -79.9% | -50.1% |

At 80% deletion both dense files shrank by over 60%, but warm passes improved by only 32.6% on ko and 50.1% on synthetic. Default compaction preserved all 10,645 ko slots and 10,000 synthetic slots at both deletion levels. It made some warm passes slower. Fresh-process RSS moved by less than 0.5 MB.

A separate diagnostic rebuilt the 20% survivors and rotated six passes of each operation. Fewer slots still leave query analysis and scoring of surviving postings. Cache conditions differ from the compaction trial.

| Dataset | Analysis ms | Ranking prepared queries ms | Full queries ms |
|---|---:|---:|---:|
| ko | 88.84 | 155.16 | 251.84 |
| synthetic | 1.51 | 3.08 | 4.92 |

### Local sanitizer follow-up

A separate GCC build of `_live_native.cpp` used `-O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined -fno-sanitize-recover=all`. All 26 LiveIndex tests passed under ASan, UBSan and LSan with `PYTHONMALLOC=malloc` and `ASAN_OPTIONS=detect_leaks=1:halt_on_error=1`. The same build also passed 200 native create/load/finish/trim cycles. With the default Python allocator, LSan flagged 541,274 bytes at exit after the 26 tests. Importing NumPy alone also triggered an exit report (581,217 bytes). No reported allocation stack named `_live_native`. This control does not establish the cause of each allocation.
