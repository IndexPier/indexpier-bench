**IndexPier · 색인 로딩과 메모리 / Index load time and memory**

2026-12-20 · Apple M4 · 16 GiB · macOS 26.5.2 · CPython 3.14.4

<a href="./reopen.html">대화형 보고서</a> · <a href="./reopen.html#en">Interactive report in English</a> · <a href="../results/2026-12-20/reopen.json">Paired data</a> · <a href="../results/2026-12-20/reopen-rivals.json">Engine data</a> · <a href="../results/2026-12-20/reopen-cli.json">Folder data</a>

**이전 빌드와 비교한 결과**

두 빌드의 버전은 모두 `0.1.0a4`다. 엔진 커밋 `b149046`과 `5412237`의 소스 파일 5개씩을 `reopen.json`에 저장한 SHA-256과 대조했다. 두 빌드 모두 일치했다.

편집용 색인을 처음 여는 시간은 **746.1 → 453.5 ms**로 39.2% 줄었다. 공개 자료 8종을 각각 다른 프로세스에서 열고 회차별 시간을 합친 뒤 여섯 회차의 중앙값을 구했다. 각 회차에서 개선 후 합계가 작았다. 프로그램을 시작하는 시간은 제외했다.

- 같은 프로세스에서 닫았다가 다시 연 시간도 658.9 → 459.4 ms로 30.3% 줄었다. 처음 열고 첫 번째 검색까지 끝내는 데 걸린 시간은 749.4 → 456.9 ms였다.
- 준비 질의를 마친 프로세스의 상주 메모리(RSS)는 가장 큰 자료인 FiQA에서 **169.7 → 126.6 MiB**로 25.4% 줄었다. 패키지를 불러온 직후와의 차이는 140.3 → 97.9 MiB였다. 6회 중 관측한 최대 RSS는 170.1 → 127.1 MiB였다.
- 색인을 연 뒤 질의 38,536개를 처리한 시간은 706.2 → 696.7 ms였다. 6회 중 4회 단축됐다. 회차별 범위가 693.0~739.8 ms와 669.3~767.2 ms로 겹친다. 반복 검색 속도가 일관되게 향상됐다고 판단하기는 어렵다.
- FiQA 문서 57,638건을 열 때는 360.1 → 219.7 ms, KorQuAD 문서 10,645건은 139.5 → 102.5 ms였다. 언어마다 문서 수와 길이가 다르다.
- 읽기 전용 색인 8종의 첫 로딩 합계는 82.5 → 3.85 ms였다. 첫 검색을 포함하면 96.7 → 16.0 ms, 같은 프로세스에서 두 번째로 열면 3.32 → 2.99 ms였다. 첫 실행 때 불필요한 Python 모듈을 읽던 비용이 컸다. 읽기 전용은 검색 시 필요한 목록을 가져오므로 전체 질의 처리에는 2.003초가 걸렸다.
- 100만 건 합성 로그의 편집용 색인은 1,055.3 → 831.8 ms에 열렸다. 준비 후 RSS는 **459.4 → 370.0 MiB**였다. 읽기 전용은 59.9 MiB였고, 질의 768개를 처리한 시간은 17.45 → 17.68 ms로 소폭 늘었다. 반복 문구가 많은 16단어짜리 로그에 해당하는 결과다.

공개 자료 8종의 편집용 색인은 합계 28.73 MiB, 읽기 전용은 82.75 MiB였다. 두 빌드로 각각 만든 공개·합성 색인 20쌍의 파일 길이와 SHA-256이 모두 같았다. 이전 파일을 그대로 열 수 있었다. 재색인은 필요 없다. 문서 ID, 순서, 점수가 같아서 같은 문단 선택 규칙으로 AI에 전달하는 텍스트도 같다. 이번 변경으로 인한 추가 토큰 절감은 0이다.

**색인을 만들 때 드는 비용**

