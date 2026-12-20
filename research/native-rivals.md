**IndexPier Bench · PISA, IResearch, Lucene and Tantivy**

2026-12-20 · Apple M4 · macOS arm64 · 한국어 / English

- <a href="./native-rivals.html">오프라인 비교 보고서</a> · <a href="./native-rivals.html#en">Interactive report in English</a>
- <a href="../results/2026-12-20/native-rivals.json">자료별 측정값과 입력 해시 · Measurements and input hashes</a>

**주요 결과**

- 8개 자료의 색인을 미리 연 뒤 질의 38,536개를 처리했다. 세 회차의 중앙값은 IndexPier 1.385초, PISA MaxScore 5.622초, Tantivy 6.245초, Lucene 9.638초, IResearch 14.521초였다. 원문 입력부터 Python 결과까지 걸린 시간이다. 자료별로도 IndexPier의 시간이 가장 짧았다.
- 상위 10개 문서의 순위 품질(nDCG@10)은 IndexPier 0.8802, Lucene 0.8687이었다. 8개 중 7개에서 IndexPier가 가장 높았다. 과학 논문을 찾는 SciFact에서는 IResearch 0.6870, Lucene 0.6867, IndexPier 0.6818 순이었다.
- 질의응답 36,182개에서 IndexPier는 Lucene보다 입력 토큰을 1,137,136개 덜 썼다(4.95%). 정답 구절을 보존한 질문은 34,211개와 33,998개였다. 512토큰 안에 정답 문단까지 넣을 수 있던 비율은 82.32%와 80.87%였다. 중국어에서는 IndexPier의 토큰 수가 0.23% 더 많았다. 스페인어에서 정답 구절을 보존한 질문은 1개 더 적었다.
- IndexPier의 색인 생성 시간 합계는 11.92초, 생성 중 최대 메모리는 466.5 MiB였다. 전체 색인은 28.73 MiB로 Lucene의 15.84 MiB보다 컸다. 검색 준비 후 프로세스 메모리는 IndexPier 180.8 MiB, PISA MaxScore 61.0 MiB, Lucene 302.9 MiB였다.
- 문서 57,638개의 FiQA 색인을 여는 데 IndexPier는 716.6 ms, PISA MaxScore는 9.2 ms가 걸렸다. 같은 색인을 계속 사용하면 약 4,373번 검색한 뒤에야 IndexPier가 이 차이를 만회하는 것으로 추정된다. 읽기 전용 IndexPier Snapshot은 14.6 ms에 열렸다. 검색 횟수가 적은 도구에서는 여는 시간이 중요하다.

**Findings**

IndexPier completed the warm pass in 1.385 s. PISA MaxScore took 5.622 s, Tantivy 6.245 s, Lucene 9.638 s and standalone IResearch 14.521 s. These times include analysis and Python calls. IndexPier led on nDCG@10 in seven collections. IResearch led on SciFact. On the five QA sets, IndexPier used 4.95% fewer prompt tokens than Lucene and kept the answer span for 213 more questions. Chinese used 0.23% more input tokens. Spanish retained one fewer answer.

Startup and memory limit the advantage. On FiQA, IndexPier took 716.6 ms to open. PISA MaxScore took 9.2 ms. The measured warm rates suggest a crossover near 4,373 queries per open. This estimate excludes process startup and cache warmup. The largest median warm process size was 180.8 MiB for IndexPier and 61.0 MiB for PISA MaxScore. IndexPier Snapshot reduced that figure to 75.6 MiB and increased total storage from 28.73 to 82.75 MiB.

**비교 범위**

8개 공개 자료에 문서 86,512개와 질의 38,536개가 있다. 자료마다 별도 색인을 만들었다. 검색은 매번 그 자료의 색인 하나에만 요청했다. 5개 언어의 질의응답 36,182개와 BEIR의 검색 질의 2,354개를 따로 집계했다. 개인정보, 모델 호출, 네트워크 검색은 사용하지 않았다.

한 사용자가 이미 열린 색인을 검색하는 상황을 측정했다. 원문 질의를 받아 Python에서 상위 문서 번호와 점수를 얻을 때까지 쟀다. AI 답변 생성, PDF 해석, OCR, 동시 요청, 파일 변경 감지와 색인 갱신은 측정하지 않았다. 갱신 실험은 <a href="./live-index.md">별도 기록</a>에 있다.

