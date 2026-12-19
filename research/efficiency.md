**IndexPier Bench · Cost, speed and input tokens**

19 December 2026 · <a href="../README.md">English</a> · <a href="../README.ko.md">한국어</a> · <a href="./efficiency.html">Offline calculator</a> · <a href="../results/2026-12-19/efficiency/">Trial records</a>

**한국어 요약**

처음 검색할 때 쓰는 메모리 색인을 추가했습니다. 파일을 네 묶음으로 나눠 병렬로 읽고, 검색할 때만 각 묶음의 결과를 파일 순서로 모읍니다. 색인이 없는 상태에서 검색어 300개를 모두 처리하기까지 한국어 132ms, 영어 237ms가 걸렸습니다. 같은 회차의 메모리 SQLite FTS5는 각각 531ms, 660ms였습니다. 생성 파일 10만 개에서는 IndexPier 2.01초와 ripgrep 일괄 검색 2.08초의 측정 범위가 크게 겹쳤습니다. 다섯 회차 모두 운영체제의 파일 캐시는 비우지 않았습니다.

네 스레드를 쓸 때는 기다리는 시간이 짧아진 대신, 한 스레드보다 CPU 사용 시간과 최대 메모리가 늘었습니다. 검색어 60개를 처리한 별도 실험에서 한국어 파일의 프로세스 최대 메모리는 네 스레드 77.9MiB, 한 스레드 70.2MiB, 메모리 SQLite 48.6MiB였습니다.

네 언어의 질문 34,272개에 같은 문단 선택 규칙을 적용했습니다. BM25S의 Numba 구현과 비교했을 때 검색과 프롬프트 조립을 합한 시간은 1.179초에서 0.730초로 줄었습니다. 입력 토큰은 4.73% 줄고 정답이 표시된 원문 구간을 온전히 담은 질문은 229개 늘었습니다. 새로 찾은 질문 376개, 놓친 질문 147개입니다. 중국어는 입력이 질문당 2.11토큰 늘었습니다. 설정을 고정한 뒤 따로 평가한 스페인어는 정답 근거를 3건 덜 남겼습니다.

생성한 파일 10만 개를 검색어 60개로 조회했습니다. 검색어마다 새로 실행한 ripgrep은 177.78초, 색인을 연 채로 유지한 IndexPier는 0.483ms가 걸렸습니다. 색인 준비까지 포함하면 6.10초로 차이는 29.1배입니다. 모든 검색어를 한 번에 넘긴 ripgrep은 3.20초 만에 끝났습니다. 세 자료에서 두 검색기 모두 미리 색인을 열고 같은 프로세스 안에서 경로를 찾은 경우, IndexPier가 SQLite FTS5보다 24.8~69.3배 빨랐습니다.

1만 배를 넘은 경우는 전체 파일을 매번 다시 읽는 방식과 비교한 일부 조건입니다. 한국어 파일 9,681개에서 검색어 300개를 찾은 실험은 색인 준비를 제외해도 약 9,785배였습니다. 개인 파일 검색, 문단 검색, AI 응답 전체에 이 배수를 적용할 수는 없습니다.

계산기는 HTML 파일을 내려받아 브라우저에서 열면 됩니다. 입력 단가와 질문 수를 바꿀 수 있습니다. AI 모델을 호출하지 않았습니다. 정답 구간이 남은 비율은 모델의 답변 정확도와 다릅니다.

**1. How much did passage retrieval improve?**

We tested one question at a time. We used the same source passages, query order, prompt format and tokenizer. We changed the order of the systems for each question. We report the median of three runs on an Apple M4.

The main comparison uses `adaptive7` for both systems. Each system retrieves seven passages. It keeps a passage if its score is at least 60% of the first score plus 20% of the seventh score. The seventh score is zero if fewer than seven results exist. The program keeps each selected passage in full.

For the original four collections, the measured totals were as follows.

- **BM25S with Numba** · 1.179 s · 21,538,571 input tokens · 32,411 questions with evidence (94.57%).
- **Tantivy** · 2.340 s · 21,573,691 input tokens · 32,426 questions with evidence (94.61%).
- **IndexPier with evidence scores** · 0.730 s · 20,520,078 input tokens · 32,640 questions with evidence (95.24%).

