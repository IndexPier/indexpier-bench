**IndexPier 0.1.0a5 · 읽기 전용 색인 선택하기 / Choosing a snapshot**

2026-12-20 · <a href="https://github.com/IndexPier/indexpier/tree/1b272b479c0f3d2925d1551f90603d2efbcad5fd">Engine</a> · <a href="../mapped_bench.py">Runner</a> · <a href="../results/2026-12-20/mapped-mac.json">macOS, 108 runs</a> · <a href="../results/2026-12-20/mapped-linux.json">Linux, 96 runs</a>

**어떤 형식을 선택할까**

- 편집하면서 같은 프로세스에서 계속 검색한다면 편집용 색인부터 사용하세요. Mac에서 공개 자료 8종을 반복 검색할 때 가장 빨랐습니다.
- 문서가 바뀌지 않고 프로세스를 자주 시작한다면 읽기 전용 색인을 비교하세요. 합성 로그 100만 건에서 첫 결과까지 걸린 시간은 compact가 51ms, SQLite 스냅샷이 56ms, 편집용이 873ms였습니다. SQLite는 파일 크기가 가장 작은 읽기 전용 형식이었습니다.
- Linux 가상 머신에서 프로세스 그룹의 메모리를 32MiB로 제한하면 compact가, 64MiB로 제한하면 mapped가 두 방식 중 빨랐습니다. 메모리 한도는 운영체제가 설정했습니다. 두 형식에 메모리 사용량을 고정하는 기능은 없습니다.

**Mac에서 측정한 비용**

영어·한국어·중국어·일본어·스페인어 질의응답과 SciFact·ArguAna·FiQA를 각각 검색했습니다. 전체 문서는 86,512개, 질의는 38,536개입니다. 아래의 파일 크기와 시간은 자료 8종의 합계입니다. 최고 메모리는 검색 프로세스 하나가 기록한 가장 큰 상주 메모리입니다.

- 편집용은 디스크 28.73MiB, 여는 시간 454.09ms, 반복 검색 0.683초, 최고 RSS 127.20MiB였습니다.
- SQLite 스냅샷은 82.75MiB, 7.53ms, 2.004초, 60.22MiB였습니다.
- mapped는 82.70MiB, 36.50ms, 1.707초, 69.73MiB였습니다.
- compact는 63.18MiB, 36.96ms, 1.752초, 55.86MiB였습니다.

열린 편집용 색인에서 내보내기는 방식별로 자료마다 한 번씩 측정했습니다. SQLite는 1.997초, mapped는 0.182초, compact는 0.210초가 걸렸습니다. 내보내는 프로세스의 최고 RSS는 각각 126.69MiB, 117.56MiB, 117.67MiB였습니다. 내보낸 뒤 편집용 색인을 보관하면 두 파일 용량이 모두 필요합니다.

**Linux에서 측정한 비용**

- 32MiB에서 반복 검색은 compact 3.329초, mapped 6.600초였습니다. FiQA에서 각각 1.313초와 4.653초가 걸렸습니다. 전체 차이의 대부분이 이 자료에서 나왔습니다.
- 64MiB에서는 compact 2.201초, mapped 2.050초였습니다. 최고 메모리 집계값은 각각 58.59MiB와 64.00MiB였습니다. 96개 프로세스가 모두 종료 코드 0으로 끝났고 스왑을 쓰지 않았습니다.
- 프로세스 RSS에는 공유 페이지가 포함됩니다. Linux가 프로세스 그룹에 부과하는 메모리와 다릅니다. 파일 캐시도 한도에 영향을 줍니다. 이 결과로 최소 메모리를 단정할 수 없습니다.

**점수와 토큰**

두 새 형식은 기존과 같은 순서로 문서 점수를 합산합니다. 파일을 열 때 전체 역색인을 복원하지 않습니다. 단어 쌍은 mapped에서 정렬된 정수로 읽고 compact에서는 32개 이상인 목록을 최대 64개씩 나누어 Elias–Fano 방식으로 압축합니다. 같은 길이나 점수를 공유하는 합성 로그에서는 중복된 값도 줄입니다. 이 효과는 자료에 따라 달라집니다.

각 운영체제에서 이전 실험의 문서 번호·순서·점수 해시와 일치했습니다. 순서를 섞은 반복 검색에서는 문서 번호와 AI 입력에 남길 문단을 확인했습니다. 문단이 같아 추가 토큰 절감은 없습니다. 모델이나 유료 API를 호출하지 않았습니다.

**Results in English**

Each collection had its own index. On one Apple M4, the editable reader had the fastest warm pass across the eight public collections. A read-only file was useful for short processes. Exporting a snapshot still required the full editable index in memory.

- The editable reader took 0.683 s for a warm pass. Peak process RSS was 127.20 MiB. The eight files used 28.73 MiB.
- The SQLite snapshot took 2.004 s. Peak RSS was 60.22 MiB. The files used 82.75 MiB.
- The mapped reader took 1.707 s. Peak RSS was 69.73 MiB. The files used 82.70 MiB.
- The compact reader took 1.752 s. Peak RSS was 55.86 MiB. The files used 63.18 MiB.

