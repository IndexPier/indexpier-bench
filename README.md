**IndexPier Bench**

**English** · <a href="./README.ko.md">한국어</a>

IndexPier Bench compares **file search time, input tokens and estimated cost** for AI applications. It runs locally.

- **When does an index save time?** The file test compares direct scans with indexed searches. The total time includes the time to build the index.
- **How much evidence does the prompt need?** The prompt test estimates cost from the token count. It checks whether the prompt still contains the answer.
- **How does the language affect search?** The <a href="./research/languages.md">four-language comparison</a> checks how often the search finds the source passage. It also measures time and token use.
- **Can a search be 10,000 times as fast?** The <a href="./research/efficiency.md">comparison with ripgrep, SQLite FTS5, BM25S and Tantivy</a> separates repeated scans, indexed lookups and passage ranking.
- **What happens after an edit?** The <a href="./research/live-index.md">live index test</a> measures the time from one edit to the first matching result and post-delete compaction. The <a href="./research/live-index.html">Apple M4 offline report</a> also compares Lucene, Tantivy and SQLite FTS5.

<a href="./docs/architecture.svg"><img src="./docs/architecture.svg" alt="The file test measures index build time and search time. It checks file IDs. A separate test compares input tokens, estimated input cost and answer coverage."></a>

The tests run independently. They use generated data or the files you specify. They do not call an AI model.

**Results on an Apple M4**

- **IndexPier 0.1.0a5** · All 204 release trials passed. With a 32 MiB limit in a Linux VM, the compact reader took 3.33 s for 38,536 warm queries. With a 64 MiB limit, mapped was fastest of the two at 2.05 s. On macOS the editable reader was fastest for repeated search. See the <a href="./research/mapped-release.md">release results, disk use and verification steps</a>. Get the <a href="https://github.com/IndexPier/indexpier">engine</a>.

- **Search with a memory limit** · Under a 64 MiB Linux cgroup limit, the read-only IndexPier prototype took 1.113 s for 38,536 warm queries. PISA MaxScore took 3.614 s. Under 256 MiB, editable IndexPier took 0.885 s and Lucene through JPype took 8.584 s. At 32 MiB, PISA was faster on FiQA than either prototype. These medians cover eight separate indexes in an offline VM on the M4. See the <a href="./research/budgets.html#en">interactive comparison</a> and <a href="./research/budgets.md">method, failures and limits</a>.
- **Index load time and memory** · We opened the same files with two builds in six paired rounds. Total open time for eight editable indexes fell from 746.1 to 453.5 ms. The largest median process RSS after warmup fell from 169.7 to 126.6 MiB. All 38,536 public queries returned the same ranked IDs and scores. See the <a href="./research/reopen.html#en">results and new engine comparison</a> and <a href="./research/reopen.md">method and limits</a>.
- **Earlier engine comparison on five QA and three BEIR collections** · The median warm pass covered 38,536 queries. IndexPier took 1.385 s, PISA MaxScore 5.622 s, Tantivy 6.245 s, Lucene 9.638 s and standalone IResearch 14.521 s. These times include text analysis and Python calls. IndexPier took longer to open and used more memory than PISA MaxScore. Compare relevance and token use in the <a href="./research/native-rivals.html#en">offline report</a>. See the <a href="./research/native-rivals.md">versions, source changes and procedure</a>.
- **Editable index** · For eight public collections, the Zstandard version cut total index size from 89.37 MB to 30.13 MB. A warm pass took 1.33 s instead of 1.64 s. For all 38,536 queries, the top IDs and scores matched a fresh static index in each of five states. The Korean index took longer to reopen (0.47 s versus 0.14 s).
- **First session** · With 300 distinct terms, a new four-thread RAM index took 132 ms for Korean files and 237 ms for English files. The times include all searches. In-memory SQLite FTS5 took 531 ms and 660 ms. A ripgrep batch took 299 ms and 688 ms. The OS could reuse file data.
- **File paths** · For 60 terms in 100,000 generated files, ripgrep took 177.78 s with one scan per term. A running IndexPier worker took 0.483 ms. This exceeds 10,000× only for some comparisons with repeated scans. With setup, the worker took 6.10 s (29.1×). One ripgrep batch took 3.20 s.
- **Two indexes** · After setup, the in-process IndexPier reader was 24.8 to 69.3 times as fast as memory-mapped SQLite FTS5. Both returned the same paths for 60 terms in each of three collections.
- **AI input** · For 34,272 questions in four languages, IndexPier took 0.730 s for search and prompt assembly. BM25S with Numba took 1.179 s. With the same selection rule, IndexPier used 4.73% fewer input tokens and kept answer spans for 229 more questions. In a separate Spanish test, it lost three hits overall.

