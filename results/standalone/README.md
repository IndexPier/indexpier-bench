**IndexPier · Search speed and memory**

English · <a href="README.ko.md">한국어</a> · <a href="../../research/standalone.html">Offline report</a>

Use `Index` to edit the collection. Use `Snapshot` when several processes can
search a fixed version. The export takes extra time, memory and disk space.
Keep a running reader open if the application can reuse it.

**One million short documents**

Each process opened a completed index and ran the same 768 queries. The
figures below show median resident memory after the pass, the duration of
the pass and file size. Opening the index took additional time.

- IndexPier editable used **491.6 MB**, took 30.2 ms and stored 31.0 MB.
- IndexPier read-only used **76.4 MB**, took 36.0 ms and stored 60.8 MB.
- Apache Lucene used **225.2 MB**, took 165.8 ms and stored 22.3 MB.
- Tantivy used **61.9 MB**, took 42.6 ms and stored 29.4 MB.
- SQLite FTS5 used **52.4 MB**, took 2,083.1 ms and stored 76.1 MB.

The read-only version used 84.5% less resident memory than the editable
version on this pass. Across 11 collections, the reduction ranged from 6.5% to 84.5%.
Tantivy and FTS5 used less memory than read-only IndexPier on all 11.
The editable reader took 1,509.4 ms to open. The read-only reader took 16.6 ms.
The operating system could reuse cached file data.

The read-only export took 2.08 s after the build. That process peaked at
603.0 MB, including the benchmark libraries and the editable index. The two
files together used 91.8 MB. The read-only file can serve queries on its own.
An edit requires a new export. Search memory does not predict build memory.

**Folder commands on one million passages**

The comparison above uses the Python API at `aa2c849`. We ran a separate
test on the IndexPier CLI. Each CLI version indexed 1,000 generated files.
Each file contained 1,000 passages. Each passage had one synthetic document
on its first line and 31 empty lines. The CLI also saved paths and previews.

We compared 0.1.0a3 (`bc337b2`) with 0.1.0a4 (`fdbef33`). We alternated
which version ran first in each pair. The figures are medians of four
runs per version. See <a href="cli.csv">cli.csv</a> for all eight commands.

- Initial index creation went from **972.6 MB to 71.5 MB** peak RSS, down
  92.6%. Elapsed time fell from 8.47 s to 7.58 s.
- A refresh with no changes went from 901.0 MB to 55.7 MB. A refresh with
  one replacement, one deletion and one insertion also went from 901.0 MB
  to 55.7 MB. The status command went from 489.0 MB to 52.8 MB.
- In 0.1.0a4, `freeze` peaked at 517.8 MB and took 4.24 s. One process ran
  768 searches in 1.31 s with `--db` or 0.20 s with `--snapshot`. Peak RSS
  was 490.4 MB or 77.1 MB respectively. The files used 274.5 and 218.8 MB.

The earlier CLI built a full inverted index in RAM during the scan and
discarded it on exit. Both versions rebuild it when an editable search
process starts. The new scan writes analyzed terms and location records
as it reads each file. It tracks deleted passages with one byte per slot
and stages changed terms in a temporary SQLite table. Allow disk space for
that table. The optimization does not reduce the memory needed to export.

Each measurement covers a new process from launch to exit, including I/O
and JSON output. A fresh parent reads `getrusage(RUSAGE_CHILDREN)` for its
only child. The test moves the source and database before snapshot search.
It compares full results, including ranks, scores, paths, lines and previews.
All eight runs produced the same digest after excluding the temporary root.
The final four queries check edit visibility in the editable database.
The CLI uses zlib. Its process peak and the reader RSS above measure
different workloads.

**Where this result changes**

- The main runs used installed Python packages without cached bytecode.
  A second virtual environment had precompiled packages (`.pyc` files).
  After the same 768 queries on a million documents, RSS was 479.4 MB
  for the editable reader, 64.9 MB for the read-only reader, 215.4 MB
  for Lucene, 44.7 MB for Tantivy and 36.8 MB for FTS5.
  The order stayed the same. Compare <a href="compiled.csv">compiled.csv</a>
  with <a href="memory.csv">memory.csv</a>. The interpreter and package
  versions matched. Installation tools and trial times differed.