The time ratio against BM25S was **1.62×**. Time decreased by 38.1%. We add each collection's median total time. We do not add percentiles. Index setup for the four collections took about 3.055 s for BM25S and 3.066 s for IndexPier. We charge both for saving their indexes. Each BM25S record also shows the time for the optional export.

Each measurement starts before query analysis and ends with a complete prompt in memory. It excludes setup, the first query, warm-up, token counting and model calls. Neither system caches query results. Each analyzer can cache the forms of up to 65,536 individual words.

**Token and cost comparison**

At an example rate of USD 0.15 per million input tokens, the estimated cost for 10,000 questions decreased from **USD 0.943 to USD 0.898**. The calculation uses the same mix of questions. It includes the instruction, question, source IDs, character offsets and original text. It excludes output, cache discounts, hardware costs and chat protocol overhead. No model processed the prompts.

With the earlier `gate60` rule, BM25S returned 25,766,524 tokens and kept evidence for 32,464 questions. Switching both the ranker and the rule saved 20.36% and gave 176 more hits. Moving only BM25S to `adaptive7` saved 4,227,953 tokens but lost 53 hits in total. This is why the 4.73% comparison above uses the same rule.

A 10,000× decrease from 628.46 input tokens would require an average below 0.063 tokens per question. The instruction and question alone used 25.54 to 44.36 tokens on average across the four collections. Returning less than one token cannot satisfy this task.

**Results by collection**

Each line gives BM25S with Numba → IndexPier. Both use `adaptive7`. P95 is the 95th percentile of search and prompt assembly time. A gain means only IndexPier preserved an annotated answer span in the original passage. A loss means only the reference did. Each interval is the paired 95% bootstrap interval for the coverage change in percentage points.

- <a href="../results/2026-12-19/efficiency/prompt-en.json">English · SQuAD 1.1</a> · 10,570 questions. P95 38.46 → 33.25 µs. Mean input 477.16 → 413.93 tokens. Hits 9,778 → 9,844. Gains 154, losses 88. Interval +0.307 to +0.944.
- <a href="../results/2026-12-19/efficiency/prompt-ko.json">Korean · KorQuAD 1.0</a> · 18,573 questions. P95 59.50 → 34.54 µs. Mean input 716.05 → 697.40. Hits 17,715 → 17,838. Gains 180, losses 57. Interval +0.435 to +0.908.
- <a href="../results/2026-12-19/efficiency/prompt-zh.json">Chinese · XQuAD</a> · 1,190 questions. P95 21.88 → 12.62 µs. Mean input 320.46 → 322.57. Hits 1,171 → 1,172. Gains 1, losses 0. Interval 0 to +0.259.
- <a href="../results/2026-12-19/efficiency/prompt-ja.json">Japanese · JaQuAD</a> · 3,939 questions. P95 39.96 → 35.92 µs. Mean input 714.51 → 712.95. Hits 3,747 → 3,786. Gains 41, losses 2. Interval +0.665 to +1.325.

**Separate test in a new language**

We fixed the scoring and selection rules before we tested Spanish. We added a Spanish instruction for every system. We did not add a Spanish stemmer. The shared analyzer applies English stemming to alphabetic ASCII words. This can change Spanish words. The test uses Spanish questions and Spanish sources.

- <a href="../results/2026-12-19/efficiency/prompt-es.json">Spanish · SQAC</a> · 1,910 questions and 634 passages. P95 39.42 → 32.50 µs. Mean input 717.62 → 677.51. Hits 1,574 → 1,571. Gains 23, losses 26. Interval −0.825 to +0.542. With `gate60`, BM25S kept 1,601 answers at 846.98 tokens per question.

We keep Spanish separate so the original four-language comparison stays reproducible. We resample complete articles 4,000 times within each dataset. Intervals quantify variation across articles. They do not include model selection, timing noise or performance on other datasets.

**What the code does**

