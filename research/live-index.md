**LiveIndex · 문단 한 건을 고친 뒤의 검색 비용**

2026-12-19 · Apple M4 · macOS · <a href="./live-index.html">한국어 / English 보고서</a> · <a href="../results/2026-12-19/live/">측정 원본</a>

**어떻게 달라졌나**

기존 `ImpactIndex`는 문서별 단어 점수를 먼저 계산해 파일에 저장한다. 문서 한 건의 길이가 변하면 전체 평균 길이가 달라진다. 그 문서에 없는 단어의 점수도 바뀔 수 있다. 기존 구현은 변경 사항을 반영하려면 파일을 다시 만들어야 했다.

`LiveIndex`는 문서 번호 순으로 분석한 단어와 연속된 문자를 32개 문서씩 압축해서 SQLite에 넣는다. 파일을 열 때 단어별 문서 번호와 빈도, 이웃한 단어 쌍을 메모리에 복원한다. 조회한 단어의 점수만 계산해 보관한다. 분석한 단어와 문자의 개수가 같으면 빈도가 바뀐 단어의 점수를 다시 계산한다. 단어 쌍은 전후 차이만 반영한다. 문서 수나 분석 후 길이가 달라지면 다음에 각 단어를 조회할 때 새 통계로 점수를 다시 계산한다.

- 수정 직후 빠른 검색이 필요한 로컬 프로그램에서 열어 두고 쓰기 좋은 방식이다. 디스크 크기와 메모리 사용량은 별개다. 원문은 호출자가 문서 번호에 맞춰 직접 관리한다. 압축된 색인으로 단어를 복원할 수 있으므로 원문처럼 보호한다.
- 인스턴스 하나는 한 스레드에서 사용한다. 다른 인스턴스의 변경 사항은 `open()` 후 보인다. 오래된 상태에서 저장하려 하면 실패한다. 삭제한 번호는 재사용하지 않는다. 삭제가 계속되면 빈 번호가 늘어난다.
- 문서 저장은 SQLite 트랜잭션 하나로 처리한다. 원문 파일의 변경과 색인 갱신이 한 트랜잭션에 들어가지는 않는다. 파일 변경 감지, PDF 해석, OCR, 원격 서비스, 분산 처리, 여러 사용자의 동시 처리량은 평가 범위 밖이다.

**저장 방식 선택**

한국어 문단 80개를 하나씩 늘리고 새 표식을 조회하는 <a href="../results/2026-12-19/live/block-pilot.csv">예비 실험 20개 조건</a>을 비교했다. 기본 4,096바이트 페이지에서 Zstandard 3단계로 문서 하나씩 저장하면 수정 중앙값은 0.545ms, 파일은 8.626MB였다. 32개씩 묶고 페이지를 1,024바이트로 바꾸면 0.929ms와 5.459MB였다. 같은 크기에서 6단계 압축은 5.134MB로 더 작았지만 수정에 1.376ms가 걸렸다. 최종 구현은 32개씩 묶는다. 기본값은 zlib 2단계이며 Zstandard 3단계를 선택할 수 있다. 이 수치는 구현을 결정하기 위한 단일 실행 기록이다.

메모리에서는 보통 문서 번호 24비트와 빈도 8비트를 한 숫자에 담고 점수 32비트를 더한다. 한 항목이라도 범위를 넘으면 그 단어의 목록만 넓은 형식으로 전환한다. 색인을 열 때는 최근 단어와 문자 조합을 임시로 기억한다. 키가 일치하는지 확인한 뒤 재사용하고 읽기가 끝나면 비운다. 드문 단어 하나만 찾을 때는 그 단어가 있는 문서만 평가한다.

**8개 자료에서 확인한 점**

