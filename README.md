**IndexPier Bench**

When does building a file index pay off? This benchmark measures five ways to search the same 2,000 synthetic documents. Change how often a query spans every folder to see what happens to total time, first response and disk usage.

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

In the included Apple M4 run, lazy indexing built eight folder databases for a local-only trace. The first global query forced it to build every remaining database. Even at 25% global queries, its peak disk use reached the same 1,272 KiB as building all indexes up front.

Median total milliseconds for a 60-query trace, including startup and any index builds:

```text
Global queries      0%      25%      50%      75%     100%
scan            136.14   804.38  1448.32  2071.67  2745.09
full            201.23   206.73   209.15   210.58   214.59
lazy             82.15   203.87   207.10   212.04   213.09
fixed4          107.22   647.84  1170.99  1675.30  2207.63
adapt4          133.15   693.19  1260.19  1796.75  2252.82
```

Raw measurements are in `results/macos-arm64.json`. The run used Python 3.14.4 and SQLite 3.53.0, with three trials per condition and 4,500 verified searches. Small timing differences can be noise. A low total can hide a slow first query.

**Policies**

- `scan` reads files directly in Python for every query.
- `full` builds a contentless SQLite FTS5 index for every folder before the first query.
- `lazy` builds each folder's index on first access and keeps it.
- `fixed4` prebuilds folders 0–3. This gives it an advantage during the first half of the local trace.
- `adapt4` tracks folder access over the last 12 queries. After each query it considers the four most frequent folders, favoring resident indexes on ties. It builds an index after at least three appearances and evicts a least-used index when full.

Both four-folder policies scan any remaining folders in scope. The cap limits folder count, not bytes.

**Measurement protocol**

Each folder contains 100 files. Each file contains 300 sampled Korean words and one space-delimited ASCII identifier. Exactly one file per folder matches each query. Local queries cycle through folders 0–3 for the first 30 steps and 4–7 thereafter. A global query searches all 20 folders. The seed fixes the terms and which steps become global. Policy order is shuffled for each trial.

- `total_ms` includes setup, result validation and policy maintenance. Corpus generation and final cleanup are excluded.
- `setup_ms` measures prebuilding. `first_ms` includes setup plus the first query. `p95_ms` uses the nearest rank over 60 queries, including on-demand builds and excluding setup.
- `scans` counts file reads during direct search. `builds` counts databases built. `peak_db_bytes` sums live database file sizes after commits, excluding journals and memory.

The runner reads every file once before measurement and uses fresh databases for each trial. This is a warm-cache experiment on exact identifiers. It does not measure natural-language relevance, incremental updates, cold starts after reboot, or AI token usage.