각 빌드로 한 번씩 생성했다. 공개 자료 8종의 생성 시간 합계는 5.471 → 5.176초, 생성 중 가장 큰 RSS는 319.6 → 275.4 MiB였다. 스냅샷을 내보내는 추가 시간은 2.007 → 2.059초였다. 100만 건 합성 자료는 생성 시간이 5.305 → 5.329초, 생성 중 최대 RSS는 474.1 → 382.4 MiB였다. 원문을 메모리에 올린 공개 자료와 문서를 생성기로 넘긴 합성 자료는 입력 방식이 다르다. 생성·내보내기는 한 번씩만 실행해 방향을 참고할 수 있는 수치다.

**폴더 명령으로 합성 문단 100만 개 처리**

파일 1,000개에 문단을 1,000개씩 넣었다. 이 실험은 기본 zlib 압축, 파일 경로, 줄 번호, 미리보기, 프로세스 시작과 종료, JSON 출력을 포함한다. 두 빌드의 순서를 교대로 바꿔 각각 4회 측정했다. 아래 메모리는 매 명령의 최대 RSS 중앙값이다.

- 한 프로세스에서 질의 768개를 처리했다. 편집용 검색의 최대 메모리는 **459.6 → 365.4 MiB**로 20.5% 줄었다. 시간은 2.977 → 2.479 s였다.
- 읽기 전용 검색은 63.3 → 55.5 MiB, 0.272 → 0.223 s였다. 원문과 편집용 색인을 다른 위치로 옮긴 상태에서 조회했다.
- 읽기 전용으로 내보낼 때는 485.8 → 399.2 MiB, 8.888 → 8.024 s였다. 최초 색인은 59.2 → 54.3 MiB, 문단 한 건씩 추가·수정·삭제한 뒤 갱신할 때는 41.8 → 36.5 MiB였다.
- 처음 색인을 만드는 시간은 16.019 → 16.369초로 2.2% 늘었다. 변경 없이 갱신할 때도 4.320 → 4.382초로 1.4% 늘었다.
- 파일 크기는 편집용 261.77 MiB, 읽기 전용 208.62 MiB로 유지됐다. 임시 폴더를 제외한 파일명, 줄 범위, 미리보기, 순위, 점수의 해시가 8회 모두 기존 기록과 같았다. 4개의 추가 질의에서 문단 변경을 확인했다.

**다른 엔진과 다시 비교한 결과**

이 실험에서는 개선한 패키지와 다른 엔진을 같은 비교 도구에서 실행했다. 개발 전후를 비교한 위 실험과 실행 시점, 불러온 모듈, 호출 경로가 다르다. 두 실험의 시간을 섞어 개선율을 계산하지 않았다.

