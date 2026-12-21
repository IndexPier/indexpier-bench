# Wave 2B measurement protocol

Use a fresh worktree with Linux, CPU 2 available, Python 3.14 with development headers and Zstandard, a C++17 compiler, JDK 21, ripgrep and Git. Keep CPU 2 idle apart from the serial runner. Reserve space for two source revisions, the eight public collections, streams, indexes and scratch builds. There is no external inference service.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-native-rivals.txt pathspec==1.1.1 setuptools==84.2.1
taskset -c 2 bash wave2/run.sh
```

The runner downloads to an absent `local-results/`, verifies archive inputs and Lucene, and builds private copies of the two pinned core commits. If a feature branch is no longer advertised, fetch the pinned commit into `local-results/core` first. A restart reuses completed samples. Use a fresh worktree after changing code or inputs. No labels, prompt counts or public collection text enter the timed query processes.

To regenerate CSV values in memory from the committed raw files, compare bytes, and check the metric contracts offline, use the same Python environment and run these commands from the repository root.

```bash
python -m wave2.report --check
python -m unittest -v test_wave2
```

The check replays aggregation and validates measured-data digests, ranking hash references, public input pins and the generated golden workspace. Recreating rankings requires the full run. Timing is machine-dependent. `wave2/env.sh` fixes the hash seed and thread settings. Each independent process inherits affinity. Samples use seed 20261219 plus round number. Three fresh readers query the same primary build. Two isolated rebuilds supply the other build samples. The initial synthetic build follows dependency order so each live index exists before either export. Reader order and repeat builds are shuffled. CSV times are nanoseconds, bytes are unscaled, summaries use medians and ranges, and individual percentiles use nearest rank.

## Public collections

- Use the same eight ordered inputs as `native_rivals.run`. The target stream comes from the multilingual analyzer. Check that expanding IndexPier's run representation gives the same document terms and deduplicated query terms before measurement. The controls receive whitespace-separated terms. IndexPier consumes runs and expands them internally. Exclude text analysis, query file loading and preparation from the public timings. Include the respective bindings, term lookups, result conversion and SQLite expression construction.
- `variants.py` builds four experimental variants of the same C++ source, outside the product repository. A0 uses one BM25 family with k1 = 1.2, b = 0.75 and RSJ IDF floored at 1e-6. A1 varies the per-script parameters and word exponent. A2 enables only adjacent-word pairs. A3 enables the extra non-Hangul CJK character pass and the associated half weight. A4 uses the unchanged production scorer. A1, A2 and A3 are independent contrasts against A0.
- FTS5 uses a contentless ASCII table, optimize and VACUUM. Lucene and Tantivy use their built-in log(1 + odds) IDF and encoded length norms. Keep score differences, ties and quality deltas visible. Test weighted absolute nDCG differences against 0.001 for SQLite and 0.003 for the other controls. Cross-check A0 against the separate FP32 ImpactIndex at relative tolerance 1e-5 and absolute tolerance 1e-7.
- Retrieve ten hits, or eleven on ArguAna before removing the query's own document when present. Keep missing judgments in the denominator. Macro means give each collection equal weight. Query means weight by question count. The five QA collections also measure full-passage packets including instructions, question and citation labels. Score thresholds apply only to adaptive7. Fixed-budget prefixes stop at the first non-fitting passage within the top ten. Full3 and full5 take up to the named depth without a token cap.
- The process clock starts before spawning the Python worker and includes loading the engine, including JVM startup where applicable. The launch estimate adds open and first query. It excludes fixture loading, CLI output and shutdown. OS page caches stay enabled. Record the first 1, 10, 100, 1000 and 5000 queries of a fresh session for Korean and FiQA. Cycle shorter workloads. Warm for at least max(4096, query count) before the shuffled pass. Compute break-even from the open difference divided by the per-query warm saving, rounded up with minimum one. For CLI use the launch difference and add one query. Report infinity for zero or negative warm savings, even if launch is faster.

## Scale

S1 reuses the 16-token log generator. S2 uses synthetic Markdown with a unique ID, a clipped log-normal length and Zipf pseudowords within language. Mix English, Korean, Chinese and Japanese documents 65/25/5/5. The raw stream hash prefixes each document by its four-byte little-endian length. S2 uses English terms for the medium and high frequency probes, so this is a memory and selectivity test, not a language quality test. SHA-256 pins the uncompressed corpus. The generator checks all 768 query frequency sums per point.

Reader samples include query analysis and use one first query and 24 further priming queries before measuring 256 per bucket. Export timing starts after opening the primary editable index. Build high water and reader high water belong to different processes. RSS includes the Python runtime, which can trip the 3x raw-size rule on small corpora. Inspect the individual trigger names before attributing a transition to the scoring loop. A 300-second worker timeout or failure stays in the data. Incomplete triplets have no pooled latency.

## Agent workload

The checked-in [case definitions](golden.json) describe the required paths, line ranges, substrings, filters, decoys and mutations. The seeded background makes 1,200 files plus two ignore files. The reference enumerates eligible 32-line chunks independently. Hit credit requires the specified literal within a covering span at the right path, with the returned text checked against the current source. Heading-only credit is reported separately. Repeated text within one response counts as duplication.

Run each resident system in a fresh workspace per round. Shuffle cases and budget order. Count the entire JSON response with o200k_base. The main baseline has no filter API. The new core receives explicit filters and quoted phrases. SQLite uses SQL filters, ripgrep file and phrase selection, and live-text checks. Tantivy uses fielded Boolean and phrase queries. Both controls take up to 128 candidates and pack whole live passages in order without deduplication. The unicode61 appendix uses the stock FTS5 tokenizer on raw content. Neither the decoys nor the gold labels are passed as ranking hints.

Edit latency starts after the last write closes or rename/deletion completes. Measure an explicit refresh and first 1,000-token response. Count failures separately and use successful first responses for percentiles. This path includes reader reopen for IndexPier and excludes watcher debounce, MCP transport and LLM time. All budgeted queries are scored again after refresh. The six groups are designed stress cases, not a sample of production traffic.

The paired comparison sums all three runs per query and resamples the 64 query IDs together across engines 10,000 times with seed 20261219. The percentile interval describes case sensitivity in this synthetic set. Shared templates limit independence. The interval does not predict production performance.

## Reader memory

Public collection workers use Linux VmHWM for peak RSS. In the first run, fixture preparation raised the parent's high-water mark and child ru_maxrss retained it after exec. The recovery pass replays affected builds in scratch directories and readers on the original indexes, checks reader ranking hashes and takes only the new peak reading. It retains both the affected counter (inherited_ru_maxrss) and the full resample (peak_replay). The original timings remain paired. Fresh runs measure VmHWM directly and skip recovery. Scale workers already ran under a separate small coordinator and use ru_maxrss throughout.