- 86,512개 문서를 자료별로 따로 색인했다. 기존 고정 색인, 부분 수정이 가능한 zlib, Zstandard 순으로 파일은 89.37, 32.46, 30.13 MB였다. 처음 만드는 시간은 23.57, 12.24, 11.50초였다. 색인을 열어 둔 채 전체 질문을 다시 검색한 시간은 1.641, 1.343, 1.325초였다.
- 기존 FP32 근거 검색기와 두 압축 방식에서 38,536개 질문의 문서 번호와 점수를 순서대로 비교했다. 원본, 표식 교체, 길이 변경, 재시작, 삭제·추가 후 재시작의 다섯 상태에서 모두 같았다. QA는 상위 7개, BEIR는 자기 문서를 걸러내기 전 상위 11개를 확인했다. 삭제한 문서를 제외하고 기준 색인을 다시 만든 경우에는 결과를 원래 문서 번호로 바꿔 비교했다.
- 한국어 10,645개 문단에서 표식 한 개를 바꾸고 찾는 시간은 기존 4,225.41ms, zlib 2.06ms, Zstandard 1.30ms였다. 전체 재구축을 부분 수정으로 바꾼 효과다. 기존 색인과 Zstandard의 재시작 시간은 각각 0.135초와 0.465초였고, 검색 후 프로세스 상주 메모리 증가량은 63.86MB와 69.14MB였다. FiQA는 재시작이 4.11초에서 1.26초로 짧아졌다.
- 기존 검색기와 결과가 같으므로 같은 입력 선택 규칙을 쓰면 토큰 수도 같다. 원래 QA 질문 36,182개에서 프롬프트를 한 번씩 만들어 21,814,121개 입력 토큰과 정답 구간 34,211건을 확인했다.

**검색 엔진을 바꿔 보면**

8개 자료에서 같은 길이의 단어 교체 후 첫 조회까지 걸린 중앙값을 비교했다. Lucene이 변경을 저장하고 조회하는 시간은 IndexPier Zstandard의 7.16~21.81배였다. 실제 질문 32개까지 포함하면 4.39~17.83배였다. 첫 조회만 보면 8종 중 7종에서 SQLite FTS5가 IndexPier보다 빨랐다. 표식이 든 초기 파일의 합계는 Lucene 16.61MB, Tantivy 19.53MB, IndexPier Zstandard 30.13MB, FTS5 50.11MB였다. 특히 FiQA는 Lucene 6.93MB, IndexPier 17.35MB로 차이가 컸다.

한국어 문단에 서로 다른 표식 60개를 미리 넣고 같은 길이 교체 30회, 문단 끝에 글을 더하는 변경 30회를 번갈아 실행했다. 같은 길이 교체 후 새 단어를 찾는 시간의 중앙값은 SQLite FTS5 1.44ms, IndexPier zlib 1.70ms, IndexPier Zstandard 1.88ms, Lucene NRT 7.09ms, Lucene 저장 후 20.23ms, Tantivy 72.53ms였다. 이어서 같은 질문 32개를 검색한 시간까지 합치면 각각 273.28, 3.30, 3.59, 21.80, 31.06, 79.52ms였다. 새 표식은 여섯 방식에서 같은 문서를 찾아야 한다. 실제 질문은 점수식과 순위가 다를 수 있다.

QA 5개 언어에서 변경 후 뽑은 질문 9,600건에 같은 `adaptive7` 규칙을 적용했다. IndexPier는 5,609,472개 입력 토큰을 사용했고 정답 구간을 8,931건 남겼다. Lucene은 5,820,496개와 8,866건, Tantivy는 5,806,398개와 8,864건, FTS5는 5,671,795개와 8,859건이었다. 중국어에서는 IndexPier가 Lucene보다 토큰을 더 썼다. 질문은 다른 수정 뒤에 다시 뽑힐 수 있다. 모델을 호출하지 않았다. 입력 비용은 토큰 수에 사용자가 지정한 단가를 곱한 추정치다.

**English · Scope and results**

Use `LiveIndex` to edit a passage without a full rebuild. SQLite stores compressed groups of 32 analyzed passages. An open reader keeps an inverted index in RAM. It stores term frequencies and computes scores on first use. If the mean passage length or the number of passages changes, the next search for each term updates that term's scores.

The Zstandard variant reduced total disk use by 66.3% and warm search time by 19.2% across eight public collections. All returned IDs and scores matched the static FP32 evidence index for 38,536 queries in each of five states. A new process took longer to open the Korean collection. The static index took 135 ms. The Zstandard index took 465 ms.