- A separate run kept each reader open for 24,576 searches. From the first
  768 queries to the end, the editable reader grew from 491.5 to 503.3 MB.
  Read-only IndexPier went from 76.1 to 83.9 MB. Lucene went from 232.8 to
  392.6 MB, Tantivy from 62.0 to 65.7 MB and FTS5 from 52.8 to 55.2 MB.
- In the first test, three more queries matched every document.
  After `request`, `system audit`
  and `cache retry log`, RSS reached 144.6 MB for the read-only reader. The
  editable reader used 511.8 MB. Lucene completed the three individual queries
  in 0.87, 2.70 and 4.50 ms at the median. Both IndexPier modes took longer.
- With two simultaneous processes, the median sum of RSS was 974.7 MB for
  editable IndexPier and 152.0 MB for read-only IndexPier. This sum can
  count shared pages twice. It is not a measure of unique physical memory.
- FiQA has 57,638 financial passages and 648 test queries. The editable
  reader used 187.0 MB and took 75.8 ms. The read-only reader used 73.9 MB
  and took 332.9 ms. Tantivy used 56.2 MB and took 320.2 ms.
- The read-only reader completed the first pass faster than Tantivy on the
  three synthetic sizes and all five QA collections. Tantivy completed it
  faster on FiQA, SciFact and ArguAna.
- Across 36,182 questions in five languages, the same prompt selection
  rule used 21,814,121 input tokens with IndexPier and 22,951,257 with
  Lucene or Tantivy. IndexPier retained the labeled answer span in 34,211
  prompts, compared with 33,998. On Spanish SQAC, IndexPier retrieved the
  source in the top ten for 88.22% of questions. Lucene reached 88.32%.
  No model generated answers. The cost calculator uses a price you supply.

**What the initial 638 MB measured**

The first build and search ran in one process. RSS rose from 119,750,656
to 757,465,088 bytes. The **increase** was 637,714,432 bytes. Median growth
over four trials was 629.7 MB at `6d02426` and 453.4 MB at `a6d7e51`.
In the final run at `aa2c849`, median growth was 457.4 MB. The median
total after the pass was 576.9 MB.
An isolated reader at these two revisions used 659.5 MB and 491.0 MB
respectively. See <a href="history.csv">history.csv</a> and the two source
files in `history/`. The first 12 rows in each file are editable build trials.
The last four rows contain reader trials.

The editable index now stores singleton postings inline. A posting identifies
a document and its term frequency. The engine computes scores only for queried
terms. The read-only version also stores differences between sorted posting
values and splits large lists of adjacent words. It fetches terms on demand
and evicts the least recently used terms after a query. Its 16 MiB cache
target excludes query buffers, SQLite, code and other runtime data.

**How to read the records**

- <a href="memory.csv">memory.csv</a> covers 11 collections and 5 configurations.
  Each record in `readers/` has three new reader processes. The writer closes
  before the readers start. Each reader has queries but no original corpus.
  `rss_baseline` precedes imports. `rss_ready` includes engine dependencies
  and the JVM for Lucene. `rss_open` follows open. `rss_warm` follows one
  query pass. `warm_minus_ready` is the median of paired differences.
  A process can release pages, so the difference can be negative.
  `peak_bytes` is the high-water mark through the pass. The extra common
  queries on one million documents have separate measurements. The timer
  includes Python calls, query analysis, ID extraction and bounds checks.
- <a href="sustained.csv">sustained.csv</a> follows a single reader through
  32 batches of 768 queries on one million documents. Each batch uses the
  same query families and a new seed, starting at 20261219. Terms can recur.
  The three extra common queries are excluded. Each checkpoint shows the
  median of three runs. The cumulative time sums the timed batches in each
  run before taking the median. It excludes input parsing and RSS sampling.
