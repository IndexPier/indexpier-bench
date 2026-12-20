**IndexPier Bench · 메모리 한도별 검색 성능**

2026-12-20 · Apple M4 · Linux AArch64 VM · 한국어 / English

<a href="./budgets.html">오프라인 비교 보고서</a> · <a href="./budgets.html#en">Interactive report in English</a> · <a href="../results/2026-12-20/budgets.json">실행 기록과 검증값 · Trial records</a>

**결론**

반복 검색에서는 메모리 한도에 따라 가장 빠른 구현이 달랐다. 32 MiB에서는 단어 쌍을 압축한 시험판, 64 MiB에서는 기본 시험판, 128·256 MiB에서는 기존 편집용 IndexPier가 앞섰다. 32 MiB에서 단어 쌍을 저장한 구간만 미리 읽기 설정을 조정한 후속 실험은 2.005초, 같은 실험의 PISA는 3.686초였다. 이 설정을 적용해도 금융 문서 자료인 FiQA에서는 PISA가 빨랐다.

총 1,250건의 실행을 세 실험으로 나눴다. 각 실행은 한도 하나, 검색 방식 하나, 자료 하나, 회차 하나에 해당한다. 시간 배율은 같은 실험 내에서만 계산했다.

**어떤 방식이 빨랐나**

공개 자료 8종을 각각 열고 한 번씩 검색한 뒤 질의 38,536개의 순서를 섞어 다시 검색했다. 아래는 시험판 두 가지를 기존 엔진과 번갈아 실행한 **두 번째 실험**의 회차별 합계 중앙값이다. 504개 프로세스가 모두 한도 안에서 검색을 마쳤다. 원문 입력부터 Python 결과를 받기까지의 시간을 측정했다.

- **32 MiB**. 단어 쌍을 압축한 읽기 전용 시험판은 2.999초, PISA MaxScore는 3.572초, Tantivy는 4.414초, 기본 시험판은 5.085초였다. 압축형의 전체 시간은 가장 짧았지만 FiQA 648개만 보면 압축형 1.850초, PISA 0.108초였다. BEIR 3종 합계도 Tantivy 1.327초와 PISA 1.338초가 압축형 2.302초보다 짧았다.
- **64 MiB**. 읽기 전용 기본 시험판은 1.113초, 압축형은 1.268초, PISA는 3.614초, Tantivy는 4.708초, 캐시를 16 MiB로 설정한 기존 스냅샷은 5.806초였다. PISA의 검색 시간은 기본 시험판의 3.25배였다. 작업별 최대 메모리는 기본 시험판 64.0 MiB, 압축형 59.3 MiB, PISA 49.6 MiB였다.
- **128 MiB**. 기존 편집용 IndexPier가 0.902초로 가장 빨랐다. 기본 시험판은 1.155초, 압축형은 1.254초, PISA는 3.553초였다. 프로세스 시작을 포함한 첫 검색 회차는 압축형 2.568초, 기본 시험판 2.572초, 편집용 2.670초였다.
- **256 MiB**. 기존 편집용 IndexPier 0.885초, 기본 시험판 1.161초, 압축형 1.310초, PISA 3.700초, Tantivy 4.814초, Lucene 8.584초였다. 편집용은 모든 자료에서 반복 검색 시간이 가장 짧았다. Lucene은 Python에서 JPype로 호출했다.

**처음 한 번만 찾는 경우**

256 MiB의 FiQA에서 편집용 IndexPier는 색인을 여는 데 297.75 ms, 기본 시험판은 0.90 ms가 걸렸다. 프로세스 실행부터 첫 결과까지는 각각 429.14 ms와 126.97 ms였다. 반면 색인이 이미 열려 있을 때 질의 648개를 다시 검색하면 편집용 57.63 ms, 기본 시험판 105.14 ms였다. 색인을 자주 여는 명령줄 도구에서는 시작 비용이 크다. 같은 색인을 계속 쓰는 서버에서는 반복 검색 시간이 중요하다.