- <a href="../impact_index.py">ImpactIndex</a> stores a posting for each term and passage. Each posting has a document ID and a score. The default remains NumPy, 64-bit weights and the SQLite scoring formula. `backend="native"` uses the optional <a href="../_impact_native.c">C extension</a> for up to 64 results. It adds 32-bit or 64-bit weights into 64-bit sums. Smaller document IDs win ties. Larger requests use NumPy.
- For terms in at least half the documents, the native reader can use a contiguous array of scores. This avoids many scattered writes. The extra arrays have a 16 MiB limit per index. The top-k scan skips eight scores together when none exceeds the current cutoff.
- The <a href="../evidence_weights.py">evidence scorer</a> adjusts inverse document frequency (IDF) and BM25 normalization. Word terms use IDF to the power 1.25, k1 of 0.7 and b of 0.9. Character terms that start with a Hangul syllable use k1 of 0.5 and b of 0.9. The other character terms use 1.2 and 0.75. For a pair that starts outside Hangul, the query can also match its two characters. Non-Hangul single characters have half weight. Each distinct term contributes once per query.
- An adjacent word pair in the query and passage adds 0.375 times the sum of the two original IDFs. A pair can add this bonus only once per passage. Word order uses compact IDs on disk. At open, the reader reconstructs sorted 64-bit keys from both IDs and the document ID. A script change to a character term or a document boundary ends the pair.
- The evidence indexes used 1.712, 22.259, 0.666 and 3.983 MB on disk for English, Korean, Chinese and Japanese. The dense arrays and pair keys used another 2.007, 3.545, 0.020 and 0.316 MB in memory. These numbers exclude source text, Python dictionaries and other process memory.

**Controls and correctness**

The <a href="../efficiency_bench.py">comparison runner</a> builds separate indexes and analyzers. Every method receives the question alone. It verifies the returned IDs, score order and selected prefix. It checks the same result order and selection across all trials. It counts each distinct assembled prompt once per question after timing. We use tiktoken `o200k_base` and the original answer offsets.

The runner also reopens each native index with NumPy. All 108,546 comparisons of ordered IDs and scores passed across five collections. With the SQLite scoring rule, FP32 native, FP64 NumPy and FTS5 gave the same top five IDs, hit counts and total input token counts on the original four collections. This agreement applies to these inputs. Rounding can affect ties on other inputs.

For this fixed SQLite rule with `gate60`, FTS5 took 93.570 s. The native version of IndexPier took 0.599 s (156.3×). Each kept answer spans for 32,450 questions and used 25,359,918 input tokens. Precomputing the scores helped with speed. The additional evidence weights and the new cutoff changed the prompt contents. With the evidence scorer, IndexPier took 0.131 s longer than its own native `gate60` configuration. It kept 190 more answers and saved 4,839,840 input tokens.

- SQLite FTS5 uses a contentless single-column index, an OR query and document ID as the secondary sort key. The reference keeps up to five passages with scores of at least 60% of the first score.
- BM25S uses the public single-query `retrieve` API, Lucene scoring, k1 of 1.2, b of 0.75, FP32, sorted results and one Numba thread. Zero-score padding is removed. We also measured its NumPy backend.
- Tantivy uses a single writer, the shared preprocessed terms, term frequencies, an OR query and a fast field for the original document IDs. It does not count all hits.
- The timer includes each Python binding. These are local application times. They do not measure a search server, batched throughput, arbitrary languages, semantic similarity or cross-language retrieval.


**2. How fast can a program return exact file paths?**

This test returns every matching path for one normalized word. It has no language model, passage ranking or token budget. The caller supplies one term at a time unless a method has the `batch` label.

**Where the 10,000× target applies**

The first comparison uses one ripgrep process per term and a separate, persistent IndexPier process. The worker sends file IDs. The client constructs a new list of paths for every query. The search timer covers each request, response and path lookup. The figures below use the medians of three totals for 60 distinct queries.

- <a href="../results/2026-12-19/efficiency/files-synthetic.json">100,000 generated files</a> · 1,200 returned paths. ripgrep took 177.782 s. The <a href="../results/2026-12-19/efficiency/controls-synthetic.json">ID worker</a> took 0.483 ms after setup. The ratio was about **367,822×**. With setup, the worker took 6.099 s. The ratio fell to **29.1×**.
- <a href="../results/2026-12-19/efficiency/files-korquad.json">9,681 Korean passages</a> · 16,303 returned paths. ripgrep took 5.569 s. The <a href="../results/2026-12-19/efficiency/controls-korquad.json">ID worker</a> took 0.614 ms after setup. The ratio was **9,071×**. With setup it took 1.114 s, a ratio of **5.0×**.
- <a href="../results/2026-12-19/efficiency/files-squad.json">18,896 English passages</a> · 72,463 returned paths. ripgrep took 15.555 s. The <a href="../results/2026-12-19/efficiency/controls-squad.json">ID worker</a> took 0.802 ms after setup. The ratio was **19,396×**. With setup it took 1.016 s, a ratio of **15.3×**.