- <a href="concurrent.csv">concurrent.csv</a> uses one or two reader processes.
  Each reader runs 96 warm-up queries and waits. The clock starts when
  the parent releases the readers. It stops after the last reply. Each reader
  handles a permutation of all 768 queries. The test includes Python calls,
  ID extraction, result checks and synchronization. Each setting has three trials.
- <a href="m4/summary.csv">m4/summary.csv</a> covers 48 fresh processes.
  Four seeds rotate four editable engines at 10,000, 100,000 and 1,000,000
  documents. Build time includes text generation and analysis. The process
  keeps the writer and benchmark imports. It performs 96 warm-up queries,
  768 timed searches and 12 insert, replace and delete cycles. An edit
  includes commit, refresh and the first lookup. Each lookup checks visibility.
  Percentiles pool 1,024 search times per family and configuration. Serial
  throughput divides the query count by the sum of timed calls. The reader
  and writer tests have different timers and memory baselines.
- <a href="quality.csv">quality.csv</a> covers SQuAD, reserved KorQuAD,
  XQuAD Chinese, JaQuAD, Spanish SQAC and FiQA. Recall@10 averages the
  fraction of relevant documents retrieved per query. nDCG@10 weights
  higher ranks more heavily. The five QA collections use the labeled source
  passage. FiQA uses binary test judgments. Prompt counts use the top seven
  hits, `adaptive7` and `o200k_base`. The quality process retains source text
  and uses multiple collections. Use the separate reader test for memory.
- <a href="parity.jsonl">parity.jsonl</a> records ordered ID and score checks
  for 38,536 questions in eight collections. The reference is the engine at
  `1662530` in this repository. The test compares it with both installed
  IndexPier modes after loading the old database, editing it, reopening it
  and building a new database. It compares seven hits for QA and eleven
  for SciFact, ArguAna and FiQA. Source hashes identify the inputs.
  Repeating the same checks at `fdbef33` produced identical records.

All memory and disk figures use bytes. One MB is 1,000,000 bytes.
`ps` reports resident pages. `getrusage` reports the process peak.
RSS can include shared libraries and mapped pages. It excludes unmapped
operating system caches. The test records logical file sizes. Snapshot export
and index size are single observations for each reader build.

Each generated document has 16 terms and a unique identifier. The three
families have 256 queries each. They look up an identifier, a team and
issue, or a zone and file. The last OR query covers about 1.65% of the
one-million-document corpus. The speed test checks the first ID for the
first two families. It checks result validity for the last family. It does
not require identical rankings across different engines.

All engines return up to ten IDs. IndexPier uses its own ranking rule with
word adjacency and CJK features. The controls use their own BM25 scorers.
Lucene runs through JPype with a 128 MiB initial heap, a 1 GiB heap limit
and query caching off. Tantivy has one writer thread. FTS5 uses
`contentless_delete=1` and full synchronization. The editable IndexPier
index uses Zstandard. Engine defaults, runtimes, page caches and background
work on the Mac can change results. There was no CPU pinning or cache flush.
These are local API comparisons on one computer.

**Reproduce the results**

To check the records and regenerate the report, run from the repository
root. This step uses Python 3.10 or later and the standard library.

```sh
python3 -S -m unittest -q test_standalone
mkdir -p local-results
out=$(mktemp -d "$PWD/local-results/check.XXXXXXXX")
python3 -S -m standalone_report results/standalone "$out" --html "$out/report.html"
cmp "$out/report.html" research/standalone.html
```

For new trials use little-endian CPython 3.14 with SQLite FTS5 and Zstandard,
a C11 and C++17 toolchain, JDK 25 and a matching `JAVA_HOME`.
The commands below use a sibling checkout of IndexPier/indexpier. Both
repositories must contain the referenced commits. You need access to the
private repositories. The reference commit is on the head branch of PR 1.