Download the <a href="./research/efficiency.html">offline calculator</a> and open it in a browser. Change the price, reference system or setup option. See the <a href="./research/efficiency.md">test conditions and commands</a> before you use the results.

**Linux x86_64 follow-up · LiveIndex**

A separate single-core sequential run on Linux x86_64 (Intel i5-9400F, CPU 2) verified C++ batch loading on `open()` and transactional compaction (`compact()` and `vacuum()`) while keeping bidirectional v1 file compatibility. Fresh-process open time fell 50.7% on FiQA (1,392.96 to 687.02 ms) and 27.7% on Korean (485.51 to 351.05 ms, below the 40% target, with +9.4% single-edit latency). After 80% deletions, compaction reclaimed 74.1% to 79.9% of disk space, while dense-ID warm searches fell 32.6% to 50.1% (below the 60% target); a shared Zstd dictionary pilot saved at most 13.3% at 1.72× edit latency and was rejected. All 26 LiveIndex tests passed under GCC 15.2 ASan, UBSan and LSan with zero errors or leaks. See the <a href="./research/live-index.md">live index note</a> and <a href="./results/track-a/README.md">Track A records</a>.

**Run the file search test**

The default test creates 2,000 temporary files in 20 folders. Seven methods search for the same terms. The test checks each result against the expected file IDs. It removes the temporary files when it stops.

The test requires Python 3.10 or later with SQLite FTS5. It uses only the standard library.

Run the test from the repository root.

```sh
python3 -m indexpier_bench --trials 1 --global-percent 0
python3 -m unittest -v
```

Each query in this example searches one folder. The output shows setup time, total time and the number of file reads.

**Why setup time matters**

A separate test used 100,000 files in 20 folders. Each of the 60 queries searched all folders. These times are the medians of three trials on an Apple M4.

- **After setup**, SQLite FTS5 took 9.0 ms. The bit-sliced index took 41.9 ms.
- **With setup**, SQLite FTS5 took 4,706.5 ms. The bit-sliced index took 3,581.3 ms.

Each time you reuse the index, the average setup time per search decreases. The <a href="./results/macos-arm64-layouts-100k.json">trial records</a> show both times.

<details>
<summary><strong>How a bit-sliced Bloom filter selects files</strong></summary>

A Bloom filter uses bits to identify files that can contain a search term. Each file has a set of bits called a signature. If a necessary bit is zero, the file cannot contain the term.

The bit-sliced index puts the same bit from each file in one column. The search reads the columns for the query. It checks the source text only for files with a 1 in every selected column.

<a href="./docs/bit-sliced.svg"><img src="./docs/bit-sliced.svg" alt="For key552, six columns select files 39, 552 and 4106 in folder 0. Only file 552 contains the ID."></a>

For `key552`, the filter selected three files in folder 0. Only file 552 contained the ID. Files 39 and 4106 were **false positives**. Each false positive costs one extra file read.

The diagram shows six files from a separate check with 5,000 files in folder 0. It uses seed `20261219`, 64 bytes per file and six bit positions. The check is separate from the 60 timed queries.

</details>

**File search experiments**

<details>
<summary><strong>1. How often does a query search all folders?</strong></summary>

A local query searches one folder. A global query searches all 20 folders. Each folder has 100 files. Each file contains 300 Korean words and one ID such as `key007`. Each query in this test matches one file in each folder that it searches.

**The seven methods**

- `scan` reads each file in the search area for each query.
- `full` builds a SQLite FTS5 index for each folder before the first query. The index does not store the file text.
- `lazy` builds the index for a folder at first use. It keeps the index for later queries.
- `fixed4` builds indexes for folders 0 to 3 before the first query.
- `adapt4` counts access to each folder in the last 12 queries. After each query, it selects the four folders with the most uses. If counts are equal, it gives priority to folders that already have an index. A folder needs at least three uses to get an index. If all four slots are full, the program removes an index with the lowest count.
- `bloom` writes one file of signatures per folder before the first query. It checks each signature in the search area.
- `sliced` reads the columns for the query from each folder in the search area.