검색어를 미리 분석한 경우도 별도로 측정했다. 중국어 1,190개 질의에서 PISA MaxScore는 원문 입력부터 21.6 ms, C++ 호출만 9.4 ms가 걸렸다. IndexPier는 원문 입력부터 10.6 ms, 분석 후 호출에 5.1 ms가 걸렸다. 엔진마다 호출에 포함된 작업이 다르다. 각 엔진에서 분석과 연동에 따라 측정값이 얼마나 달라지는지 확인하는 용도다.

**결과를 읽는 법**

- 전체 검색 시간은 자료별 질의를 한 번씩 실행한 시간의 합이다. 각 회차에 속한 자료의 시간을 먼저 더하고 세 회차의 중앙값을 구했다. 긴 질문의 영향이 크다. 자료별 중앙값과 p95도 함께 확인한다.
- 색인 시간은 원문 분석부터 저장과 종료까지 한 번 측정했다. 단일 측정에서 작은 차이는 의미를 두지 않는다. 색인 크기는 종료 뒤 남은 파일의 논리적 크기다. 원문과 임시 파일은 제외했다.
- 검색 프로세스의 메모리에는 질의 목록, Python, 라이브러리와 JVM도 들어간다. 원문 문서는 들어가지 않는다. 검색용 색인을 하나씩 열어 측정했으므로 자료별 메모리의 최댓값을 사용한다. 색인 생성 프로세스는 원문도 읽는다.
- nDCG@10은 정답 순위를, Recall@10은 정답 문서를 찾은 비율을 본다. 질의응답은 지정된 원문 문단을 기준으로 평가했다. BEIR은 공개 관련성 판정을 사용했다.
- ArguAna의 1,406개 질의 중 5개는 정답 문서가 공개 원문에 없다. 모든 엔진에 같은 기준을 적용해 이 5개를 분모에 남기고 미검색으로 처리했다. 따라서 이 자료에서 가능한 Recall@10의 최댓값은 99.64%다.
- 근거 유지율은 AI에 보낼 문장에 정답으로 표시한 구간이 포함된 비율이다. 실제 답변을 생성하지 않았다. 토큰 수만 비교하면 근거를 적게 보낸 엔진에 유리할 수 있어 512토큰 안에 정답 문단이 들어오는 비율도 표시했다.
- 단발성 검색은 색인 열기 시간이 크게 작용한다. 보고서의 ‘한 세션 예상 시간’에서 질의 수를 바꿀 수 있다. 이 값은 선택한 각 색인을 한 번 여는 시간과 평균 질의 시간에 요청 수를 곱한 값의 합이다. 프로그램 시작과 준비 직후의 캐시 효과는 이 추정에서 제외했다.

**What the test measures**

One client submits one text query at a time to an embedded index. Each collection has a separate index. The measured path includes the query analyzer, language bindings, retrieval, and conversion to Python ID and score pairs. The run uses no remote service. The measurements apply to this hardware, corpus mix and integration.

- IndexPier 0.1.0a4 uses `Index.build(codec="zstd")` and the public `Index.search` call. The read-only Snapshot variant freezes the live index and uses the default 16 MiB posting cache budget. The process can use more memory. The build time includes the source build. The snapshot size excludes the temporary source index.
- Lucene 10.6.1 uses the existing `LiveLucene` control, Boolean SHOULD terms, default BM25, document frequencies, term frequencies and numeric document IDs. It retains the existing key field. A fresh reader opens the committed index. The query cache is off. The JVM uses `-Xms128m -Xmx1g` and the incubator vector module. The control uses JPype.
- Tantivy 0.27.0 uses one indexing thread, a whitespace field with term frequencies, a Boolean disjunction and a fast field for original IDs. It requests top hits without a total hit count.
- IResearch uses the standalone upstream revision `6348eeede29fc21f9305ad4cd5fe2b18b4f3f951`, a single immutable `1_5simd` segment, BM25, Norm2, memory-mapped reads and a strict WAND threshold. A single writer preserves row order. The adapter rejects a reader with multiple segments or deletes.
- PISA 0.8.2 uses the upstream SIMDBP block index, BM25 statistics, 40-posting score blocks and Block-Max WAND (BMW). The default case uses the upstream 8-bit quantizer. A second case uses the same quantized index format with MaxScore. The FP32 case stores frequencies and computes floating-point BM25 scores during search. The adapter constructs the postings from the same text stream, stores the vocabulary and score bounds, and keeps corpus order. It does not use document reordering or precomputed top-k thresholds. Setup, inversion and temporary writes are included in the build time.
- The Search Benchmark Game informed the PISA version and algorithm choice. Its IResearch entry uses SereneDB 26.03.1 with x86 vector code in the query path. This Mac run uses the standalone IResearch revision above. The measurements are independent of the published game. The game inputs, executables, analyzer and request types differ.