**파일 크기와 변환 비용**

- 기존 스냅샷에서 기본 시험판으로 변환하니 8개 파일 합계는 80.17 MiB, 변환 시간 합계는 7.68초였다. 단어 쌍을 압축하면 60.64 MiB, 9.54초였다. 디스크 사용량은 기본 시험판보다 24.35% 줄었다. 두 변환의 최대 프로세스 RSS는 각각 37.66 MiB였다. 원문 색인을 만드는 시간은 별도다.
- 변환은 검색 한도 밖에서 진행했다. 최초 측정에서는 파일을 변환한 직후 부모 프로세스가 결과를 검증했다. 이전 검증의 메모리 최고치가 다음 변환 측정에 섞일 수 있어 모든 변환을 먼저 끝내고 검증하는 방식으로 분리해 다시 쟀다. 보고서에는 이 재측정값을 썼다. 16개 파일의 SHA-256과 모든 질의의 점수 해시가 첫 변환과 같았다. 초기 수치는 JSON의 `environment.first_conversions`에 남겨 두었다.
- 시험판은 벤치마크 저장소 안에 있으며 기존 IndexPier 제품이나 개인 문서 색인을 바꾸지 않는다. 새 파일을 사용하는 제품에는 갱신·복구·버전 호환 정책과 더 큰 색인의 검증이 필요하다.

**기존 방식만 비교한 결과**

첫 번째 실험은 편집용 IndexPier, 캐시 크기가 다른 스냅샷 3가지, PISA, Tantivy, Lucene을 비교했다. 총 626건 중 593건이 통과했고 메모리 부족 종료 4건과 시간 초과 29건이 있었다. 32 MiB에서는 기존 IndexPier의 어느 방식도 자료 8종을 모두 통과하지 못했다. 64 MiB에서는 편집용이 FiQA에서 메모리 부족으로 종료됐고 16 MiB 캐시의 스냅샷은 자료 8종을 모두 통과했다.

첫 실험 중 호스트 부하가 크게 변했다. 예를 들어 256 MiB에서 PISA의 세 회차는 3.507초, 10.777초, 10.012초였다. 두 번째 실험은 각 작업 실행 전에 별도의 연산으로 부하를 확인하고 경쟁 엔진도 새로 재었다. 서로 다른 실험의 시간을 나눠 속도 배율을 계산하지 않았다. 시간 초과가 더 큰 한도에서도 나올 수 있으므로 이 결과로 최소 메모리를 단정할 수 없다.

**검색 품질과 입력 비용**

- 모든 IndexPier 방식은 Linux에서 38,536개 질의의 상위 문서 번호, 순서, 점수가 같았다. 검색 방식만 바꾸면 프롬프트 입력량도 같다. 토큰 차이는 검색 엔진별 순위와 근거 선택 결과에서 나온다.
- 질의별 가중치가 같은 nDCG@10은 IndexPier 0.8802, Lucene과 Tantivy 0.8687, PISA 0.8647이었다. 8개 자료에 같은 가중치를 주면 각각 0.7323, 0.7221, 0.7106이었다. SciFact는 Lucene과 Tantivy 0.6867, IndexPier 0.6818이었다.
- 질의응답 36,182개에서 IndexPier는 입력 21,814,121토큰에 정답 구절 34,211개를 보존했다. PISA는 24,071,028토큰에 33,915개, Lucene과 Tantivy는 22,951,257토큰에 33,998개였다. IndexPier는 PISA보다 9.38%, Lucene·Tantivy보다 4.95% 적은 입력을 사용했다. 중국어에서는 Lucene보다 887토큰 더 썼고 스페인어에서는 정답 보존이 1개 적었다.
- 정답 문단까지 상위 문단을 순서대로 담을 때 512토큰 안에 들어간 질문은 IndexPier 29,786개, PISA 29,060개, Lucene과 Tantivy 29,262개였다. 입력 단가를 100만 토큰당 1달러로 가정하면 전체 입력 비용은 각각 21.81달러, 24.07달러, 22.95달러다. 실제로 모델을 호출하지 않았다.
- 읽기 전용 스냅샷은 82.75 MiB, 편집용 IndexPier는 28.73 MiB, PISA는 30.96 MiB, Tantivy는 18.21 MiB, Lucene은 15.84 MiB다. 각 색인 8개의 파일 크기를 합산했다. 시험판으로 변환해도 원래 색인을 유지하는 경우에는 두 용량을 더해야 한다.