These large ratios include the cost of repeatedly starting ripgrep and scanning all files. They only describe this exact lookup task. They do not describe the speed of two indexed engines. The standard group and the extra process controls ran separately. We used the same generated input, ordered queries and machine. The secondary 300-term comparison below runs the worker and ripgrep in the same trial group.

**What changes when all terms are known before the first search?**

We sent all 60 words to one ripgrep process. It returned the path set for each word after one scan. This took 3.198 s for the generated files, 0.138 s for Korean and 0.508 s for English. Each batch finished before the ID worker could build its disk index and answer the queries. We then tested a separate RAM index for the first session.

**What changes when both programs already have an index?**

For an in-process comparison, we used memory-mapped, read-only SQLite FTS5 and a loaded IndexPier snapshot. Both programs return a fresh list of the same relative paths. SQLite uses a contentless index with `detail=none` and `columnsize=0`. The snapshot holds all postings in memory.

- Generated files · 0.592 → 0.024 ms for 60 terms · **24.8×**. Including setup, 4.105 → 4.265 s.
- Korean files · 2.868 → 0.072 ms · **39.9×**. Including setup, 0.583 → 1.150 s.
- English files · 11.206 → 0.162 ms · **69.3×**. Including setup, 0.664 → 1.030 s.

The memory-mapped SQLite comparison uses a single process. Charging IndexPier for the separate process and ID transfer reduces the ratios to **1.22×, 4.67× and 13.97×**. Searching all text in RAM without an index took 7.173 s, 0.385 s and 0.637 s after input loading.

**A longer session with 300 distinct terms**

We ran the same five methods in each of three trials. Each collection uses 60 words per frequency group. It includes the words from the shorter session. This checks a longer sequence of lookups on the same data. It is not an independent sample.

- <a href="../results/2026-12-19/efficiency/long-korquad.json">Korean · 86,005 returned paths</a> · Individual ripgrep scans took 27.113 s. The ID worker took 2.771 ms after setup (**9,785×**) or 1.135 s including setup (**23.9×**). One ripgrep batch took 0.301 s. In process, FTS5 took 14.663 ms and the loaded snapshot took 0.297 ms (**49.3×**).
- <a href="../results/2026-12-19/efficiency/long-squad.json">English · 358,711 returned paths</a> · Individual ripgrep scans took 87.959 s. The ID worker took 3.344 ms after setup (**26,300×**) or 1.057 s including setup (**83.2×**). One ripgrep batch took 0.702 s. In process, FTS5 took 59.072 ms and the loaded snapshot took 0.925 ms (**63.9×**).

With setup, the memory-mapped FTS5 index was also faster than the snapshot in both tests. Its totals were 0.603 s and 0.774 s. The snapshot took 1.091 s and 1.088 s. Use the loaded snapshot for repeated lookups only when you can reuse it and pay its memory cost.

**Setup and memory**

The <a href="../exact_index.py">resident reader</a> uses the existing IPP1 file. It decodes each term once and shares an immutable path label across lists. The file only contains term and ID data. Use the same path order when you reopen it. A change in source content or in the path mapping requires a new snapshot.

- The three packed indexes used 0.271, 6.940 and 2.818 MB on disk, in the order above. The loaded path dictionaries used approximately 30.2, 45.1 and 21.5 MB. The path tables used another 5.3, 0.5 and 1.0 MB. These are CPython object-size estimates. They exclude the allocator, temporary buffers and other process memory.
- For a short session, `load_paths` builds the dictionary directly in memory. It skips saving the index. With setup, it took 5.792 s on generated files, 0.417 s on Korean files and 0.640 s on English files. It does not always reduce setup time. The control runs used a separate trial order.
- The <a href="../file_worker.py">worker</a> can open a packed snapshot in a new process per term (`once`), return full paths from one process (`pipe`) or send IDs (`pipe-ids`). In ID mode the client loads the snapshot's path table. The worker stores serialized postings for all terms before the first query. It sends a byte count and 16-bit or 32-bit IDs. A file count above 65,536 requires 32-bit IDs. The optional native reader checks lengths and bounds before it returns paths.
- Returning full paths from a persistent process took 0.592, 1.206 and 2.951 ms after setup. Sending IDs reduced this to 0.483, 0.614 and 0.802 ms. Opening the packed index in a new Python process for each term took 2.278, 2.108 and 2.157 s for the same searches, excluding the initial build.