- 색인을 열어 둔 상태에서 질의 38,536개를 처리한 3회 중앙값은 IndexPier 편집용 **1.469초**, 읽기 전용 4.593초, PISA MaxScore 5.810초, Tantivy 6.329초, Lucene 10.338초, IResearch 독립판 14.915초였다. 편집용의 회차별 시간은 1.469초, 1.424초, 2.019초였다. 원문 분석, 검색, Python으로 결과를 돌려주는 시간을 포함한다.
- 반복 검색만 재면 8종 모두 IndexPier 편집용이 가장 빨랐다. 각 회차에서 **색인 열기와 준비 후 전체 질의 시간**을 더해 중앙값을 비교하면 편집용 4종, 읽기 전용 3종, PISA MaxScore 1종으로 달라졌다. 엔진 시작과 준비 질의는 이 합계에서 빠진다. 8종의 합계는 편집용 2.452초, 읽기 전용 4.608초, PISA MaxScore 5.880초, Lucene 11.983초였다.
- 문서 57,638건에 질의가 648개인 FiQA에서는 PISA MaxScore가 열기와 준비 후 검색을 합해 224.5 ms로 가장 빨랐다. Lucene은 540.8 ms, IndexPier 편집용은 613.1 ms였다. 이 조건에서 편집용은 검색에 101.6 ms, 색인 열기에 511.5 ms가 걸렸다. 프로세스를 자주 종료하면 로딩 비용이 커진다.
- 자료별 준비 후 RSS 중앙값 중 가장 큰 값은 편집용 139.8 MiB, 읽기 전용 74.5 MiB, PISA MaxScore 61.1 MiB, Tantivy 60.7 MiB, Lucene 301.1 MiB, IResearch 57.9 MiB였다. 디스크에는 편집용이 28.73 MiB, Lucene이 15.84 MiB를 썼다.
- PISA의 8비트 Block-Max WAND는 합계 33.357초였다. ArguAna에서만 25.267초를 썼다. 같은 8비트 색인의 MaxScore는 같은 결과를 내면서 ArguAna에 2.176초를 썼다. 비교 대상은 여기서 가장 빨랐던 PISA MaxScore로 잡았다.
- 검색어를 미리 분석해 둔 별도 시험에서 IndexPier는 영어 10,570개에 139.0 ms, 한국어 18,573개에 526.9 ms가 걸렸다. Lucene은 각각 1,490.8 ms와 3,548.8 ms였다. Lucene은 JVM 안에서 검색 호출만 재고, IndexPier는 Python에서 C++ 확장을 부르는 구간을 포함했다. 이 값은 연동 비용이 결과에 미치는 영향을 살피기 위한 보조 지표다.
- 검색어를 미리 분석한 전체 38,536개 질의의 중앙값은 IndexPier 1.216초, PISA MaxScore 5.257초, Tantivy 5.382초, Lucene 8.651초, IResearch 14.216초였다. PISA와 IResearch는 독립 C++ 프로그램에서 호출했다. Tantivy는 Python 확장 호출을 포함했다.
- 8개 엔진 설정과 8종의 자료를 조합한 64건에서 각 설정의 순위, 점수, 품질 집계가 이전 측정과 일치했다. 새 실험의 상위 10개 순위 품질(nDCG@10)은 IndexPier 0.8802, Lucene 0.8687이었다. 질의응답 36,182개에서 IndexPier는 21,814,121토큰, Lucene은 22,951,257토큰을 썼다. 같은 문단 선택 규칙에서 4.95% 적었다. 중국어에서는 IndexPier가 887토큰 더 썼다. 오프라인 계산으로 모델 사용료는 발생하지 않았다.
- 엔진별 분석과 점수 계산 방식을 포함한 비교다. 특정 환경의 자료 8종에 한정한다. 같은 결과를 만드는 두 구현의 속도 차이는 앞의 전후 비교에서 확인할 수 있다.

**어디서 줄였나**

1. 편집용은 SQLite에서 32개 문서씩 압축된 분석 결과를 읽는다. 압축을 풀고 UTF-8을 엄격하게 검사한다. C++에서 단어별 문서 번호와 빈도, 인접 단어 목록을 만든다. FiQA의 초기 단계별 측정 1회에서 353.8 ms 중 목록 작성이 231.5 ms, 정렬 등 마무리가 52.0 ms, 압축 해제가 43.7 ms였다.
2. 짧은 단어는 최대 8바이트에서 첫 공백을 찾는다. 길이를 구분하는 비트를 붙여 실제 키가 같을 때만 캐시를 쓴다. 공간이 부족하면 원래의 단어 처리 경로를 쓴다. 초기 로딩이 끝나면 캐시를 해제한다.
3. 문서 하나에만 등장하는 단어의 정보는 단어 항목에 넣는다. 목록이 길어지면 문서 번호 배열을 직접 보유한다. 같은 문서에서 같은 단어를 다시 만났는지는 해당 단어에 기록한 마지막 문서 번호로 확인한다.
4. FiQA에서 인접 단어 정보는 중복 제거 후 728만 건이었다. 기존 배열은 약 1,117만 개의 64비트 원소 공간을 확보했다. 두 번호가 각각 16비트에 들어가면 이제 32비트 하나에 넣는다. 한쪽이라도 한도를 넘으면 그 목록만 넓힌다. 인접 단어가 일정하면 문서 번호만 저장한다. 번호까지 연속되면 구간 하나로 표현한다. 문서 사이에 공백이 생기거나 내부를 편집하면 목록을 복원한다.
5. 대량 로딩 시 문서 번호는 이미 증가하는 순서다. 긴 목록은 오른쪽 단어 번호만 8비트씩 안정 정렬한다. 내보낼 때는 기존의 64비트 형식으로 복원한다. 검색 점수 공식과 저장 형식은 유지했다.
6. 이 Python 버전의 `Path.as_uri()`는 `urllib.request`를 불러온다. 절대 POSIX 경로에서 SQLite가 해석하는 `%`, `?`, `#`를 직접 이스케이프했다. 드라이브가 있으면 기존 변환을 쓴다. CLI의 버전 조회, 파일 제외 규칙, 해시 계산과 내보내기 모듈은 필요한 명령에서 불러온다.