**Findings in English**

We searched 38,536 public queries on eight separate indexes. We ran one worker at a time under a Linux memory limit. All 504 processes in the prototype comparison completed both passes. Each speed comparison below uses the median of three warm passes in that experiment.

- At **32 MiB**, the read-only EF prototype took 2.999 s. PISA MaxScore took 3.572 s. The result depends on the collection. On FiQA, PISA took 0.108 s and the EF reader took 1.850 s. Across the three BEIR collections, Tantivy took 1.327 s, PISA 1.338 s and the EF reader 2.302 s.
- At **64 MiB**, the plain mapped reader took 1.113 s. The EF reader took 1.268 s, PISA 3.614 s and Tantivy 4.708 s. The existing snapshot with a 16 MiB cache took 5.806 s. Peak charges were 64.0 MiB for the plain reader, 59.3 MiB for the EF reader and 49.6 MiB for PISA.
- At **128 MiB**, editable IndexPier took 0.902 s. PISA took 3.553 s. With startup included, the first pass took 2.670 s for editable IndexPier and 2.568 s for the EF reader.
- At **256 MiB**, editable IndexPier took 0.885 s. PISA took 3.700 s, Tantivy 4.814 s and Lucene through JPype 8.584 s. On FiQA, the plain mapped reader returned the first result in 127 ms. The editable reader took 429 ms. The editable reader then processed a warm pass faster.
- The follow-up study changed only the access hint for the EF file under 32 MiB. A hint limited to the word-pair section reduced median warm time from 3.273 s to 2.005 s. A hint for the entire file took 23.167 s. PISA took 3.686 s in that study. On FiQA, PISA still led at 0.126 s against 0.949 s for the targeted hint. The follow-up used the same data that motivated the change.
- The plain reader used 80.17 MiB of storage. The EF reader used 60.64 MiB. Converting all eight existing snapshots took 7.68 s and 9.54 s, respectively. Each conversion method had a peak process RSS of 37.66 MiB. We repeated the conversions before loading any output for verification. This separated verification memory from the next process. The bytes of all 16 files matched the first conversions. The initial records remain in `environment.first_conversions`.
- All IndexPier readers returned identical ranked IDs and scores in the Linux audit. Query-weighted nDCG@10 was 0.8802 for IndexPier, 0.8687 for Lucene and Tantivy, and 0.8647 for PISA. On SciFact, Lucene and Tantivy led. Across 36,182 QA questions, IndexPier used 21,814,121 input tokens and retained 34,211 answer spans. It used 9.38% fewer tokens than PISA and 4.95% fewer than Lucene and Tantivy. The two new readers did not reduce the token count further.
- The earlier baseline included 626 processes, 4 OOM kills and 29 timeouts. No existing IndexPier configuration qualified at 32 MiB. At 64 MiB, the editable reader did not complete FiQA. Host load varied during the baseline. Compare times within each experiment. Reported results apply to these integrations, data and hardware. The read-only formats are benchmark prototypes.

**메모리와 속도를 읽는 법**

각 자료의 색인은 따로 열었다. 전체 행은 86,512개 문서를 하나로 합친 색인의 성능을 뜻하지 않는다. 한국어 질의 18,573개가 전체 38,536개의 약 48%다. 한 언어의 성능이 중요하면 보고서에서 해당 자료를 선택한다.

