**IndexPier Bench**

When does building a file index pay off? This benchmark measures six ways to search the same 2,000 synthetic documents. Change how often a query spans every folder to see what happens to total time, first response and disk usage.

**Run it locally**

Use Python 3.10+ with SQLite FTS5. The benchmark requires no third-party packages. It creates a temporary corpus, checks every result against known file IDs and removes its own temporary files on exit. It never scans your documents.

```sh
python3 -m indexpier_bench --trials 1 --global-percent 0
python3 -m unittest -v
```

To reproduce the full experiment and save the per-trial measurements:

```sh
mkdir -p local-results
python3 -m indexpier_bench --global-percent 0 25 50 75 100 --trials 3 --seed 20261219 --json > local-results/run.json
```

**What changes when one query can touch every folder?**

In this Apple M4 run, lazy indexing finished first when all queries named a folder. The first global query forced it to index every remaining folder. The Bloom filter had the lowest median total at 25% and 50% global queries. With every query global, full indexing spent more time on setup but finished the trace sooner than Bloom.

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

Both four-folder policies scan any remaining folders in scope. The cap limits folder count, not bytes.

**Measurement protocol**

Each folder contains 100 files. Each file contains 300 sampled Korean words and one space-delimited ASCII identifier. Exactly one file per folder matches each query. Local queries cycle through folders 0–3 for the first 30 steps and 4–7 thereafter. A global query searches all 20 folders. The seed fixes the terms and which steps become global. Policy order is shuffled for each trial.

- `total_ms` includes setup, result validation and policy maintenance. Corpus generation and final cleanup are excluded.
- `setup_ms` measures prebuilding. `first_ms` includes setup plus the first query. `p95_ms` uses the nearest rank over 60 queries, including on-demand builds and excluding setup.
- `scans` counts source-file reads at query time, including candidate verification. It excludes setup and index reads.
- `builds` counts folder indexes built. `peak_db_bytes` measures the peak combined logical size of live SQLite or Bloom index files, excluding journals and memory.
- `bloom_checks` counts file signatures tested. `false_positives` (FP) counts candidates rejected by exact verification. Both counters are zero for other policies.

The runner reads every file once before measurement and uses fresh databases for each trial. This is a warm-cache experiment on exact identifiers. It does not measure natural-language relevance, incremental updates, cold starts after reboot, or AI token usage.