**채택하지 않은 실험**

아래 수치는 원인을 좁히기 위해 각기 다른 계측 코드로 시험한 값이다. 위의 교차 측정 결과와 직접 비교할 수 없다.

- 번호 폭만 줄인 시제품은 100만 건에서 RSS가 467.8 → 500.9 MiB로 늘었다. 항목별 추가 구조를 줄이고 동일한 인접 단어와 연속 번호를 따로 처리했다. 구간 표현만 켜고 끈 4회 비교에서 100만 건은 392.8 → 357.2 MiB였고 FiQA는 121.6 → 121.5 MiB였다.
- 큰 배열을 정렬 직후 정확한 길이로 다시 할당하자 FiQA의 RSS가 134.4 → 145.5 MiB로 늘었다. 문서 목록 배열을 약 1.5배씩 확장하는 방식도 100만 건의 RSS가 466.6 MiB여서 제외했다.
- 긴 단어 전용 캐시를 추가한 시제품에서 100만 건의 로딩 시간이 815.6 → 919.8 ms로 늘었다. 짧은 단어만 별도로 처리했다.

**검증과 한계**

- 편집용과 읽기 전용에서 매 회차 공개 질의 38,536개의 순위와 점수를 <a href="../results/2026-12-20/native-rivals.json">기존 실험의 기록</a>과 대조했다. 일반적으로 10개까지, ArguAna는 자기 문서를 제외할 수 있도록 11개까지 요청했다. 합성 자료는 두 빌드와 두 방식의 결과를 대조했다.
- CPython 3.14.4에서 61개 테스트를 통과했다. 3.10.19, 3.11.14, 3.12.12, 3.13.13은 각각 60개를 통과했다. 해당 환경에 `compression.zstd`가 없어 관련 테스트 하나씩을 건너뛰었다. macOS arm64에서 측정했다.
- 문서 추가, 교체, 삭제, 압축 정리, 재열기, 내보내기를 섞은 2,400개 무작위 배치를 비교했다. 두 분석기와 zlib, zstd를 사용했다. 전체 재구축 결과를 주기적으로 대조했다. 별도 AddressSanitizer와 UndefinedBehaviorSanitizer 검사에서 오류가 없었다. 누수 검사는 껐다.
- 처리 시간에는 OS 파일 캐시와 CPU 상태가 영향을 준다. OS 캐시를 지우지 않았다. 메모리는 프로세스 전체의 상주 크기로 Python, 쿼리와 파일 매핑을 포함한다. GPU나 모델 API를 사용하지 않았다.

**명령 한 번의 실제 시간**