- 메모리 한도는 작업 하나의 Linux cgroup v2 `memory.max`다. 검색 프로세스와 그 프로세스에 집계되는 파일 캐시 등을 포함한다. `memory.swap.max`를 0으로 설정하고 매번 한도와 실제 스왑 사용량을 확인했다. 32 MiB 한도에서 45 MiB 할당을 요청한 별도 검증 프로세스는 SIGKILL로 종료됐고, 커널이 기록한 최고치는 33,554,432바이트였다.
- 한도에 닿아도 끝까지 처리할 수 있다. 최고치가 32 MiB인 행은 한도 안에서 기록한 최대 사용량이다. 한도 없이 필요한 메모리나 최소 요구량을 나타내지 않는다. 공유 페이지와 파일 캐시의 집계 차이가 있어 프로세스 최대 상주 메모리(RSS)는 별도 항목이다.
- 커널의 `oom_kill` 증가와 45초 초과를 구분했다. 시계는 한 자료의 새 프로세스를 실행하자마자 시작한다. 첫 회차, 순서를 섞은 다음 회차, 결과 검사와 종료를 모두 포함한다. 해당 방식·자료·한도에서 한 번이라도 실패하면 이후 반복을 생략하고, 전체 시간 순위에서도 제외했다. 시간 초과만으로 메모리가 부족했다고 판단할 수 없다.
- **반복 검색**은 모든 질의를 한 번 처리하고 순서를 섞은 다음, 각 검색 호출에 든 시간을 합산한다. **실행부터 첫 결과까지**는 프로세스 시작, 엔진 준비, 색인 열기, 첫 질의가 모두 들어간다. **색인 열기**는 엔진 준비가 끝난 뒤 색인을 열고 문서 수를 확인하는 구간이다. 열기를 미룬 데이터는 이후 검색 시간에 반영된다.
- 전체 시간은 같은 회차에 측정한 자료 8종의 시간을 먼저 더하고, 세 합계의 중앙값을 취했다. 시작 비용을 포함할 때는 첫 질의가 중복되지 않도록 해당 질의의 시간을 한 번 뺐다. 가장 빠른 회차나 자료별로 유리한 설정을 골라 합치지 않았다. 최대 메모리는 모든 작업 중 가장 큰 값이다. p95는 자료별로만 계산했다.

**어떻게 바꿨나**

기존 읽기 전용 스냅샷은 SQLite에서 필요한 검색어의 문서 목록과 인접 단어 정보를 읽고 압축을 푼다. 캐시가 작으면 긴 질문에서 같은 목록을 여러 번 읽는다. Mac 예비 진단에서 ArguAna 1,406개로 상위 10개를 한 번씩 검색한 뒤 순서를 섞어 재검색할 때 캐시 1 MiB에서 목록 조회 145,212회, 16 MiB에서 3,417회를 관찰했다. 이 수치는 조회 횟수이며 디스크 읽기 횟수와 다르다.

시험판은 기존 스냅샷을 한 번 변환한다. 읽기 전용으로 매핑한 파일에서 검색어를 해시로 찾은 뒤 실제 바이트를 대조한다. 한 번 등장하는 단어는 문서 번호의 간격과 미리 계산한 길이 보정값을 사용한다. 반복 등장하면 문서 번호와 32비트 점수를 저장한다. 문서 3분의 2 이상에 등장하는 검색어는 전체 점수 배열을 저장한다. 두 단어가 이어지는 경우에는 단어와 문서 번호를 함께 저장하고 이진 탐색한다. 기존과 같은 순서로 점수를 더한다.