Both `fixed4` and `adapt4` read the files directly in folders without an index. The limit of four applies to folders. The size of each index can change.

**Query order**

For the first 30 queries, local searches cycle through folders 0 to 3. This gives `fixed4` an initial advantage. The next 30 queries use folders 4 to 7 for local searches. A seed sets the search terms and the positions of the global queries. The program changes the order of the methods in each trial.

To save results for all seven methods, run these commands.

```sh
mkdir -p local-results
python3 -m indexpier_bench --global-percent 0 25 50 75 100 --trials 3 --seed 20261219 --json > local-results/run.json
```

**Results for six methods**

We measured these six methods before we added `sliced`. The values show the median total time in milliseconds for 60 queries on an Apple M4. The total includes setup and index builds.

```text
Global queries    0%     25%     50%     75%    100%
scan          138.13  829.02 1516.18 2171.71 2815.06
full          204.26  206.52  212.00  216.25  220.36
lazy           85.27  213.53  209.65  213.61  216.11
fixed4        109.30  662.58 1193.86 1843.33 2290.90
adapt4        135.64  697.79 1276.47 1802.33 2341.87
bloom         147.31  172.77  190.60  218.97  242.50
```

- For local queries only, `lazy` had the shortest total time. The first global query made it build all remaining indexes.
- At 25% and 50% global queries, `bloom` had the shortest total time.
- At 100% global queries, `full` took more time for setup than `bloom`. The total time for all 60 queries was shorter for `full`.

We used Python 3.14.4 and SQLite 3.53.0. Three trials per condition gave 5,400 checked searches. Small differences can come from changes in system load.

The results for six methods are in `results/macos-arm64-bloom.json`. The earlier results for five methods are in `results/macos-arm64.json`.

**What the filter saves**

Each ID occurs in every folder. A filter for a complete folder cannot exclude any folder. The default filter gives each file a 512-bit signature.

The program splits text at spaces and other whitespace. For each different term, it divides a 12-byte BLAKE2b value into six 16-bit numbers. The remainder after division by 512 gives each bit position. The program checks the original bytes of each candidate file.

For 60 global queries, `bloom` read 1,200 source files and `scan` read 120,000. The program also read all files once to build the filters. Each global query read all 20 filter files.

The filters used 125 KiB. The full FTS5 indexes used 1,272 KiB. After setup, P95 for a global query was 1.74 ms for `bloom` and 0.22 ms for `full`.

A separate check used 900 missing IDs from `key100` to `key999`. The filter selected 2,498 candidates in 1,800,000 file checks. One ID, `key330`, gave 1,998 of those candidates. The source checks found zero matches for all 900 IDs.

**Output fields**

- `total_ms` includes setup, result checks and index maintenance. It excludes file generation and final cleanup.
- `setup_ms` measures the initial index builds. `first_ms` includes setup and the first query.
- `p95_ms` uses the nearest rank for 60 query times. It includes index builds during a query. It excludes setup.
- `scans` counts source files that the program reads during queries. It includes candidate checks and excludes setup and index reads.
- `builds` counts the folder indexes that the program builds.
- `peak_db_bytes` gives the largest total size of the active index files. It excludes journal files and memory.
- `bloom_checks` counts all file signatures in the search area, including those that the program checks together.
- `false_positives` counts candidates that fail the source check. Both Bloom counters stay at zero for methods without a Bloom filter.

The program reads each file once before it starts the timer. Each trial uses new indexes. The operating system can keep file data in memory. This test excludes changes to files, the first search after a restart, language relevance and AI token counts.

</details>

<details>
<summary><strong>2. How much space does a Bloom filter save on 100,000 files?</strong></summary>

The default Bloom filter used **84.4% less disk space** than the full FTS5 index on an Apple M4. It used 64 bytes per file and checked six bit positions per query. Each check of one bit position is a probe.

The filter took less time to build. After setup, 60 global queries took 2.269 seconds with the filter and 0.019 seconds with FTS5. The number of queries changes the total time for each method.

**Results**

Each time or size is the median of three trials for that column. The times include 60 queries per trial. The last column gives the false positive (FP) rate for a separate check of 10,000 IDs.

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