설치한 `indexpier` 명령으로 저장소의 예제 파일 5개에서 `retry`를 검색했다. zlib 편집용 파일과 내보낸 읽기 전용 파일을 두 빌드가 공유했다. 실행과 종료, 질의 분석, 결과와 미리보기의 JSON 출력을 포함했다. 두 빌드 모두 24번씩 실행했고 순서를 번갈아 바꿨다. 편집용은 65.0 → 43.3 ms, 읽기 전용은 64.5 → 42.6 ms였다. 개선 후 첫 편집용 명령이 474.4 ms 걸렸다. 나머지 23회는 42.1~45.2 ms였다. 원인은 확인되지 않았고, 그 첫 실행을 포함해 중앙값을 구했다. 이전 빌드로 예제 색인을 만들어 그쪽 명령은 사전에 실행한 상태였다.

**Results in English**

We compared the build from `b149046b5cfb2bda4407bd6dd5d5b8df80772262` with the local source under test. Both wheels reported version `0.1.0a4`. The source and extension digests in `reopen.json` identify each build. The comparison used an Apple M4 with 16 GiB of RAM.

- The editable reader cut first-open time by **39.2%**, from 746.1 to 453.5 ms. It opened faster in all six aggregate rounds. Open time plus the first query fell from 749.4 to 456.9 ms. On the second open in the same process, the total fell from 658.9 to 459.4 ms.
- Warm process RSS fell from **169.7 to 126.6 MiB** on FiQA. This collection had the largest median. The increase over RSS after package import fell from 140.3 to 97.9 MiB. The highest peak in any public trial fell from 170.1 to 127.1 MiB.
- The warm pass took 706.2 ms before the change and 696.7 ms after it. The new build won four rounds. The time ranges overlap. This test shows a clear gain at startup and little change in warm search.
- The read-only reader loads postings on demand. Its first-open total fell from 82.5 to 3.85 ms. Open time plus the first query fell from 96.7 to 16.0 ms. The second open took 3.32 and 2.99 ms. Most of the first-open gain came from avoiding imports. A full warm pass took 2.003 s with the new build.
- On one million generated records, editable open time fell from 1,055.3 to 831.8 ms. Warm RSS fell from 459.4 to 370.0 MiB. Read-only RSS was 59.9 MiB. The read-only warm pass rose from 17.45 to 17.68 ms. Repeated phrases in these 16-word records favor range compression.
- The installed CLI searched five example files for `retry` 24 times per build and reader. Each command ran in a new process. The timer included launch, JSON output and exit. Median time fell from 65.0 to 43.3 ms for editable search and from 64.5 to 42.6 ms for read-only search. The first editable command with the new build took 474.4 ms. The other 23 took 42.1–45.2 ms. We kept the outlier. Its cause is unknown. The previous CLI had already built the example files.

**One build per configuration**

Building all eight public indexes took 5.471 s before the change and 5.176 s after it. The largest peak during construction fell from 319.6 to 275.4 MiB. Snapshot export took an additional 2.007 and 2.059 s. On one million records, build time rose from 5.305 to 5.329 s while peak RSS fell from 474.1 to 382.4 MiB. The public builds held the text in memory. The synthetic runs used a generator. These single observations do not establish a change in build speed.

**CLI test on one million passages**

We alternated build order over four rounds per version. Each figure is the median of four command runs. Memory figures show the maximum RSS per command. Times include startup, file I/O, JSON output and exit.

- One process answered 768 queries. Editable search used **459.6 → 365.4 MiB**, a reduction of 20.5%. Elapsed time was 2.977 → 2.479 s.
- Read-only search used 63.3 → 55.5 MiB and took 0.272 → 0.223 s. The source and editable index were offline.
- Snapshot export used 485.8 → 399.2 MiB and took 8.888 → 8.024 s. The initial build used 59.2 → 54.3 MiB. The update after an addition, replacement and deletion used 41.8 → 36.5 MiB.
- Initial build time rose 2.2% from 16.019 to 16.369 s. Refresh time with no edits rose 1.4% from 4.320 to 4.382 s.
- Editable and snapshot file sizes stayed at 261.77 MiB and 208.62 MiB. All eight trials matched the archived digest of file locations, previews, ranked hits and scores. Four more queries confirmed the edits.