Mac에서 검색어별 점수를 모두 저장한 시안은 109.75 MiB, 문서 간격과 등장 횟수를 압축해 검색 때 점수를 계산한 시안은 68.26 MiB였다. 반복 검색 시간은 각각 1.51초, 3.47초였다. 두 방식을 혼합한 시안은 80.17 MiB, 1.54초였다. 이 수치는 하드 메모리 제한을 두지 않은 개발 중 예비 측정이다. 시안마다 자료 8종을 같은 순서로 세 번 검색해 회차별 합계의 중앙값을 구했다. 시안을 고르는 데만 사용했다.

기본 시험판 `IPM3`은 빈도에 따라 두 방식을 함께 사용한다. 이 방식은 색인을 열 때 전체 자료를 다시 구성하거나 검색 중에 같은 목록을 반복해서 푸는 비용을 줄인다.

기본 시험판에서 단어 쌍은 38.28 MiB를 차지했다. 그중 FiQA가 27.78 MiB였다. 압축 시험판 `IPM4`는 단어 쌍 목록을 최대 64개씩 나눈다. 블록의 첫 값과 순번을 뺀 정수를 하위 비트와 단조 증가하는 상위 값으로 나눠 Elias–Fano 방식으로 저장한다. 길이 32 미만의 목록은 원래 형식을 유지한다. 검색 시에는 블록의 첫 값을 이진 탐색하고 필요한 블록만 해석한다. 원문 질의와 정답 표시는 변환에 사용하지 않았다.

`native_rivals/mapped.py`와 `mapped.cpp`는 벤치마크 전용이다. 신뢰할 수 있고 사용 중 바뀌지 않는 다국어 v1 스냅샷을 전제로 한다. 한 색인에 삭제 공백이 없는 연속 문서 번호 1~65,535개, 단어 키 최대 65,535개, 키 길이 16,384바이트 미만, 파일 크기 4 GiB 미만, 상위 1~64개, 리틀 엔디언만 지원한다. 이 파일만으로 문서 내용을 표시하거나 변경 사항을 반영할 수 없다.

**파일 미리 읽기 실험**

32 MiB에서 문서 57,638개의 FiQA가 압축형의 전체 검색 시간 중 큰 비중을 차지했다. 같은 압축 파일에서 기본값, 파일 전체에 `MADV_RANDOM` 적용, 단어 쌍이 시작되는 페이지부터 끝까지만 적용하는 설정을 비교했다. 운영체제에 무작위 접근이 예상된다는 힌트를 주는 방식이다. 파일이나 기기 전체의 설정을 변경하지 않는다. 이 실험은 앞선 결과를 본 뒤 추가했다. 세 방식 모두 새 프로세스에서 같은 질의를 사용했고, PISA와 Tantivy도 함께 다시 측정했다. 결과는 32 MiB 조건에서만 해석한다.

세 회차 모두 단어 쌍 영역에만 힌트를 준 방식이 가장 빨랐다. 전체 8개 색인의 반복 검색 중앙값은 다음과 같다.

- 단어 쌍 영역만 지정한 압축형은 2.005초(1.890~2.167초)였다. 기본값 3.273초보다 38.73% 짧았다. 프로세스 시작을 포함한 첫 회차는 4.589초에서 3.642초로 줄었다.
- 같은 실험에서 PISA는 3.686초, Tantivy는 5.245초였다. 압축 파일 전체에 무작위 접근을 지정하면 23.167초로 느려졌다. 메이저 페이지 폴트 횟수 중앙값은 기본값 9,403회, 단어 쌍만 지정한 방식 20,227회, 전체 파일 548,394회였다. 횟수만으로 속도 차이를 설명할 수 없다.
- FiQA에서는 기본값 1.812초, 단어 쌍만 지정한 방식 0.949초, PISA 0.126초였다. 질의별 p95도 6.007 ms, 3.077 ms, 0.426 ms였다. 자료 8종을 합산한 순위가 개별 자료의 순위와 다를 수 있다.
- 이 결과는 같은 자료를 관찰한 뒤 조정한 탐색적 실험이다. 다른 크기의 색인, 다른 저장 장치와 운영체제에서 추가 검증이 필요하다.