At 32 bytes, nine probes gave 348,742 false positives during the timed queries. Three probes gave 13,054. Three IDs caused almost 300,000 of the additional file reads.

At 128 bytes, nine probes gave zero false positives in the timed queries. The separate check found 1,699 false positives with the same filter.

With 64 bytes and six probes, 11 IDs gave false positives for more than half the files. With 128 bytes and six or nine probes, no ID did this. The short test can miss queries that cause many file reads.

The program checked 1,800 timed searches. `results/macos-arm64-100k.json` contains the times. `results/macos-arm64-100k-audit.json` contains the candidate counts.

**Run the size test**

The default test creates 100,000 temporary files. It runs separately from the test with 2,000 files.

For a small test, add `--files-per-folder 60 --trials 1` to the `bloom_sweep` command.

```sh
mkdir -p local-results
python3 -m bloom_sweep --json > local-results/sweep.json
python3 -m bloom_audit local-results/sweep.json > local-results/audit.json
```

For a summary in the terminal, run `python3 -m bloom_sweep` without `--json`.

**Test conditions**

Each trial compares nine Bloom filters with FTS5 on the same files. The program changes the order in each trial and builds new indexes. Each trial uses the same 60 global queries. Each of 30 IDs occurs once in each folder. The other 30 IDs do not occur in the files.

The test checks the source bytes of every candidate. The test stops if a result is incorrect.

The filters use 32, 64 or 128 bytes per file. Three probes use the first three of the six default positions. Nine probes use all six positions and three from a second BLAKE2b value. The second calculation uses `extra` as its personalization value.

</details>

<details>
<summary><strong>3. How does the order of bits change the search time?</strong></summary>

On the Apple M4, the bit-sliced index decreased the time for 60 global queries from **1,002.0 ms to 41.9 ms**. A memory map for the row index alone gave 981.9 ms. FTS5 had the shortest search time after setup.

All three Bloom indexes used 6,400,000 bytes for 100,000 files. They gave the same 2,018 candidates in the same order. Each column shows the median of three trials.

```text
Layout       Build ms   Search ms    Total ms    P95 ms   Disk MiB
Row            3433.4      1002.0      4424.5     17.10       6.10
Mapped row     3531.2       981.9      4521.2     17.04       6.10
Bit-sliced     3539.5        41.9      3581.3      0.81       6.10
SQLite FTS5    4697.2         9.0      4706.5      0.16      39.13
```

**Index layout**

The row index keeps all 512 bits for one file together. The bit-sliced index stores one bit from each of 5,000 files in a 625-byte column. Each query selects up to six columns per folder. A file must occur in every selected column before the program reads it.

The program builds the bit-sliced index in groups of up to 1,024 files. If the file count is not a multiple of eight, it fills the last byte with zero bits as necessary. Both methods that use a memory map open it for read access during setup.

**A query with many false positives**

A separate test used `key8647`. The earlier check found the most false positives for this ID. All three Bloom methods opened 99,936 files. No file contained the ID.

The median search time was 1,882.2 ms for the bit-sliced index, 1,848.8 ms for rows and 0.42 ms for FTS5. The new layout did not decrease the number of source checks. The standard set of 60 queries excludes this test.

**Run the layout test**

For a small test, add `--files-per-folder 63 --trials 1` to the first `bloom_sweep` command. For that test, omit the last command.

```sh
mkdir -p local-results
python3 -m bloom_sweep --layouts 64 6 --json > local-results/layouts.json
python3 -m bloom_audit local-results/layouts.json
python3 -m bloom_sweep --layouts 64 6 --query-id 8647 --json > local-results/replay.json
```

The times are in `results/macos-arm64-layouts-100k.json` and `results/macos-arm64-layouts-8647.json`. The candidate counts agree with `results/macos-arm64-100k-audit.json` for 64 bytes and six probes.

**Time and result checks**

The test uses the same files and queries as the size test. System load can change between tests. Each comparison uses times from one test.

Setup includes the file reads for index construction. Search includes candidate collection, source checks and result checks. Total time includes the loop overhead. The timer excludes file generation, initial reads to warm the cache and cleanup. P95 is the median of the three trial percentiles.

The program compares the order of candidate IDs across the three Bloom methods after each timed run. A separate check uses the same seed to build the file contents in memory. It constructs the set of files for each bit position and finds the files common to all selected sets.