**File test protocol**

The <a href="../file_exact_bench.py">file runner</a> creates one normalized UTF-8 line per file. A space separates tokens. The generated collection has 20 folders, each with 5,000 files. Its vocabulary contains 36 common Korean words and 5,000 distinct keys. Each query key occurs once per folder. We used 60 present keys, with no misses.

For natural text, we used one temporary file per passage in each original training set. We used case folding, NFC and alphanumeric words. We sampled terms from the questions, without the answer labels. The 60-term trace takes 12 terms per group from the standard 300-term sample. The five groups cover absent terms, terms in one file, terms in two to nine files, other frequent terms and the 60 most frequent eligible terms.

The clock excludes file generation, normalization, reference generation, result verification and cleanup. It includes query encoding and path list construction. We reject missing, extra or duplicate paths. For a ripgrep batch, the timer includes grouping output by term and removing repeated matches within each file. The individual searches use fixed strings with outer spaces. The generated batch uses fixed whole words. The other batches use PCRE2 to check the exact spaces on each side.

The standard methods include ripgrep with its default thread count. We also ran a single-thread batch. The other systems use a single search thread. We recorded index construction and opening separately. `with_setup_ns` is the median of trial totals. Sums of individual medians can differ. The timer for a service ends after it returns the last result, before process shutdown. Query times below a microsecond are sensitive to clock and interpreter overhead.


**3. Can a new index pay for itself in the first session?**

We started each method with the same normalized files and no index. The OS could cache the files. The timer includes the time to build the index and return all paths. Each of the five methods ran once in each position. The times below are medians of five totals. These are separate measurements from the three-trial disk tests above.

The <a href="../_file_native.cpp">new C++ reader</a> splits the file list into four contiguous groups. Each thread reads one group and stores an ordered list of file IDs for each word. A repeated word adds only one ID per file. A single search thread looks up each word in all four groups and copies the matching path labels in file order. The reader receives no query terms during setup. It keeps the dictionaries in memory for this session only.

Each line shows the four-thread time, the one-thread time, the Python RAM index, in-memory SQLite FTS5 and one ripgrep batch. The SQLite index uses neither export nor compaction. Only the batch receives all terms before it starts to read.

- <a href="../results/2026-12-19/efficiency/startup-synthetic.json">100,000 generated files · 60 terms</a> · 2.014 s, 4.293 s, 5.349 s, 5.465 s and 2.081 s.
- <a href="../results/2026-12-19/efficiency/startup-korquad.json">Korean · 60 terms</a> · 130 ms, 219 ms, 421 ms, 511 ms and 303 ms.
- <a href="../results/2026-12-19/efficiency/startup-squad.json">English · 60 terms</a> · 237 ms, 357 ms, 640 ms, 608 ms and 597 ms.
- <a href="../results/2026-12-19/efficiency/startup-korquad300.json">Korean · 300 terms</a> · 132 ms, 220 ms, 426 ms, 531 ms and 299 ms.
- <a href="../results/2026-12-19/efficiency/startup-squad300.json">English · 300 terms</a> · 237 ms, 355 ms, 639 ms, 660 ms and 688 ms.

The four-thread index took 1.240 to 3.401 s on the generated files. The batch took 1.699 to 2.916 s. The overlap is large. We cannot establish a repeatable advantage over the batch on those files. On the two 300-term traces the four-thread method was 4.02× and 2.79× as fast as in-memory FTS5. With one indexing thread the ratios were 2.42× and 1.86×. Search used a single thread in each index.