**Protocol and limits**

- Host and guest. The host was an Apple M4 with 16 GiB of RAM and macOS 26.5.2. Apple Virtualization.framework ran an offline AArch64 guest with one virtual CPU, 1,280 MiB, Linux 6.10.14-linuxkit and Debian 13 user space. The working volume used ext4. Each trial started a new process. A separate driver ran outside its cgroup. The driver cleared the guest file caches before each process. It left the host cache intact. First-result times include the effects of the host cache.
- Runtime. The guest used CPython 3.14.4, SQLite 3.50.4, GCC 14.2, snowballstemmer and PyStemmer 3.2.1. Each reader took raw text and returned Python results. The worker loaded one query at a time from a packed file. Query decoding, result checks and prompt assembly were outside the timers for individual searches. The cgroup included the worker and its query buffers. The label and prompt evaluator ran separately.
- Engines. IndexPier used the local 0.1.0a4 sources from the later build in `reopen.json`. The editable reader and the SQLite snapshot used the existing files from the Mac test. The snapshot settings of 1, 4 and 16 MiB refer to its internal cache. The total memory limit was separate. The rivals used PISA 0.8.2 with 8-bit MaxScore, Tantivy 0.27.0 and Lucene 10.6.1 with JPype 1.8.1 and OpenJDK 25.0.5. The same Mac-built index files were reopened on Linux. See `native-rivals.md` for the PISA patches, scoring differences and corpus sources. IResearch and other PISA variants were outside this experiment. A separate offline build from the pinned PISA sources passed the codec test for 33 widths and 512 blocks per width. The rebuilt library had a different binary digest. Its exhaustive and pruned checks passed, and all 38,536 ranked outputs matched the measurement build.
- JVM. The worker included both Python and the JVM. Java used Serial GC, one active processor and an initial heap of 8 MiB. The normal profile allowed a 48 MiB heap and the vector module. The smaller profile used a 24 MiB heap and stopped compilation at tier 1. The baseline used the smaller profile at 32 and 64 MiB. A separate 128 MiB trial tested the smaller profile. These results apply to this integration. A standalone Java service has different costs.
- Design. The baseline tested seven configurations at each limit. The next experiment ran two read-only prototypes beside fresh controls. Each limit included PISA and Tantivy. The 64 MiB group also included Snapshot with a 16 MiB cache. The 128 and 256 MiB groups included editable IndexPier. The 128 MiB group included the smaller Lucene profile. The 256 MiB group used the normal Lucene profile. The driver shuffled collection and budget pairs and rotated reader order. Its seed was 20261220 plus the round number. A failed cell was never retried in the same experiment.
- Host activity. The first experiment ran during variable system load. Before each trial in the prototype and read-ahead experiments, the driver added the integers from zero through 999,999. If this took more than 24 ms, the driver waited one second and checked again. After 20 s, it proceeded even on a busy host. This check preceded the guest cache reset and worker launch. One of the 504 prototype runs required a second check. All 120 read-ahead runs passed the first check. The data includes the final probe times and the number of checks. The check did not select or remove any completed result. It cannot prevent load changes during a trial.
- Read-ahead study. The 32 MiB study tested the same EF file with default behavior, a random-access hint for the entire mapping and the hint only from the page containing the start of the word-pair section. PISA and Tantivy ran again. This exploratory study followed the first observations. Major fault counts cover the full worker lifetime. They do not count bytes read or physical host disk operations.
- Qualification. The kernel applied `memory.max` and disabled swap for each worker. A fresh leaf recorded peak charge, reclaim activity, major faults and kills. An OOM kill or a 45 s wall timeout ended the cell. This timeout includes startup, both passes, checks and exit for one collection. A reader qualified for an aggregate only if it finished three runs on every included collection. A charge at the cap can occur in a successful run. Peak RSS, peak charge and the minimum viable memory limit are separate quantities.
- Time. The worker ran every query in source order, then repeated all queries in a shuffled order. Warm time is the sum of the search calls in the second pass. The launch timer stops at the first Python result. Open time covers the open call and document count. Aggregate times are medians of three sums. Each sum uses all eight collections from the same round. The chart shows the observed range. This is a short experiment on a shared host. Background load varied. The ranges do not provide confidence intervals.
- Correctness. Each full first pass had to match the ordered IDs and exact scores in a separate guest audit. The timed pass had to reproduce the ordered IDs and prompt selection for each query. PISA also had to match its exhaustive traversal for every query. A separate full comparison checked each mapped reader against editable IndexPier. The reference uses the same runtime for each comparison. Token counts use the guest rankings, including tie order.
- Relevance. Each query has equal weight. SQuAD, KorQuAD, Chinese XQuAD, JaQuAD and SQAC contribute 36,182 QA questions. SciFact, ArguAna and FiQA add 2,354 retrieval queries. The scorer uses the top 10 hits. ArguAna asks for 11, removes the query document and keeps 10. Five missing ArguAna judgments remain misses. nDCG@10 rewards relevant documents near the top. It does not measure the correctness of generated answers.
- Tokens. For QA only, `adaptive7` selects up to seven passages. The threshold is 60% of the first score plus 20% of the seventh score when present. `o200k_base` counts instructions, question, evidence and citations. The separate 512-token test counts the complete ranked prefix through the target passage, up to seven passages. Enter a price per million input tokens in the report to estimate input cost. The default USD 1 is an example. The test made no model requests. Index conversion, electricity, storage, cached tokens and output tokens are separate costs.
- Scope. Each process searched one collection at a time. Both prototypes read trusted immutable files. They use 16-bit document and word IDs. The plain reader stores sorted word pairs as 32-bit integers. The EF reader uses fixed blocks with Elias–Fano codes for longer lists. Neither reader can update documents. This run excludes parsing, OCR, live updates, concurrent requests and the original build cost. Disk totals count the files each reader opens. Retaining the source index alongside a converted file takes more space.

