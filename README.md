**IndexPier Bench**

**English** · <a href="./README.ko.md">한국어</a>

How much does it cost to find and send the right evidence to an AI model? IndexPier measures retrieval latency, prompt tokens, retained answer spans and index size. The experiments cover exact file search and ranked Korean passage retrieval. The two tasks use different success criteria.

**Start with the Korean report**

Open `research/2026-12-19.html` locally. It is a self-contained calculator. Change the monthly question volume or the price per million input tokens to estimate input spend. No API key, internet connection or document access is needed to view the results.

- On 18,573 questions from 770 source articles excluded from threshold selection, limiting evidence to the top five passages scoring at least 60% of the best BM25 score reduced mean input from 1,726.53 to 847.16 tokens. Annotated answer-span coverage went from 95.38% to 95.05%. The retriever already missed 859 source passages and the filter dropped 60 more.
- With those same questions, the median of three P95 retrieval-and-assembly measurements was 13.069 ms for SQLite FTS5 with five full passages and 0.444 ms for precomputed 64-bit scores with filtering. Including local token counting gave 13.605 and 0.839 ms. The two rankers returned identical top-five orderings in these trials. Filtering alone did not produce the speedup.
- The score index used 21.26 MB on disk, versus 8.98 MB for FTS5. In a separate 300-question probe, median process RSS growth from opening and using the ranker was 52.6 MiB versus 6.8 MiB. Higher startup cost was recovered after an estimated 50–57 queries at the measured mix. The workload assumes a static corpus with passages in memory.
- The comparison uses the same 10,645 candidate passages for each question. A separate 5,774-question development evaluation used a 70% cutoff selected earlier. We kept that result, including its failures. The notebook explains how the two evaluation sets relate.
- Eight additional questions had source text identical to passages used in earlier evaluations and 46 were repeated question strings within the sample. Excluding those 54 cases in a follow-up check left 18,519 questions, 50.95% fewer tokens and a 0.324 percentage point drop in span coverage. See `results/2026-12-19/split-audit.json`.
- The cost calculation uses an illustrative uncached input rate of USD 0.15 per million tokens. No model was called. Answer correctness, output tokens and generation latency are unmeasured.
- A literal-token scan is a separate benchmark. The largest observed file-scan speedup depends heavily on index reuse and the choice of a file or RAM baseline. These measurements do not establish a general 10,000× speedup.

**Verify existing measurements offline**

The reporting scripts use the standard library. Run from the repository root with Python 3.14 to match the recorded environment.

```sh
mkdir -p local-results
python3 -m research_check > local-results/summary.json
diff -u results/2026-12-19/summary.json local-results/summary.json
python3 -m render_report --check
python3 -m unittest -q
```

The check recalculates the paired results and uncertainty intervals from recorded per-question arrays. It cannot independently recover the text or verify fresh machine timings. `research/2026-12-19.md` gives the commands to repeat the measurements, including dataset download, input checksums, the order of configuration selection and the limitations. `research/references.md` lists papers and the source of each modeling choice.

**Repeat the Korean experiments**

Use an isolated Python 3.14 environment with SQLite FTS5. NumPy enables precomputed scoring and tiktoken enables prompt counts. The first tokenizer run downloads the encoding dictionary. `requirements-research.txt` pins the versions used. The source JSON and any generated passages stay outside version control.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements-research.txt
mkdir -p local-results
for split in train dev; do
  file="KorQuAD_v1.0_${split}.json"
  curl -fsSL --retry 2 "https://korquad.github.io/dataset/$file" -o "local-results/$file"