The classic controls receive the same multilingual term stream. English words use Snowball stemming. The analyzer indexes CJK characters and adjacent pairs. It queries pairs for longer CJK runs. Each query term occurs once in the control disjunction. IndexPier accepts the source text and applies its own evidence scorer. It can also weight individual characters and neighboring terms. Quality and latency measure these combined choices. The controls have different BM25 parameters, length normalization and tie behavior.

**Protocol**

1. Verify each input digest and count against `results/2026-12-19/live/index`. An independent Python process builds each index. It loads the documents before timing and closes the writer before measuring disk size.
2. Reopen the index in a new process. Reject an incorrect document count, duplicate IDs, invalid scores or incorrect order. Save ranked IDs and scores locally. Compare pruned and exhaustive traversal in each C++ control. The exhaustive query scores all matching candidates. It uses the same codec and scorer as the fast query, so the codec has its own round-trip check.
3. Use three fresh search processes for each configuration and collection. Run at least one full warmup pass, with a minimum of 4,096 requests. Shuffle the measured queries using the same seed for all engines in each round. Vary engine and collection order. Time only the search call. Each request returns 10 hits, or 11 on ArguAna. CPU time for prompt assembly and token counting is outside this timer. The OS file cache stays in place.
4. Run three additional passes with pre-analyzed queries for five engines. Verify the ordered IDs of every measured result against the audited output. Use these timings to check the effect of each integration. The timers cover different operations.
   - In a standalone JVM, construct the query and collector. Time only `IndexSearcher.search`. Resolve IDs after the timer stops.
   - Load the PISA MaxScore and IResearch libraries from a standalone C++ program. Time `bench_rank` with pre-analyzed terms. The call builds the query, runs the search and writes the IDs and scores to a preallocated buffer.
   - For IndexPier, call the pinned wheel's internal `_native.rank` with prepared runs. Exclude the analyzer and the final `Hit` conversion. For Tantivy, construct a Boolean query first, then time `Searcher.search`. Resolve original IDs after the call. Both of these timers include the Python extension boundary.
5. Count tokens and score quality from the saved rankings. Verify their hashes before reading them. For ArguAna, remove the matching query document before truncating to 10. There are 1,298 such ID and text matches. FiQA has 55 shared numeric IDs for different texts. Its question and answer identifiers are separate, so keep the answers.
   Five ArguAna judgments reference documents that are absent from the archive. Keep all 1,406 queries and count those five as misses for all engines. The maximum attainable recall for this archive is 1,401 / 1,406.
6. For each QA query, apply `context_bench.packet` with `adaptive7` to the top seven. The threshold uses 0.6 times the first score plus 0.2 times the seventh score if present. Count `o200k_base` tokens in the question, directions, passages and citations. Check that a labeled answer span remains in its source passage. Separately, check whether the full ranked prefix through that passage fits within 512 tokens, up to seven passages. This second measure does not depend on the scale of scores.
7. Report the median of three complete pass totals and the nearest-rank p50, p95 and p99 for each run. For groups, pool individual latencies before computing percentiles. Weight retrieval quality by query count. Sum file sizes and build times. For warm memory, report the largest collection median. Peak RSS is the highest individual process peak. On macOS, `ru_maxrss` is in bytes. `ps` supplies resident KiB for the other samples.

The sample price in the calculator is USD 1 per million input tokens. Change it to match an application. It excludes output tokens, caching, hardware costs and power. No billable model request was made.

**Porting and verification**

PISA's 0.8.2 queue appended an element and called `pop_heap` before restoring the heap. With libc++ on this Mac the initial English run had 1,910 unsorted outputs among 10,570 queries. The build adds `push_heap` before `pop_heap` when the queue is full. See upstream issue 504 at https://github.com/pisa-engine/pisa/issues/504 and the library precondition at https://eel.is/c++draft/pop.heap.