**Independent comparison with other engines**

We ran the new wheel through the same driver as the controls. This second experiment ran at a different time and loaded additional modules. Do not use its absolute times to calculate the change between builds.

- With indexes open, median times for 38,536 queries were 1.469 s for IndexPier editable, 4.593 s for read-only, 5.810 s for PISA MaxScore, 6.329 s for Tantivy, 10.338 s for Lucene and 14.915 s for standalone IResearch. The editable times were 1.469, 1.424 and 2.019 s. Each search includes text analysis and the Python integration.
- The editable reader led all eight warm passes. Add the measured open time to the warm pass in each round, then take the median. Editable led four collections. Read-only led three. PISA MaxScore led FiQA. This sum excludes setup and warmup. Across all collections it was 2.452 s for editable, 4.608 s for read-only, 5.880 s for PISA MaxScore and 11.983 s for Lucene.
- FiQA had 57,638 documents and 648 queries. PISA MaxScore took 224.5 ms for open plus warm retrieval. Lucene took 540.8 ms. IndexPier editable took 613.1 ms. For that reader, the median open took 511.5 ms and the warm pass took 101.6 ms. Reuse an open handle when the application can keep it.
- The largest median warm RSS was 139.8 MiB for editable, 74.5 MiB for read-only, 61.1 MiB for PISA MaxScore, 60.7 MiB for Tantivy, 301.1 MiB for Lucene and 57.9 MiB for IResearch. Editable files totaled 28.73 MiB. Lucene files totaled 15.84 MiB.
- PISA 8-bit Block-Max WAND took 33.357 s in total, including 25.267 s on ArguAna. PISA MaxScore returned equal rankings and scores on the same 8-bit data and took 2.176 s on ArguAna. It was the fastest PISA configuration here. The engines use different ranking rules. These measurements apply to this workload and platform.
- In a separate probe with prepared queries, IndexPier took 139.0 ms for 10,570 English queries and 526.9 ms for 18,573 Korean queries. Lucene took 1,490.8 and 3,548.8 ms. The Lucene timer covers the search inside the JVM. The IndexPier timer includes a Python extension call. Use these probes to study the cost of integration.
- Across all prepared queries, median totals were 1.216 s for IndexPier, 5.257 s for PISA MaxScore, 5.382 s for Tantivy, 8.651 s for Lucene and 14.216 s for IResearch. Standalone C++ programs called PISA and IResearch. The Tantivy timer includes the Python extension call.
- We verified the original rankings, scores and quality metrics in all 64 engine and collection combinations. Overall nDCG@10 was 0.8802 for IndexPier and 0.8687 for Lucene. On the 36,182 QA queries, the same passage rule used 21,814,121 input tokens for IndexPier and 22,951,257 for Lucene. IndexPier used 4.95% fewer tokens overall and 887 more on Chinese. Token counting was offline. No model charge was incurred.

**Changes and checks**

SQLite stores groups of 32 analyzed documents. The editable reader decompresses each group, checks UTF-8, and rebuilds the posting lists. In one initial FiQA trace, postings took 231.5 ms of 353.8 ms. Finalization took 52.0 ms. Decompression took 43.7 ms.

- Keep a single posting in its term. Let larger lists own a contiguous array. Use the document number to identify repeated terms during a load. Check the complete short-word key before reuse. Release temporary caches after the load.
- Store a neighboring term ID and a document ID in 32 bits when both fit 16 bits. Widen each list independently. If the neighbor stays the same, keep only document IDs. Store consecutive IDs as a range. Expand the range on the first gap or an edit inside it.
- Document IDs arrive in order. For long lists, make stable counting passes over eight bits of the neighbor ID at a time. Restore the existing 64-bit format for export.
- Escape SQLite URI delimiters on absolute POSIX paths. Keep the existing conversion for drives. Load CLI dependencies for version lookup, ignore rules, hashing and export when a command needs them.