With a 32 MiB Linux cgroup limit, the compact reader took 3.329 s and the mapped reader took 6.600 s. The largest difference came from FiQA. At 64 MiB, the mapped reader took 2.050 s and the compact reader took 2.201 s. The limit includes memory charged to the group, such as file cache. Process RSS can include pages charged elsewhere.

**One million synthetic log entries**

This separate macOS test used the same generator and 768 queries as the <a href="./reopen.md">reload study</a>. These queries select subsets of the logs. A phrase common to every entry can cost more.

- Time from process launch to the first result was 873 ms for the editable reader, 56 ms for SQLite, 52 ms for mapped and 51 ms for compact.
- Warm search took 16.74 ms, 16.65 ms, 20.52 ms and 20.39 ms in that order. The highest search RSS was 373.45 MiB, 60.70 MiB, 66.84 MiB and 63.61 MiB.
- Disk use was 29.54 MiB, 58.00 MiB, 198.68 MiB and 116.19 MiB. One export from an open index took 1.879 s for SQLite, 0.438 s for mapped and 0.398 s for compact. The highest export RSS for compact was 403.59 MiB.

**Protocol and limits**

1. Use a Mac with Apple M4, 16 GiB of RAM and macOS 26.5.2 for the host measurements. The recorded run used CPython 3.14.4, SQLite 3.53.0, Zstandard 1.5.7 and snowballstemmer 3.2.1. We used the package dependencies without PyStemmer. We left the host page cache in place.
2. Verify the Zstandard editable files and packed queries against the recorded hashes. Open the editable index and call `freeze` once per format. Time only that call. Export RSS includes opening the editable index. CLI catalogs, raw text processing and file indexing are outside these measurements.
3. Run a fresh process for each combination of collection, format, memory setting and round. Shuffle the collections and rotate the reader order. The Linux test used only the two new readers. On both systems, pass the raw question to the public API. Request ten hits, or eleven for ArguAna. Select the snapshot reader by file header.
4. Verify every ranked ID and score on the first pass against the earlier record for that platform. Floating-point libraries can differ across platforms. Repeat all questions in a shuffled order. Time only `search` calls on this pass. Verify ordered IDs and the `adaptive7` prompt selection outside the timer. No model calls were made.
5. For each round, add the times of the eight public collections. Report the median of the three totals. For the log test, take the median of its three runs separately. Launch time includes interpreter startup, imports, opening the file and the first search. Open time excludes startup and the first search. On macOS, CPython 3.14.4 requests a disk sync before mapping a file. See the <a href="https://github.com/python/cpython/blob/v3.14.4/Modules/mmapmodule.c#L1744-L1749">CPython implementation</a>.
6. The Linux test used an offline AArch64 VM, one vCPU, 1,280 MiB of RAM, Debian 13 user space, GCC 14.2, SQLite 3.50.4, an ext4 work disk and kernel 6.10.14-linuxkit. We disabled swap per worker and cleared the guest page cache before each worker. We used a separate interpreter for the driver. The VM had no network adapter. We did not change the host cache.

The <a href="./budgets.md">earlier prototype study</a> used different formats and PyStemmer. The new files have the `IPR1` header and support larger document IDs. This release check measured IndexPier readers only. Compare times within one study.

**Check the archived records without installing the engine**

Run from the benchmark root with Python 3.14.

```sh
python3.14 -S mapped_bench.py --check results/2026-12-20/mapped-mac.json results/2026-12-20/mapped-linux.json
```

**Reproduce the macOS run**

Use a new folder under `local-results`. The download step uses the existing public input verifier, which also fetches a Lucene JAR. This test does not run Java. The preparation step checks file hashes. Different SQLite or Zstandard versions can change the file bytes.

```sh
set -eu
mkdir -p local-results
base=$(mktemp -d "$PWD/local-results/release.XXXXXXXX")
python3.14 -m venv "$base/env"
py="$base/env/bin/python"
"$py" -m pip install snowballstemmer==3.2.1 pathspec==1.1.1 \
  https://github.com/IndexPier/indexpier/releases/download/v0.1.0a5/indexpier-0.1.0a5.tar.gz
"$py" -m native_rivals.inputs "$base/input"
"$py" mapped_bench.py --prepare "$base/input" "$base/data"
"$py" mapped_bench.py "$base/data" "$base/work" "$base/mac.json"
"$py" mapped_bench.py --check "$base/mac.json"
```

**Reproduce the Linux run**

Use a disposable offline VM with a delegated cgroup v2 subtree. Copy the benchmark repository and the verified `data` folder to the VM. Install the same source distribution and dependencies in both the driver and worker environments. Set `driver` and `worker` to their absolute Python paths. Set `data` to the copied folder, `work` to a new directory, `result` to a new output path and `cg` to the delegated parent with memory accounting enabled. To reproduce guest cache handling, set `prepare` to a guest-only executable that syncs and clears the disposable VM's file cache. Omit `--before` for a run with the existing cache. Do not clear the host cache.

```sh
"$driver" mapped_bench.py "$data" "$work" "$result" --cgroup "$cg" --worker "$worker" --before "$prepare"
"$driver" mapped_bench.py --check "$result"
```

The <a href="../native_rivals/budget_worker.py">worker</a> records the timings and the two ranking checks. The <a href="../native_rivals/budgets.py">cgroup driver</a> verifies the applied limit, swap usage, peak charge and memory events. Each Linux worker has a 45-second timeout.