In a separate test, SQLite FTS5 found a replacement term in 1.44 ms on the Korean collection. IndexPier with Zstandard took 1.88 ms. Lucene with a commit took 20.23 ms. Including the next 32 questions, these medians were 273.28, 3.59 and 31.06 ms. Each engine used its own scoring rules. We measured one client on one machine. These results do not predict server throughput.

Across eight collections, Lucene took 7.16 to 21.81 times as long as IndexPier with Zstandard for one committed marker swap and lookup. FTS5 won seven of these eight tests. The initial files with markers occupied 16.61 MB for Lucene, 19.53 MB for Tantivy, 30.13 MB for IndexPier with Zstandard and 50.11 MB for FTS5.

The five QA sets contributed 9,600 post-edit query instances. Queries can repeat. IndexPier used 3.63% fewer input tokens than Lucene and included an annotated answer in 65 more prompts. The index change alone did not reduce tokens. The cross-engine comparison uses different scoring functions. We did not run a model or measure answer accuracy.

**Try it locally · 실행 예시**

Run these commands from the repository root. The native build supports little-endian CPython on macOS and Linux with C11 and C++17 compilers. Use Python 3.14 with `compression.zstd` for the recorded comparison. The default storage codec is zlib.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements-research.txt
.venv/bin/python -m build_native --live
.venv/bin/python -m unittest -q test_live_index test_impact
```

```python
from contextlib import closing
from tempfile import TemporaryDirectory
from live_index import LiveIndex

with TemporaryDirectory() as folder, closing(LiveIndex(folder)) as index:
    index.build(["release starts Monday", "서울 회의 자료"], codec="zstd")
    index.replace(0, "release starts Tuesday")
    added = index.append("東京 meeting")
    index.apply({1: "부산 회의 자료"}, additions=["Madrid meeting"])
    index.delete(added)
    index.open()
    assert not index.rank("Monday")
    assert index.rank("Tuesday")[0][0] == 0
    assert index.rank("부산")[0][0] == 1
```

Use a persistent directory to keep the index. Call `build()` once and `open()` on later runs. Keep the original passages and their stable IDs for prompt construction. Treat the index as private. Its contents reveal words. Use one instance per thread. Reopen a separate reader to see external writes. The library rejects stale writers. Deleted IDs stay empty.

**Reproduce the measurements · 재현 방법**

The offline check needs only Python. It recomputes summaries from the recorded trials and checks the figures in the report. To repeat the experiment, use the data instructions in <a href="./languages.md">languages.md</a> and <a href="./efficiency.md">efficiency.md</a>. Put the QA files in `local-results`. Keep each BEIR ZIP file intact. The optional controls use JDK 25, JPype, Lucene Core, Tantivy and SQLite with FTS5. Set `JAVA_HOME` to the same JDK as `javac`.

```sh
python3 -m live_check --html research/live-index.html
py=.venv/bin/python
"$py" -m pip install -r requirements-comparison.txt JPype1==1.8.1
export PATH="$JAVA_HOME/bin:$PATH"
export PYTHONHASHSEED=20261219 PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export NUMBA_NUM_THREADS=1 RAYON_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
mkdir -p local-results
run=$(mktemp -d local-results/live.XXXXXXXX)
mkdir "$run/index" "$run/engines"
jar="$run/lucene-core-10.6.1.jar"
curl -fsSL https://repo.maven.apache.org/maven2/org/apache/lucene/lucene-core/10.6.1/lucene-core-10.6.1.jar -o "$jar"
for ds in scifact arguana fiqa; do
    curl -fsSL "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/$ds.zip" -o "$run/$ds.zip"
done
for ds in zh ko en ja es scifact arguana fiqa; do
    case $ds in
        scifact|arguana|fiqa) src="$run" ;;
        *) src=local-results ;;
    esac
    "$py" -m live_bench "$ds" "$src" --codecs zlib zstd --tokens > "$run/index/$ds.json"