done
export TIKTOKEN_CACHE_DIR="$PWD/local-results/tiktoken"
.venv/bin/python -m impact_bench reserved local-results --policy gate60 > local-results/paired.json
.venv/bin/python -m unittest -q
```

The KorQuAD 1.0 input files are published by LG CNS at https://korquad.github.io/category/1.0_KOR.html under CC BY-ND 2.0 KR. Only numerical measurements and experiment code are included here. We used paragraph retrieval as our own task. This is not a submission to the official reading comprehension leaderboard.

**Run the original synthetic benchmark**

Use Python 3.10+ with SQLite FTS5. The synthetic benchmark requires no third-party packages. It creates a temporary corpus, checks every result against known file IDs and removes its own temporary files on exit. It never scans your documents.

```sh
python3 -m indexpier_bench --trials 1 --global-percent 0
python3 -m unittest -v
```

Run the seven policies across all query scopes and save the per-trial measurements.

```sh
mkdir -p local-results
python3 -m indexpier_bench --global-percent 0 25 50 75 100 --trials 3 --seed 20261219 --json > local-results/run.json
```

**What changes when one query can touch every folder?**

The following six-policy baseline predates the sliced layout. In this Apple M4 run, lazy indexing finished first when all queries named a folder. The first global query forced it to index every remaining folder. The Bloom filter had the lowest median total at 25% and 50% global queries. With every query global, full indexing spent more time on setup but finished the trace sooner than Bloom.

Median total milliseconds for a 60-query trace, including startup and any index builds.

```text
Global queries    0%     25%     50%     75%    100%
scan          138.13  829.02 1516.18 2171.71 2815.06
full          204.26  206.52  212.00  216.25  220.36
lazy           85.27  213.53  209.65  213.61  216.11
fixed4        109.30  662.58 1193.86 1843.33 2290.90
adapt4        135.64  697.79 1276.47 1802.33 2341.87
bloom         147.31  172.77  190.60  218.97  242.50
```

The six-policy run is in `results/macos-arm64-bloom.json`. It used Python 3.14.4 and SQLite 3.53.0, with three trials per condition and 5,400 verified searches. Small differences can be noise. The original five-policy measurements remain in `results/macos-arm64.json`.

**What Bloom saves**

Each identifier occurs in every folder, so a folder-level filter would rule out none of them. Instead, each file gets a 512-bit signature. For each distinct whitespace-delimited token, six 16-bit values from a 12-byte BLAKE2b digest select six bit positions modulo 512. A missing bit rules out a file. Candidates must pass an exact check against the original bytes.

Across 60 global searches, Bloom read 1,200 source files during the queries versus 120,000 for direct scanning. Building the filters still read every file once. Each global search also read all 20 filter files. The filters occupied 125 KiB versus 1,272 KiB for full FTS5. After setup, global query P95 was 1.74 ms for Bloom and 0.22 ms for full FTS5.

The timed trace only queries existing IDs. In a separate check of 900 absent IDs (`key100` through `key999`), 2,498 of 1,800,000 file checks passed the filter. One ID, `key330`, accounted for 1,998 candidates. Files share most of their vocabulary, so false positives can cluster. Exact verification returned zero matches for every absent ID.

**Policies**

- `scan` reads files directly in Python for every query.
- `full` builds a contentless SQLite FTS5 index for every folder before the first query.
- `lazy` builds each folder's index on first access and keeps it.
- `fixed4` prebuilds folders 0–3. This gives it an advantage during the first half of the local trace.
- `adapt4` tracks folder access over the last 12 queries. After each query it considers the four most frequent folders, favoring resident indexes on ties. It builds an index after at least three appearances and evicts a least-used index when full.
- `bloom` writes one binary file per folder up front and checks per-file signatures on every query.
- `sliced` stores one column of file IDs per Bloom bit and checks only the columns selected by the query.

Both four-folder policies scan any remaining folders in scope. The cap limits folder count, not bytes.

**Measurement protocol**

Each folder contains 100 files. Each file contains 300 sampled Korean words and one space-delimited ASCII identifier. Exactly one file per folder matches each query. Local queries cycle through folders 0–3 for the first 30 steps and 4–7 thereafter. A global query searches all 20 folders. The seed fixes the terms and which steps become global. Policy order is shuffled for each trial.

- `total_ms` includes setup, result validation and policy maintenance. Corpus generation and final cleanup are excluded.
- `setup_ms` measures prebuilding. `first_ms` includes setup plus the first query. `p95_ms` uses the nearest rank over 60 queries, including on-demand builds and excluding setup.
- `scans` counts source-file reads at query time, including candidate verification. It excludes setup and index reads.
- `builds` counts folder indexes built. `peak_db_bytes` measures the peak combined logical size of live SQLite or Bloom index files, excluding journals and memory.
- `bloom_checks` counts logical file signatures covered, including signatures tested together by column. `false_positives` (FP) counts candidates rejected by exact verification. Both counters are zero for other policies.

The runner reads every file once before measurement and uses fresh databases for each trial. This is a warm-cache experiment on exact identifiers. It does not measure natural-language relevance, incremental updates, cold starts after reboot, or AI token usage.

**100,000 files · Bloom filter sizes and probes**

On Apple M4, the original 64-byte, six-probe configuration used **84.4% less index space** than full FTS5. It built faster, but each lookup had to check every file signature. After setup, 60 global searches took 2.269 seconds with Bloom and 0.019 seconds with FTS5. The small gap in total time is workload-dependent.

Median of three trials per configuration. The FP column comes from a separate 10,000-ID audit. Timings cover the 60-query trace. Each column is summarized independently.

```text
Config   Disk MiB   Build s   Search s   Total s   P95 ms   Audit FP
fts5        39.13     9.355      0.019     9.373     0.35           -
32B/3        3.05     6.881      2.297     9.171    75.36   3.769008%
32B/6        3.05     6.833     10.151    16.985   123.51   4.005492%
32B/9        3.05     7.074     14.900    21.974   173.51   6.623556%
64B/3        6.10     6.867      2.308     9.200    60.97   0.599749%
64B/6        6.10     6.886      2.269     9.147    39.90   0.133451%
64B/9        6.10     7.021      2.249     9.270    39.65   0.190357%
128B/3      12.21     6.867      3.144    10.026    55.04   0.107037%
128B/6      12.21     6.908      3.120    10.047    55.09   0.000831%
128B/9      12.21     7.032      3.127    10.188    54.64   0.000170%
```

At 32 bytes, the nine-probe filter generated 348,742 false candidates in the timed trace, compared with 13,054 for three probes. Three IDs accounted for nearly 300,000 of those extra reads. At 128 bytes, nine probes produced no false candidates on the timed sample but still produced 1,699 in the broader audit.

The original 64-byte filter with six probes had 11 IDs for which more than half the corpus passed incorrectly. The 128-byte variants with six or nine probes had none. The broader audit illustrates why latency from the short trace alone is insufficient to choose filter parameters.

Raw data from the 1,800 verified timed searches is in `results/macos-arm64-100k.json`. The candidate counts are in `results/macos-arm64-100k-audit.json`. The test corpus and filter files are generated locally.

Run the size experiment independently of the original 2,000-file benchmark. The default creates 100,000 temporary files. To check compatibility first, use `--files-per-folder 60 --trials 1`.

```sh
mkdir -p local-results
python3 -m bloom_sweep --json > local-results/sweep.json
python3 -m bloom_audit local-results/sweep.json > local-results/audit.json
```

Omit `--json` for a terminal summary. The full experiment compares nine configurations with SQLite FTS5 over the same files. The order changes in each of three trials. Each trial starts with fresh indexes and uses the same global trace of 30 present and 30 absent identifiers. A present ID occurs once in each of the 20 folders. Every candidate from a Bloom filter is verified against the source bytes. A wrong result aborts the run.

Each file gets 32, 64 or 128 bytes. The three-probe filter uses the first three positions of the original six. The nine-probe filter adds three positions from a second BLAKE2b digest with personalization `extra`. These are bit probes, not nine independent digest computations.

**100,000 files · Does a different bit layout help?**

Bit-slicing cut search time from 1,002.0 ms to 41.9 ms for the same 60 global queries on this Apple M4. Mapping the row files alone took 981.9 ms. The bit-sliced and row filters both used 6,400,000 bytes and verified the same 2,018 candidate files per trace. SQLite FTS5 was fastest after setup.

```text
Layout       Build ms   Search ms    Total ms    P95 ms   Disk MiB
Row            3433.4      1002.0      4424.5     17.10       6.10
Mapped row     3531.2       981.9      4521.2     17.04       6.10
Bit-sliced     3539.5        41.9      3581.3      0.81       6.10
SQLite FTS5    4697.2         9.0      4706.5      0.16      39.13
```

Each column is a median over three shuffled trials. Compare timings within this run. The corpus and 60 query IDs match the earlier size sweep, but machine load and absolute timings vary between runs. The test verifies known answers and compares the ordered candidate IDs for every query across all three Bloom variants. Candidate collection and exact source checks are timed. Equality checks between runs happen afterward.

A row filter keeps the 512 bits of one file together. The sliced layout packs the same bit position across 5,000 files into a 625-byte column. A query intersects up to six columns per folder and reads the original files for the remaining candidates. Building this index uses blocks of up to 1,024 files. Both mapped layouts open a read-only mapping during setup. Short final bytes are padded when the folder size is not divisible by eight.

**Stress case.** A separate replay of the absent ID `key8647` from the previous audit made all three Bloom layouts open 99,936 files. All returned zero matches. Median sliced search time was 1,882.2 ms versus 1,848.8 ms for rows and 0.42 ms for FTS5. Changing the bit layout cannot remove the cost of verifying those candidates. This intentionally selected worst case is outside the 60-query trace.

```sh
mkdir -p local-results
python3 -m bloom_sweep --layouts 64 6 --json > local-results/layouts.json
python3 -m bloom_audit local-results/layouts.json
python3 -m bloom_sweep --layouts 64 6 --query-id 8647 --json > local-results/replay.json
```

The timed runs are in `results/macos-arm64-layouts-100k.json` and `results/macos-arm64-layouts-8647.json`. Use `--files-per-folder 63 --trials 1` for a quick layout check without the replay. The count-only audit for the 64-byte, six-probe layout matches `results/macos-arm64-100k-audit.json`.

**Interpreting the experiments**

- Timings come from real files. Setup includes reading the corpus to build indexes. Search includes candidate verification and result checks. File generation, the warm-up pass and cleanup are outside the timer. The total includes a small amount of loop overhead. The P95 column reports the median of three per-trial query percentiles.
- The separate audit recreates the seeded tokens in memory and transposes the filter bits into document sets. It intersects sets for each of 5,000 present and 5,000 absent IDs. This counts possible extra reads without timing or opening files. It verifies candidate counts against every timed Bloom query in every trial.
- FP rate is the number of incorrect candidates divided by the number of nonmatching file–query pairs. This differs from the share of incorrect final answers. `above_half` counts IDs with more than 50,000 incorrect candidates in the 100,000-file run.
- The toy vocabulary is shared across files. A query that collides with common words can produce many candidates at once. Repeating a trace measures timing variation, not the diversity of possible query terms. Treat these results as specific to this corpus, seed and workload.

**Do different Bloom mappings per folder reduce extreme false positives?**

The worst false-positive rate fell from 99.936% to 10.053% on 100,000 synthetic files. The original mapping remains the default. Splitting the mapping missed the 5% target, increased the count of queries above that threshold and made the standard trace slower.

```sh
python3 -m bloom_seeds --files-per-folder 63 --trials 1
mkdir -p local-results
python3 -m bloom_seeds --json > local-results/seeds.json
```

The reference run in `results/macos-arm64-seeds-100k.json` uses corpus seed 20261219. Mapping `null` is the original shared mapping. The primary comparison uses mapping 0, fixed before measurement. Both use 64 bytes per file, six probes and the same bit-sliced layout. In the split version, build and lookup prepend `indexpier/{mapping}/{folder}/` to each token before hashing. The synthetic folder ID is stable. Real deployments would need persistent IDs or an index rebuild when the mapping changes.

```text
Metric                                Shared      Per folder (0)
Logical index bytes                6,400,000           6,400,000
Pooled FP rate                      0.13345%            0.18348%
99.9th percentile FP rate            99.865%              5.120%
Highest FP rate                      99.936%             10.053%
IDs above 5% FP                           11                 118
Source reads per trace                 2,018              12,035
Median time for 60 queries            126.19 ms           470.11 ms
Median query P95                        4.28 ms            15.14 ms
```

The audit checks 5,000 present and 5,000 absent IDs per mapping. Pooled FP divides false candidates by 999,900,000 nonmatching file–ID pairs. For a single ID the denominator is 99,980 files when present and 100,000 when absent. The measured false positives are extra source reads. Each timed query also checks the final IDs after source verification.

The 60-query trace is the same as the layout experiment. Three paired trials alternate execution order and exclude setup from query timings. Two stress IDs selected by the audit were replayed separately against both indexes. On the original worst ID, `key8647`, false candidates dropped from 99,936 to 58. On the new worst ID, `key6210`, they rose from zero to 10,053. Folders 13 and 16 accounted for 4,998 and 4,989 of these, respectively. Nearly identical vocabularies still cause correlated matches within each folder.

As a sensitivity check, mappings 0–4 were also evaluated with each mapping's folder-zero prefix shared by all folders. Across those five matched controls, worst FP ranged from 99.920% to 99.963% shared and from 9.997% to 10.121% split. Only the original and split mapping 0 were timed. The corpus and trace are synthetic and highly repetitive. These figures do not predict latency on arbitrary documents.

**Related work**

COBS describes the shared bit positions used to query many signatures at once. This experiment keeps that property within each folder. RAMBO uses different functions across repeated tables for multiple-set membership. Our implementation partitions by folder and stores each file once. Neither paper supplies the measurements above.

- COBS, section on bit-sliced signatures — https://arxiv.org/abs/1905.09624
- RAMBO, independent tables — https://arxiv.org/abs/1910.02611

**Research log · 2026-12-19**

See `research/2026-12-19.md` for the Korean lab notebook, reproduction commands and failures. Raw trial data live under `results/2026-12-19/`. Splitting 5,000-document folders into 1,000-document groups kept the worst observed false-positive rate below 3.1% across five mappings. On mapping 0, median P95 increased from 7.07 to 19.20 ms despite a lower total query time. The earlier experiments remain unchanged.