A prototype that only narrowed IDs raised RSS on a million records. Smaller growth steps and trimming large lists after sorting also raised RSS in exploratory tests. A separate long-word cache slowed loading. The final build excludes these changes. A four-run check of range storage reduced RSS from 392.8 to 357.2 MiB on a million generated records and from 121.6 to 121.5 MiB on FiQA. Those exploratory tools loaded different modules. Compare their results only within each test.

The two builds wrote identical files for both readers on all ten collections. Public files totaled 28.73 MiB for editable indexes and 82.75 MiB for snapshots. Existing files opened without migration. All 38,536 public queries matched the archived IDs, order and scores in both modes. The same passage selection gives the same input tokens. The engine changes alone save no additional tokens.

All 61 tests passed on CPython 3.14.4. Versions 3.10.19, 3.11.14, 3.12.12 and 3.13.13 each passed 60 tests and skipped the one that needs `compression.zstd`. We compared 2,400 randomized batches of additions, replacements, deletions, compactions, reopens and exports. We checked against periodic clean builds. AddressSanitizer and UndefinedBehaviorSanitizer reported no errors. Leak detection was off.

**Protocol**

1. Check the input counts and digests for SQuAD, KorQuAD, XQuAD Chinese, JaQuAD, SQAC, SciFact, ArguAna and FiQA. The eight collections contain 86,512 documents. Generate two more collections with 100,000 and 1,000,000 short log records. The generator and the 768 queries use the same rules as `standalone_run.py` at benchmark revision `44c94495b5fe597091057cbc7ca9433379155e78`.
2. Install each wheel in a separate environment. Build each collection once with Zstandard and export a snapshot. Check file sizes and SHA-256 digests. Use the previous build's files for both readers in both environments. Keep the OS file cache in place.
3. Run six paired rounds. Start a fresh Python process for each build, reader, collection and round. This gives 240 search processes. Shuffle collection and reader order with seed `20261220 + round`, starting at zero. Alternate which build runs first. Both builds see the same shuffled query order.
4. Load the query texts and import the package before timing the first open. Time the constructor and open call. Time the first query separately. The combined figure adds these two timers. Each closure and second open occurs after a full warm pass. The second open uses the same process. Its timer excludes close time.
5. Run at least 4,096 warmup requests and at least one full pass. Verify all IDs and scores against the archived ranking digest in input order. Request ten results, or eleven on ArguAna for self-match removal. Time the shuffled search calls. Keep validation, memory sampling and token counts outside these calls.
6. For each round, add time across separate collections. Report the median of the six sums. For RSS, report the largest of the collection medians. `ps` samples the process after import, after open, after warmup and after the measured pass. `getrusage` gives the process high-water mark. This includes the interpreter, query text, allocator and resident file pages. The peak counter does not reset between stages.
7. Run a separate comparison with the <a href="./native-rivals.md">native engine procedure</a> and the new IndexPier wheel. Hold the input digests, analyzers, control builds and scoring rules fixed. Use three rounds for the engine comparison. The runner imports other libraries and runs at a different time. Compare numbers within each experiment. For engine opens, the engine runner sums per-collection medians.
8. Use the pinned folder test to measure peak RSS for a single CLI child per command. Generate 1,000 files of 1,000 passages. Each passage starts with a log line and has 31 blank lines. This test stores the path, line range and preview. It uses zlib. Each search process handles 768 requests. Before snapshot search, move both the generated sources and the editable database out of the way. Compare the live and frozen JSON, then check the digest of IDs implied by file locations, scores, lines and previews against the archived fixture. Add, edit and delete one passage each. Check the changes with four queries. Alternate build order over four rounds.

**Reproduce**

Check the stored results and embedded charts offline from the benchmark repository root with Python 3.14.