This check uses 5,000 IDs in the files and 5,000 missing IDs. It calculates candidate counts without file reads or time measurements. It checks the counts against each timed Bloom query in each trial.

The FP rate counts false positives as a percentage of all file and query pairs without a match. `above_half` counts IDs with more than 50,000 false positives in 100,000 files.

The files contain many of the same words. If a query uses the same bits as common words, many files can pass the filter. More trials of the same queries measure changes in time. They do not test more search terms.

</details>

<details>
<summary><strong>4. What changes when each folder uses different bit positions?</strong></summary>

On 100,000 files, the highest FP rate decreased from 99.936% to 10.053%. The new rate still exceeded the 5% target. More IDs exceeded the target, and the 60 queries took more time. The shared mapping remains the default.

**Run the mapping test**

The first command runs a small test. The last command runs the full test.

```sh
python3 -m bloom_seeds --files-per-folder 63 --trials 1
mkdir -p local-results
python3 -m bloom_seeds --json > local-results/seeds.json
```

**Test conditions**

The file `results/macos-arm64-seeds-100k.json` contains the results for seed `20261219`. The shared mapping has the value `null`. We selected mapping `0` for the comparison before the test. Both methods use 64 bytes per file, six probes and the same bit-sliced layout.

For a separate mapping in each folder, the program puts `indexpier/{mapping}/{folder}/` before each term. It uses that prefix for index construction and search. The folder IDs stay the same in this test. If the mapping changes, the index must change with it.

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

**How to read the rates**

For each mapping, the test checks 5,000 IDs in the files and 5,000 missing IDs. The total FP rate uses 999,900,000 file and ID pairs without a match. For one ID, the denominator is 99,980 files if the ID occurs and 100,000 if it does not.

The test checks the final IDs after it reads the candidate files. Each false positive adds a file read. Three trials use the same 60 queries as the layout test. The methods alternate order between trials. Query times exclude setup.

**Two separate queries**

The program selected the ID with the highest FP rate for each mapping. It tested both IDs with both indexes.

- For `key8647`, the number of false positives decreased from 99,936 to 58.
- For `key6210`, the number increased from zero to 10,053. Folders 13 and 16 gave 4,998 and 4,989 false positives respectively.

Files in a folder still contain many of the same words. The same query can select most files in that folder.

For each mapping from 0 to 4, we also used the prefix for folder 0 in all folders. The highest FP rate was 99.920% to 99.963% with a shared prefix. It was 9.997% to 10.121% with a separate prefix for each folder. We measured time only for the original mapping and separate mapping 0.

</details>

**Try the same search code in four languages**

The <a href="./examples/multilingual.json">eight examples</a> cover English, Korean, Chinese and Japanese. Each query searches text in the same language. The analyzer does not translate the question.

Run the examples with SQLite FTS5 and the Python standard library.

```sh
python3 -m passage_rank json examples/multilingual.json --analyzer pairs cjk
```

The `top1` field counts questions where the correct passage comes first. The original `pairs` method scores 1 out of 8. The `cjk` method scores 6 out of 8. It indexes individual characters and adjacent pairs for Chinese, Japanese and Korean. These examples test specific word forms and character sequences.

<details>
<summary><strong>Enable English stemming and measure input cost</strong></summary>