**재검증 · Offline verification**

저장소 루트에서 아래 명령을 실행한다. 첫 명령은 외부 패키지 없이 한도, 스왑, 실행 순서, 실패 처리, 순위와 점수 해시, 집계값과 HTML 데이터를 확인한다. 원본 질의나 본문은 결과 파일에 넣지 않았다. 독립적으로 정답을 다시 채점하려면 아래의 원본 자료가 필요하다.

```sh
python3 -S -m native_rivals.budget_report
python3 -S -m unittest -q test_budgets
```

**Repeat the experiment on Linux AArch64**

Use engine commit `5412237b6d0094620d07e94cc813d2edc8fc2b56` for `source_tree`. The benchmark uses its own IPM3 and IPM4 readers. A later product release can use a different file format.

Use a dedicated Linux test machine or a disposable VM. Set `cg` to a delegated cgroup v2 subtree with memory accounting enabled for children. The test needs `memory.peak`, `memory.swap.max` and `memory.swap.peak`. The worker must be able to join a new child of this subtree. Use a disk-backed folder for scratch files. For a comparable run, use one CPU and a separate driver interpreter. Set `JAVA_HOME` for JDK 25. Install GCC, G++, Boost headers, libtbb.so.12, procps, tar, curl, uv and CPython 3.14 with headers. Set `source_tree` to the matching IndexPier source checkout. Keep the benchmark and product repositories separate.

The following commands create new local files. They download public inputs and verify the source archives. You can prepare them before disconnecting the VM. If you have the original index directory, reuse those files and run only the audit stage on Linux. A fresh build can change tie order or file sizes. For the recorded run, the Linux audit used the smaller initial Java heap. The rank checks must pass with both JVM profiles.