In a pilot we combined all groups into a Python dictionary. Retaining separate dictionaries removed this merge. We tested one, three, four, six and eight threads on both text collections and a smaller generated set. We chose four for this Mac. The number of threads can change memory use and I/O contention. The four groups can duplicate word keys. The JSON field `index_bytes` measures disk storage. A zero value for a RAM index says nothing about peak memory.

**What do the extra threads cost?**

The <a href="../startup_resources.py">resource test</a> starts a new process for each method and trial. We report medians of three runs with 60 terms. Each pair below gives total CPU time and peak resident memory. The order is four native threads, one native thread, the Python RAM index and in-memory SQLite FTS5.

- <a href="../results/2026-12-19/efficiency/usage-synthetic.json">Generated</a> · 4.136 s / 156.7 MiB, 3.337 s / 151.3 MiB, 4.156 s / 163.4 MiB and 4.222 s / 130.7 MiB.
- <a href="../results/2026-12-19/efficiency/usage-korquad.json">Korean</a> · 470 ms / 77.9 MiB, 296 ms / 70.2 MiB, 447 ms / 102.6 MiB and 527 ms / 48.6 MiB.
- <a href="../results/2026-12-19/efficiency/usage-squad.json">English</a> · 834 ms / 74.0 MiB, 478 ms / 67.7 MiB, 685 ms / 77.9 MiB and 654 ms / 59.8 MiB.

CPU time sums user and system time across threads. It covers setup, search, path checks and disposal. Peak memory includes the Python process, input paths and expected matches. Before the test, the peak was already about 55, 32 and 42 MiB respectively. The parent process creates the input files. We exclude the parent and the separate ripgrep process from this check. No power or cloud bill was measured.

Use one native thread to reduce CPU time on these inputs. Use four to reduce the wait. The memory-only SQLite option used the least peak memory in this comparison.

**4. Repeat the tests**

Use CPython 3.14 on a little-endian macOS or Linux machine. Install C11 and C++17 compilers and the Python headers. Install ripgrep with PCRE2 for the natural text batch test. We used Python 3.14.4, SQLite 3.53.0, ripgrep 15.2.0 and PCRE2 10.45. The JSON files give the library and OS versions.

From the repository root, create a separate environment. The default file search test in the README still uses the standard library.

```sh
set -e
python3.14 -m venv .venv
py=.venv/bin/python
"$py" -m pip install -r requirements-comparison.txt
"$py" -m build_native --files
mkdir -p local-results
export TIKTOKEN_CACHE_DIR="$PWD/local-results/tiktoken"
export PYTHONHASHSEED=20261219 NUMBA_NUM_THREADS=1 OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1
rg --pcre2-version
"$py" -m unittest -q
"$py" -m efficiency_check
"$py" -m efficiency_bench json examples/multilingual.json --prompt-language en --trials 1
```

The first token count can download the tokenizer dictionary. The command to check the recorded results works offline. It checks medians, counts, paired differences, input costs, query timings and the data in the HTML file. It does not replay the original searches.

Use the <a href="./languages.md">four-language input instructions</a> to prepare SQuAD dev, KorQuAD, XQuAD and JaQuAD under `local-results`. Download these two additional public inputs and check their digests. The training file is for exact file search and development. The Spanish test is for passage retrieval. Review the terms of each dataset before you use it.

```sh
curl -fsSL --retry 2 https://rajpurkar.github.io/SQuAD-explorer/dataset/train-v1.1.json -o local-results/train-v1.1.json
es_url=https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC/resolve/f9928e8819596a601b8887cc5f8598b15d589a82
curl -fsSL --retry 2 "$es_url/test.json" -o local-results/sqac-test.json
"$py" - <<'PY'
from hashlib import sha256
from pathlib import Path
for name, expected in (
    ("train-v1.1.json", "3527663986b8295af4f7fcdff1ba1ff3f72d07d61a20f487cb238a6ef92fd955"),
    ("sqac-test.json", "af84d20d4afeba9a6936c3c7d8b5f577a15af5461c8f0e29f94286bb2205b18d"),
):
    if sha256((Path("local-results") / name).read_bytes()).hexdigest() != expected:
        raise SystemExit(f"Unexpected input file {name}")
PY
```

Run the passage comparison. Use a fresh directory for each run. Remove `--traces` and its argument if you do not need arrays of IDs, times and counts. The comparison uses a new Python process for each language.