Set up the research environment from the repository root.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements-research.txt
.venv/bin/python -m passage_rank json examples/multilingual.json --analyzer multilingual
```

The `multilingual` method puts the correct passage first in all eight examples. It uses the same character rules as `cjk`. It also uses Snowball to match English forms such as `index` and `indexes`.

Run the comparison with an English instruction.

```sh
.venv/bin/python -m language_bench json examples/multilingual.json --prompt-language en
```

- `--analyzer` selects how the program divides documents and questions into search terms. The sentence selection rules use these terms too.
- `--prompt-language` selects the instruction in the prompt. Available values are `en`, `ko`, `ja`, `zh` and `es`.
- `--price` sets the cost in USD per million input tokens. The default is 0.15.
- `json` reads the specified file in SQuAD format. Each question needs a source passage and an answer with its original character offset.

The first token count downloads an encoding dictionary. The benchmark does not send text to a model. The exact file search still uses literal IDs.

</details>

**Input cost and evidence for an answer**

Each prompt contains instructions, a question, source references and selected text. A shorter prompt can save tokens. It can also lose the text that contains the answer.

We compared two ways to divide text into search terms on 34,272 questions. These percentages show how often the source passage appeared in the first five results. Each line compares `pairs` with `multilingual` on the same questions.

- English · SQuAD 1.1 · 10,570 questions · 91.36% → 92.91%
- Korean · KorQuAD 1.0 · 18,573 questions · 95.38% → 95.74%
- Chinese · XQuAD · 1,190 questions · 12.10% → 99.08%
- Japanese · JaQuAD · 3,939 questions · 18.91% → 95.86%

The datasets have different sizes and passages. Compare the methods within each line. The original method often missed Chinese and Japanese text without spaces.

Better coverage can increase input cost. With the same score filter, mean input for English increased from 537.64 to 562.31 tokens. Check `empty_results` before you compare costs. A search that finds no passages also uses fewer tokens. The <a href="./research/languages.md">measurements and commands</a> also show the effects of the filter alone.

**Estimate your input cost**

The estimate uses the number of questions, mean input tokens per question and price per token. The calculator uses the original KorQuAD measurements.

1. Open `research/2026-12-19.html` in a local browser.
2. Enter the number of questions per month.
3. Enter the price in USD per million input tokens.

The calculator has Korean labels. The file contains the measurements. It works offline without an API key or access to your documents.

<details>
<summary><strong>Case study · Input cost, time and answer coverage on KorQuAD 1.0</strong></summary>

This earlier test uses the `pairs` method with 18,573 Korean questions and 10,645 passages.

The test compares two ways to prepare a prompt. The first uses all five passages that SQLite returns. The second uses stored scores to find passages and removes passages with low scores.

- **Estimated input cost** for 10,000 questions decreased from **USD 2.59 to USD 1.27**. This example uses USD 0.15 per million input tokens without a cache discount.
- **Time for search and prompt assembly** decreased from **13.069 ms to 0.444 ms** at the 95th percentile (P95). P95 is the value at the 95% position when you put the times in increasing order.
- **Mean input per question** decreased from **1,726.53 to 847.16 tokens**. The filter removed 50.93% of the input tokens.
- **Answer coverage** decreased from **95.38% to 95.05%**. The filter removed the answer for 60 more questions.

The test does not measure answer accuracy, output tokens or the time to generate text.

**How the search works**

BM25 gives a passage a score for the search terms that it contains. The search returns up to five passages in order of score.

<a href="./docs/prompt-cost.svg"><img src="./docs/prompt-cost.svg" alt="SQLite FTS5 supplies the same results to full5 and gate60. Both gate60 paths use 847.16 tokens on average. Stored scores reduce P95 time from 13.065 ms to 0.444 ms."></a>

**Why does the token count decrease?** `full5` keeps all five passages. `gate60` keeps a passage if its score is at least 60% of the highest score. For example, if the highest score is 10, the filter keeps scores of 6 or more.

**Why does the search take less time?** SQLite FTS5 calculates scores for each question. `ImpactIndex` calculates each term's contribution to the score when it builds the index. At search time, it adds the stored values for the terms in the question. FP64 means that the index stores each value as a 64-bit number.

**How does the test check coverage?** The dataset gives the location of each answer in its source passage. The test counts a question as covered if the prompt contains a complete answer at that location. The search and the filter do not use the answer locations.

**Measurement conditions and limits**

**Questions.** The 18,573 questions come from 770 articles. We kept these articles out of the sample for filter selection. A separate test used 5,774 development questions and an earlier limit of 70%. The research log includes the failures from that test.

**Coverage.** The search missed the source passage for 859 questions. The filter removed the source passage for another 60 questions. We counted tokens for all questions, including these failures.

**Repeated text.** Eight questions had the same source text as passages in earlier tests. The sample also contained 46 repeated questions. After we removed these 54 cases, 18,519 questions remained. The filter saved 50.95% of the tokens and decreased coverage by 0.324 percentage points. The counts are in <a href="./results/2026-12-19/split-audit.json">split-audit.json</a>.

**Time.** Each time in the diagram is the median of three P95 values. The timer includes search and prompt assembly. If the timer includes the time to count tokens locally, P95 decreases from 13.605 ms to 0.839 ms. Both the 32-bit and 64-bit indexes gave the same top-five order as FTS5 in all three trials.

**Space.** The 64-bit index used 21.26 MB on disk. FTS5 used 8.98 MB. A separate test measured the change in resident memory (RSS) after the program opened the index and ran 300 questions. The median increase was 52.6 MiB for the 64-bit index and 6.8 MiB for FTS5.

**Setup time.** The program kept the passages in memory. The passages did not change during the test. The 64-bit index took more time to build and open. After 50 to 57 questions, the estimated time savings equaled that extra time.

</details>

<details>
<summary><strong>Run the KorQuAD 1.0 example</strong></summary>

The test requires Python 3.14 with SQLite FTS5. The commands create a virtual environment and install the versions in `requirements-research.txt`. NumPy adds the stored scores. At first use, tiktoken downloads the dictionary for `o200k_base`. It uses this dictionary to count the input tokens.

Run these commands from the repository root.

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

The command writes one trial to `local-results/paired.json`. Git ignores `local-results/`. The research log gives the checksums and the commands for all three trials.

LG CNS distributes KorQuAD 1.0 under CC BY-ND 2.0 KR.
https://korquad.github.io/category/1.0_KOR.html

This repository contains the test code and measurements. It excludes the source JSON files and passages. We defined a separate passage search task. We did not submit these results to the official reading comprehension competition.

</details>

**Check the recorded results**

The check uses the Python standard library. Python 3.14 matches the test environment.

Run these commands from the repository root.

```sh
mkdir -p local-results
python3 -m research_check > local-results/summary.json
diff -u results/2026-12-19/summary.json local-results/summary.json
python3 -m render_report --check
python3 -m unittest -q
```

If the summary files agree, `diff` shows no output. The next command prints `Report data verified`. The check uses the recorded values for each question to calculate differences and uncertainty intervals. It cannot recover the source text or measure the speed of your computer.

<details>
<summary><strong>How the code checks the report</strong></summary>

<a href="./docs/report-flow.svg"><img src="./docs/report-flow.svg" alt="The test programs produce trial data. The offline check compares a new summary with the stored summary. The report check compares the stored summary with the HTML data."></a>

- <a href="./search_bench.py">search_bench.py</a> and <a href="./group_bench.py">group_bench.py</a> test exact searches. They use the file generator in <a href="./indexpier_bench.py">indexpier_bench.py</a>.
- <a href="./impact_bench.py">impact_bench.py</a> compares <a href="./passage_rank.py">SQLite FTS5</a> with <a href="./impact_index.py">ImpactIndex</a>. Both use <a href="./context_bench.py">context_bench.py</a> to prepare prompts and check answer locations.
- <a href="./research_check.py">research_check.py</a> reads the recorded trials. The commands above write a new summary to `local-results/` and compare it with the <a href="./results/2026-12-19/summary.json">stored summary</a>.
- <a href="./render_report.py">render_report.py</a> uses the stored summary to update the data in the HTML file. With `--check`, it compares the data and keeps the file unchanged.

</details>

**What the tests can tell you**

The file test checks exact IDs. The prompt test checks whether the selected text contains an answer. Each test uses its own data and timer.

The benefit of an index depends on how often you use it. A scan of files on disk can take more time than a scan of text in memory. These results do not show a general 10,000× increase in speed.

**Research and data**

The <a href="./LICENSE">MIT license</a> covers the IndexPier source code.
External libraries and datasets retain their own licenses. The benchmark
downloads them separately. Keep raw inputs and personal indexes outside Git.

The <a href="./research/2026-12-19.md">Korean research log</a> includes the test commands, settings and failures. The <a href="./results/2026-12-19/">trial data</a> include a test with groups of 1,000 files in each folder of 5,000 files. The highest FP rate stayed below 3.1% for all five mappings. With mapping 0, total search time decreased. Median P95 increased from 7.07 ms to 19.20 ms.

The <a href="./research/references.md">reference list</a> explains the design choices. The measurements in this README come from IndexPier Bench.

- COBS uses the same bit positions across file signatures. IndexPier does this within each folder. https://arxiv.org/abs/1905.09624
- RAMBO uses different functions in repeated tables. IndexPier divides the files by folder and stores each file signature once. https://arxiv.org/abs/1910.02611