```sh
python3.14 -m reopen_bench --check results/2026-12-20/reopen.json
python3.14 -m reopen_report
```

To run the paired test, put the engine checkout next to the benchmark repository. Use a C++17 compiler, Python development headers and uv. The commands export both commits to temporary directories. Each commit matches all five source digests in `versions`. The engine checkout stays in place.

```sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
engine="$(cd ../indexpier && pwd)"
mkdir -p local-results
base=$(mktemp -d "$PWD/local-results/reopen.XXXXXXXX")
uv venv --python 3.14 "$base/tools"
py="$base/tools/bin/python"
uv pip install --python "$py" setuptools==84.2.1 -r requirements-research.txt
for side in before after
do
  src="$base/$side/tree"
  mkdir -p "$src"
  rev=b149046b5cfb2bda4407bd6dd5d5b8df80772262
  if test "$side" = after
  then
    rev=5412237b6d0094620d07e94cc813d2edc8fc2b56
  fi
  git -C "$engine" archive "$rev" | tar -xf - -C "$src"
  (cd "$src" && "$py" setup.py bdist_wheel)
  uv venv --python "$py" "$base/$side/env"
  exe="$base/$side/env/bin/python"
  uv pip install --python "$exe" "$src"/dist/*.whl pathspec==1.1.1 snowballstemmer==3.2.1
  "$exe" -I -m unittest discover -s "$src/tests" -q
done
"$py" -m native_rivals.inputs "$base/input"
"$py" -m reopen_bench --before "$base/before/env/bin/python" \
  --after "$base/after/env/bin/python" --notes "$engine/examples/notes" \
  --inputs "$base/input" --work "$base/pairs" --result "$base/reopen.json" --rounds 6
"$py" -m reopen_bench --check "$base/reopen.json"
```

The input command downloads the public fixtures and the pinned Lucene jar. Reuse an existing verified input directory to work offline. The folder experiment uses the same installed wheels. The benchmark commit below is on the `bench/standalone-scale` branch.

```sh
mkdir "$base/driver"
git archive 44c94495b5fe597091057cbc7ca9433379155e78 standalone_cli.py standalone_run.py \
  | tar -xf - -C "$base/driver"
"$py" "$base/driver/standalone_cli.py" "$base/commands" \
  "$base/before/env/bin/indexpier" "$base/after/env/bin/indexpier" --size 1000000
"$py" -m reopen_report --collect-cli "$base/commands" --output "$base/reopen-cli.json"
```

Use the <a href="./native-rivals.md">engine comparison instructions</a> in another new directory. Set `wheel` to the wheel from `$base/after/tree/dist`. The recorded engine comparison reused the verified PISA and IResearch libraries. Its Java and C++ probes were compiled for the run. Keep each CPU benchmark separate. The input files and per-query hits stay in the working directory.

**Related work and implementation references**

- Lemire, Ssi-Yan-Kai and Kaser, *Consistently faster and smaller compressed bitmaps with Roaring* (2016). The paper studies when runs and arrays suit different distributions. IndexPier uses a range or a list for a single neighbor. It has no Roaring dependency. https://arxiv.org/abs/1603.06549
- Lemire and Boytsov, *Decoding billions of integers per second through vectorization* (2015). The paper provides background on the trade-off between compact integer storage and decoding work. The measurements here use the IndexPier scalar representations. https://arxiv.org/abs/1209.2137
- CPython 3.14.4, `Path.as_uri` and its local import. https://github.com/python/cpython/blob/v3.14.4/Lib/pathlib/__init__.py#L1163-L1167
- SQLite, URI filenames and escape sequences. https://www.sqlite.org/uri.html
- Input data, PISA variants, Lucene settings and ranking checks are described in <a href="./native-rivals.md">the engine protocol</a>. The pinned folder runner is at https://github.com/IndexPier/indexpier-bench/blob/44c94495b5fe597091057cbc7ca9433379155e78/standalone_cli.py