```sh
out=$(mktemp -d local-results/comparison.XXXXXX)
for lang in en ko zh ja es
do
  case "$lang" in
    en) set -- squad-dev local-results ;;
    ko) set -- reserved local-results ;;
    zh) set -- json local-results/xquad.zh.json ;;
    ja) set -- json local-results/jaquad.json ;;
    es) set -- json local-results/sqac-test.json ;;
  esac
  "$py" -m efficiency_bench "$@" --prompt-language "$lang" --traces "$out/$lang" > "$out/prompt-$lang.json"
done
```

To try only the new scorer, use the following command. The NumPy backend can run the same scoring rule without the C extension.

```sh
"$py" -m context_bench json examples/multilingual.json --analyzer multilingual \
  --prompt-language en --precompute --precision 32 --backend native \
  --scoring evidence --policies adaptive7
```

For a small file test, use `"$py" -m file_exact_bench synthetic --files-per-folder 60 --trials 1`. The full test below creates 100,000 temporary files. It runs many full scans and can use all CPU cores in ripgrep. The program removes the generated files when it exits. It never indexes your home directory.

```sh
for corpus in synthetic korquad squad
do
  case "$corpus" in
    synthetic) set -- synthetic ;;
    korquad) set -- korquad local-results/KorQuAD_v1.0_train.json ;;
    squad) set -- squad local-results/train-v1.1.json ;;
  esac
  "$py" -m file_exact_bench "$@" > "$out/files-$corpus.json"
  "$py" -m file_exact_bench "$@" --methods once pipe pipe-ids memory rg1-batch > "$out/controls-$corpus.json"
done
for corpus in korquad squad
do
  case "$corpus" in
    korquad) src=local-results/KorQuAD_v1.0_train.json ;;
    squad) src=local-results/train-v1.1.json ;;
  esac
  "$py" -m file_exact_bench "$corpus" "$src" --per-group 60 \
    --methods rg rg-batch fts5-mmap resident pipe-ids > "$out/long-$corpus.json"
done
```

Run the five first-session comparisons. Keep the method order to reproduce the rotation.

```sh
first_session() {
  name="$1"
  shift
  "$py" -m file_exact_bench "$@" --trials 5 --balanced \
    --methods ram1 ram4 memory fts5-ram rg-batch > "$out/startup-$name.json"
}
first_session synthetic synthetic
first_session korquad korquad local-results/KorQuAD_v1.0_train.json
first_session squad squad local-results/train-v1.1.json
first_session korquad300 korquad local-results/KorQuAD_v1.0_train.json --per-group 60
first_session squad300 squad local-results/train-v1.1.json --per-group 60
```

For the separate CPU time and peak memory comparison, run these commands.

```sh
"$py" -S -m startup_resources synthetic > "$out/usage-synthetic.json"
"$py" -S -m startup_resources korquad local-results/KorQuAD_v1.0_train.json > "$out/usage-korquad.json"
"$py" -S -m startup_resources squad local-results/train-v1.1.json > "$out/usage-squad.json"
```

Each group uses the same seed and source data. The run order, file cache, compiler, process scheduling, processor frequency and background load can change the timings. Compare more than one trial. Open `research/efficiency.html` locally for the interactive view. GitHub can display the HTML source instead of running it.

**Development record**

We used four development collections to choose the scoring weights and selection rule. We had seen earlier aggregate results for the four original evaluation sets. Treat these as repeat measurements. Spanish was a separate transfer check.

- English · 48 articles sampled from SQuAD 1.1 train with `random.Random(20261219).sample(articles, 48)`. This gave 9,676 questions.
- Korean · KorQuAD 1.0 dev, 5,774 questions. The search corpus is the same as in the reserved evaluation. The reserved questions exclude the articles and question strings used for the earlier training sample and the dev question strings.
- Chinese · <a href="https://github.com/ymcui/cmrc2018/blob/c0eb1b6ba219847457e6af3180da722bbeb656af/squad-style-data/cmrc2018_dev.json">CMRC 2018 dev</a>, 3,216 questions. We excluded three questions with no exact span at the supplied offsets. We kept every passage.
- Japanese · The first four JaQuAD train files `jaquad_train_0000.json` through `jaquad_train_0003.json` at the <a href="https://huggingface.co/datasets/SkelterLabsInc/JaQuAD/tree/05600ff310a0970823e70f82f428893b85c71ffe/data/train">same dataset revision</a> as the evaluation. This gave 4,057 questions.