The ARM build uses the SSE-to-NEON headers bundled with IResearch. The pinned simdcomp unpacker passed `shift++` into a macro that could evaluate the expression twice. This corrupted one-bit gaps. The build moves the increment outside the macro at four call sites. After the two changes, the English quantized scores agreed with full-depth traversal on all 10,570 queries. The 0.8.2 reference source and all changes are pinned in `native_rivals/sources.json` and `native_rivals/build.py`. The tool also fixes the OpenFST copy constructor member name and compiler compatibility flags in the disposable IResearch build tree. No installed system library is modified.

The quantized BMW and MaxScore rankings match each other. Both match exhaustive scoring. IResearch also matches its exhaustive control. The FP32 comparison checks each score using a relative tolerance of 0.00002 and an absolute tolerance of 0.00000001. Ordered IDs differ for 134 of 38,536 FP32 queries. Full-depth scoring found exact ties at all affected ranks. In 112 cases the order changed. In 22 cases the result set changed. The report uses the actual fast path, including these differences. Both IndexPier modes return identical ordered IDs and scores throughout.

**Reproduce on Apple Silicon**

Use Python 3.14, uv, Xcode command line tools, CMake, Ninja, JDK 25, Boost headers, ICU 78 and LZ4. The recorded run used Apple Clang 17, Boost 1.92.0, ICU 78.3 and LZ4 1.10.0. The source pins use SHA-256 checks. The compiler works in a new folder. Set `wheel` to the path of an IndexPier 0.1.0a4 wheel. Run the commands from the repository root. If needed, set `--boost` to the folder that contains `boost/version.hpp`.

The measured wheel was `indexpier-0.1.0a4-cp314-cp314-macosx_26_0_arm64.whl`. Its SHA-256 was `9c87fae21946600b2cdd60e19dcf0448cb5820056cea8ce339e4ea2161649304`. A local rebuild can have a different wheel digest.

```sh
set -eu
mkdir -p local-results
base=$(mktemp -d "$PWD/local-results/rivals.XXXXXXXX")
export JAVA_HOME="$(brew --prefix openjdk@25)/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
uv venv --python 3.14 "$base/env"
py="$base/env/bin/python"
uv pip install --python "$py" -r requirements-native-rivals.txt "$wheel" ninja==1.13.2
export PATH="$base/env/bin:$PATH"
"$py" -m native_rivals.inputs "$base/input"
"$py" -m native_rivals.build "$base/lib"
jar="$base/input/lucene-core-10.6.1.jar"
RIVALS_BIN="$base/lib/bin" "$py" -m unittest test_native_rivals
"$py" -m native_rivals.run "$base/input" "$base/run" --bin "$base/lib/bin" --jar "$jar"
"$py" -m native_rivals.direct "$base/run" --bin "$base/lib/bin" --jar "$jar"
"$py" -m native_rivals.report "$base/input" "$base/run" "$base/result.json"
```

The first token count can download the public tokenizer encoding. Set `TIKTOKEN_CACHE_DIR` to a populated cache for offline scoring. Use `--cache DIR --offline` with `native_rivals.build` to reuse verified archives. Run the CPU-intensive steps one at a time. To check the stored results and the embedded chart without fetching data, run `python -m native_rivals.check`. Local working files contain public corpus text and per-query outputs. The portable report contains aggregate counts, timing statistics and digests.

**Sources**

- IndexPier · https://github.com/IndexPier/indexpier
- PISA and its research goals · https://jmmackenzie.io/publication/osirrc19/ · https://github.com/pisa-engine/pisa/tree/v0.8.2
- Turtle and Flood, Query evaluation: Strategies and optimizations (1995) · https://doi.org/10.1016/0306-4573(95)00020-H
- Ding and Suel, Faster top-k document retrieval using block-max indexes (2011) · https://doi.org/10.1145/2009916.2010048
- IResearch · https://github.com/iresearch-toolkit/iresearch/tree/6348eeede29fc21f9305ad4cd5fe2b18b4f3f951
- Search Benchmark Game · https://github.com/quickwit-oss/search-benchmark-game/tree/4c3b748649d7d18bcc53aff1d8f350f4fa11779f/engines
- SereneDB search benchmark · https://github.com/serenedb/serenedb/tree/v26.03.1/tests/bench/search-benchmark-game
- Lucene · https://lucene.apache.org/core/10_6_1/core/org/apache/lucene/search/IndexSearcher.html
- Tantivy · https://github.com/quickwit-oss/tantivy-py
- Data and prompt setup · <a href="./languages.md">QA collections</a> · <a href="./efficiency.md">SQAC and prompt selection</a> · https://github.com/beir-cellar/beir/wiki/Datasets-available