```sh
set -eu
mkdir -p local-results
base=$(mktemp -d "$PWD/local-results/budget.XXXXXXXX")
export PYTHONHASHSEED=0 RAYON_NUM_THREADS=1
export PATH="$JAVA_HOME/bin:$PATH"
uv venv --python 3.14 "$base/env"
py="$base/env/bin/python"
uv pip install --python "$py" -r requirements-native-rivals.txt PyStemmer==3.2.1 "$source_tree"
"$py" -m native_rivals.inputs "$base/input"
"$py" -m native_rivals.build "$base/lib" --linux-pisa --boost /usr/include
bin="$base/lib/bin"
jar="$base/input/lucene-core-10.6.1.jar"
indexes="$base/indexes"
out="$base/measurements"
"$py" -m native_rivals.run "$base/input" "$indexes" --bin "$bin" --jar "$jar" \
  --engines indexpier snapshot pisa-maxscore tantivy lucene --stages prepare build audit
inc=$("$py" -c 'import sysconfig; print(sysconfig.get_path("include"))')
mkdir -p "$base/extension/native_rivals"
g++ -std=c++17 -O3 -DNDEBUG -ffp-contract=off -fPIC -shared -I"$inc" \
  native_rivals/mapped.cpp -o "$base/extension/native_rivals/_mapped.so"
export PYTHONPATH="$base/extension:$PWD"
"$py" -m unittest -q test_budgets
"$py" -m native_rivals.budget_prepare "$indexes" "$indexes" "$jar" "$out"
"$py" -m native_rivals.budget_quality "$base/input" "$indexes" "$indexes" "$out/quality.json"
```

The tokenizer can fetch its vocabulary on first use. Complete this step before the offline run. Set `driver` to a separate CPython 3.14 executable and `before` to the path of your guest-only preparation hook. In the recorded VM, the hook synchronized the guest volume and cleared the guest file caches (Linux drop_caches value 3) before each worker. This affects the whole guest. Omit `--before "$before"` to leave caches intact on a shared system. Label that run separately.

```sh
run_budget() {
  "$driver" -B -m native_rivals.budgets "$indexes" --bin "$bin" --jar "$jar" \
    --python "$py" --parent "$cg" --scratch "$base" --before "$before" \
    --rounds 3 --timeout 45 "$@"
}
run_budget > "$out/standard.jsonl"
run_budget --paired --probe-ms 24 > "$out/paired.jsonl"
run_budget --limits 32 --probe-ms 24 \
  --modes packed packed-random packed-pairs pisa-maxscore tantivy > "$out/advice.jsonl"
"$py" -S -m native_rivals.budget_report --collect "$out" --output "$base/budgets.json"
```

The final command checks all three new trial logs and writes a separate result. To refresh the local chart for that run, add `--update-html`. The default verification command checks the recorded report in the repository. The three experiments have separate controls. Use times from the same experiment when you compute ratios.

**기술 자료 · References**

- Linux memory controller and memory events · https://docs.kernel.org/admin-guide/cgroup-v2.html
- Linux resource accounting across exec · https://man7.org/linux/man-pages/man2/getrusage.2.html
- Per-mapping advice for random page references · https://man7.org/linux/man-pages/man2/madvise.2.html
- Apple Virtualization framework · https://developer.apple.com/documentation/virtualization
- Source revisions and local patches · `native_rivals/sources.json` and `native_rivals/build.py`
- Retrieval evaluation and prompt rules · `native_rivals/quality.py` and `context_bench.py`
- Pibiri and Venturini, Techniques for Inverted Index Compression. Background on gap codes and compression tradeoffs · https://arxiv.org/abs/1908.10598
- Ottaviano and Venturini, Partitioned Elias-Fano Indexes, SIGIR 2014. The EF prototype uses a fixed block size and its own directory format · https://doi.org/10.1145/2600428.2609615