done
for ds in ko en zh ja es scifact arguana fiqa; do
    case $ds in
        scifact|arguana|fiqa) src="$run" ;;
        *) src=local-results ;;
    esac
    "$py" -m live_compare "$ds" "$src" --jar "$jar" --tokens > "$run/engines/$ds.json"
done
"$py" -m live_check "$run" --all
```

**How to read the records**

- `index` compares the original native FP32 evidence scorer with two storage codecs. Each trial starts with text in RAM and an empty folder. Build time includes analysis, file creation and preparation for search. The report sums medians across individual collections. It uses three builds, six warm passes in rotating order, and seven single edits. The first pass is separate. A fresh process opens each file once. RSS is the change from before opening to after all queries. The OS file cache stays in place. MB means one million bytes.
- `one_edit` times a single synthetic marker swap through a successful lookup. The static control rebuilds the index. The live readers commit one block. `change_length` contains 31 rows per live codec. Each row gives nanoseconds to write, to run the first real query, to write and run 32 queries, and to repeat the same 32 queries. The first two values are part of the third. This measures the cost of updating scores after a change in length.
- `engines` uses six live writers with the same 60 initial markers. Each writer runs 64 warm-up queries. Swaps and extensions alternate, with 30 trials each. The order rotates. Each row contains three separate times in nanoseconds. They cover the write and refresh, the new marker lookup and 32 follow-up questions. The report sums the relevant parts of each row before it calculates the median or p95. P95 is the 29th sorted result out of 30. The test checks the old and new IDs outside the timer. It excludes VM startup, prompt assembly and token counting.
- Lucene uses the default BM25, an external key and numeric document values. It resolves IDs for the returned hits. The NRT control refreshes without a commit. Tantivy uses a single writer thread with a commit and reload. Contentless FTS5 gets both the old and new text. LiveIndex uses SQLite with synchronous FULL. Durability and scoring differ across engines. File sizes can vary during background merges.
- QA cases use the original question language. Edits only change a suffix, so annotated offsets stay valid. The post-edit prompt test uses the source version at the time of each search. Each language contributes 60 × 32 query instances. We counted `o200k_base` tokens in the instructions, question, selected passages and citations. BEIR checks ranking parity, not answer coverage.
- We also tested interrupted writes locally. The writer replaced 1,024 of 3,072 generated passages and appended one. An exit during the transaction left 3,072 original passages. An exit after commit left 3,073 passages with all edits. Both codecs passed SQLite integrity checks. This tests process exits, not power loss.
- In a separate local stress test, we started with 512 generated passages. Each of 100 batches replaced 80 passages, deleted 10 and added 10. Both codecs and a second reader matched 12,000 ordered NumPy reference results in total. We also tested document IDs across the 24-bit boundary with mostly empty slots. That boundary check is not a performance measurement on 16 million documents.
- All 13 live-index tests passed with Clang's undefined-behavior and bounds checks. On this Mac, AddressSanitizer stalled during its own startup before Python could load the extension. The sampled stack matched the initialization problem described in https://github.com/llvm/llvm-project/issues/200447. We have no AddressSanitizer result.

**Design references · 참고 자료**

- X. H. Lù, BM25S, 2024. Precomputed term scores provided the baseline. https://arxiv.org/abs/2407.03618
- C. D. Manning, P. Raghavan and H. Schütze, Introduction to Information Retrieval, section 4.5. Dynamic indexing motivates measuring updates separately from retrieval. https://nlp.stanford.edu/IR-book/pdf/irbookonlinereading.pdf#page=115
- SQLite rollback and FTS5 deletion semantics. https://www.sqlite.org/atomiccommit.html and https://www.sqlite.org/fts5.html#the_delete_command
- Python Zstandard support. https://docs.python.org/3/library/compression.zstd.html
- Apache Lucene reader refresh and internal IDs. https://lucene.apache.org/core/10_3_1/core/org/apache/lucene/index/DirectoryReader.html · This API reference is for 10.3.1. The experiment compiled and ran against 10.6.1.
- BEIR public test collections. https://github.com/beir-cellar/beir/wiki/Datasets-available