```sh
set -e
mkdir -p local-results
run=$(mktemp -d "$PWD/local-results/standalone.XXXXXXXX")
python3.14 -m venv "$run/env"
py="$run/env/bin/python"
mkdir "$run/core" "$run/old"
git cat-file -e 166253001e27249b26352fb3c595bb7ba6fba594^{commit} 2>/dev/null || git fetch origin refs/pull/1/head
git -C ../indexpier archive aa2c849ce9e0d4f8a6160bc05f2bd7e5cdd2db43 | tar -xf - -C "$run/core"
git archive 166253001e27249b26352fb3c595bb7ba6fba594 -- build_native.py _impact_native.c _live_native.cpp live_index.py text_analysis.py | tar -xf - -C "$run/old"
"$py" -m pip install --no-compile -r requirements-comparison.txt JPype1==1.8.1 "$run/core"
(cd "$run/old" && "$py" -m build_native --live)
export PATH="$JAVA_HOME/bin:$PATH"
export PYTHONHASHSEED=20261219 PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export TIKTOKEN_CACHE_DIR="$PWD/local-results/tiktoken"
"$py" -m standalone_memory snapshot 10000 --trials 1
```

Follow <a href="../../research/languages.md">the language data instructions</a>
and <a href="../../research/efficiency.md">the Spanish test instructions</a>.
Use `local-results` for `dev-v1.1.json`, both KorQuAD v1.0 files,
`xquad.zh.json`, `jaquad.json` and `sqac-test.json`. Keep `scifact.zip`,
`arguana.zip` and `fiqa.zip` intact in that folder. See
<a href="../../research/live-index.md">the existing download commands</a>
for BEIR and Lucene Core 10.6.1. The runner checks the JAR against
`live_compare.JAR_HASH`. The first token count can download a dictionary.

```sh
jar="$PWD/local-results/lucene-core-10.6.1.jar"
"$py" -m standalone_suite "$run/result" --jar "$jar" --data "$PWD/local-results" --reference "$run/old"
"$py" -m standalone_report "$run/result" "$run/result" --html "$run/report.html"
```

The suite creates a new directory. It does not rerun historical revisions.
Use `standalone_memory` for one reader configuration, `standalone_run`
for editable engines or `standalone_quality` for one engine on all six
relevance tests. Run them with `--help` for the arguments.

To repeat the second installation condition after the main runs, compile the
packages in that virtual environment. This changes the environment for future
runs. The original records stay in `readers/`.

```sh
"$py" -m compileall -q "$("$py" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
mkdir "$run/result/compiled"
for engine in indexpier snapshot lucene tantivy fts5; do
    "$py" -m standalone_memory "$engine" 1000000 --jar "$jar" > "$run/result/compiled/$engine-1000000.json"
done
"$py" -S -m standalone_report "$run/result" "$run/result" --html "$run/report.html"
```

**Repeat the CLI test**

This test needs neither the public datasets nor a JVM. Start at the
repository root with the sibling engine checkout. These commands use
CPython 3.14 and the same C++ build tools as the API test.

```sh
set -e
mkdir -p local-results
cli=$(mktemp -d "$PWD/local-results/folder.XXXXXXXX")
for rev in bc337b25f9397dda9322cb4f96a4f089ffec71ef fdbef3349e788faaadb987f3a46025924e38c3ed; do
    dir="$cli/$rev"
    mkdir "$dir"
    git -C ../indexpier archive "$rev" | tar -xf - -C "$dir"
    python3.14 -m venv "$dir/env"
    "$dir/env/bin/python" -m pip install --no-compile snowballstemmer==3.2.1 pathspec==1.1.1 "$dir"
done
export PYTHONHASHSEED=20261219 PYTHONDONTWRITEBYTECODE=1
python3.14 -S -m standalone_cli "$cli/cli" \
  "$cli/bc337b25f9397dda9322cb4f96a4f089ffec71ef/env/bin/indexpier" \
  "$cli/fdbef3349e788faaadb987f3a46025924e38c3ed/env/bin/indexpier"
python3.14 -S -m standalone_report "$cli" "$cli" --cli-only
```

Use `--size 10000` for a smaller run. To include the CLI section in a new
API report, put the eight JSON files in `cli/` under that result directory
and run `standalone_report` again.