We tested length normalization, term frequency saturation, IDF exponents and adjacent word bonuses. We varied retrieval depth from five to nine, the weight on the first score from 0.55 to 0.75 and the weight on the last score from 0 to 0.30. We also tried an exception for a large gap after the second result. For selection, we estimated passage tokens with source labels. The final evaluation counts the complete assembled prompt.

- `adaptive7` with the evidence scorer kept 45, 29, 0 and 15 more answers than the prior FP32 `gate60` configuration in English, Korean, Chinese and Japanese development data. Estimated passage tokens decreased by 27.0%, 18.8%, 8.5% and 15.2%.
- A dictionary of literal word pairs used about 5.16 MB on the English development corpus. Storing word order reduced this to 1.77 MB. We checked all 9,676 ordered top-16 results. The query-time pair array still uses RAM.
- In an early run Japanese P95 was 50.67 µs. We profiled term expansion, posting lookup and scoring separately. Contiguous score arrays and block skipping brought the Japanese development scoring step from 14.67 µs to 9.33 µs. Native generation of the same ordered terms also reduced overhead. Final Japanese P95 was 35.92 µs. The intermediate timings come from separate runs.
- We tried selecting individual sentences with a linear classifier on overlap, rank, score and length features. At one threshold (0.006), held-out development articles gained two English hits but lost 20 Korean, 19 Chinese and three Japanese hits. We kept whole passages.
- We tested a bonus for the strongest sentence in each of 16 candidates. We divided matched IDF by (unique terms + 2) to the power 0.33 and multiplied by 2.4. We kept seven results and used 0.68 of the first score plus 0.10 of the seventh. The rule gained 42, 4, 0 and 6 development hits. Extra sentence data nearly doubled storage on the Korean set. Chinese P95 in the prototype rose from 19.72 to 39.25 µs. We excluded this variant from the shipped scorer.
- We tested a fixed-string whole-word ripgrep batch on Korean files. It reported six extra term–file pairs. For example, `km²의` matched `의`. We replaced the batch expression with literal space boundaries for the natural collections. All reported runs verify every output path.
- A single-thread ripgrep batch was slower on the generated corpus. We stopped a separate pilot that also limited individual lookups to one thread. Only complete three-trial results appear in the report.

**References and data**

- <a href="https://arxiv.org/abs/2407.03618">Lù, BM25S</a> motivates storing sparse term scores. We used the <a href="https://github.com/xhluca/bm25s">BM25S package</a> as a measured reference.
- <a href="https://www.sqlite.org/fts5.html#the_bm25_function">SQLite FTS5 scoring</a> gives the baseline formula. The <a href="https://www.sqlite.org/mmap.html">SQLite memory mapping guide</a> describes the mapped file control.
- <a href="https://github.com/quickwit-oss/tantivy-py">Tantivy Python bindings</a> and the <a href="https://github.com/BurntSushi/ripgrep/blob/master/GUIDE.md">ripgrep guide</a> describe the external search interfaces.
- <a href="https://nlp.stanford.edu/IR-book/html/htmledition/query-term-proximity-1.html">Manning, Raghavan and Schütze, Query-term proximity</a> describes why close query terms can help ranking. <a href="https://arxiv.org/abs/2310.04408">Xu et al., RECOMP</a> informed the sentence-selection experiment. We did not use its model or published performance figures.
- <a href="https://docs.python.org/3/c-api/buffer.html">CPython buffer protocol</a> describes access to the mapped posting data. <a href="https://github.com/openai/tiktoken">tiktoken</a> provides the prompt tokenizer.
- <a href="./languages.md">Original data sources and revisions</a> · <a href="https://rajpurkar.github.io/SQuAD-explorer/">SQuAD</a> · <a href="https://aclanthology.org/D19-1600/">CMRC 2018</a> · <a href="https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC">PlanTL-GOB-ES Spanish Question Answering Corpus</a>. We used local copies of public datasets. The recorded measurements contain no passage text or personal filenames.
