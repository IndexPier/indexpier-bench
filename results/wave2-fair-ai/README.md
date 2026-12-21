# Wave 2B | What changed for a local search agent?

At 1,000 tokens the revised core found **86 of 96 required spans**, up from 74. It tied both multilingual controls on all 64 queries and used 67% fewer tokens per retained span than either. Its p95 query time was **329 ms**, driven by exact phrases. The next engineering priority is to narrow phrase candidates while retaining the live-file check.

These are single-machine results pending independent review. The public retrieval, scale and agent workloads have different timing boundaries. [Protocol and setup](../../wave2/README.md) · [raw JSON](../wave2b/) · [scenario definitions](../../wave2/golden.json)

## Measurement conditions

- Linux 7.0.0-42 x86_64, i5-9400F, CPU 2, 48,213,940 KiB physical memory reported by Linux. Python 3.14.4, GCC 15.2, SQLite 3.46.1, Tantivy 0.27.0, Lucene 10.6.1 on Java 21, ripgrep 16.0.0, tiktoken 0.14.0.
- Bench base `a5e4257`. Isolated source builds of IndexPier `c850881` and `c77f55e`. Seed and Python hash seed 20261219. One thread for OMP, OpenBLAS, MKL, NumExpr and Rayon. Serial jobs, three rounds, warm OS page cache. No system cache flush. Each table uses the median of three observations. CSV files include ranges and nearest-rank percentiles. Totals across collections add the individual medians.
- In the public run, the parent process inflated the initial peak RSS counters. We repeated 64 builds and 30 reader samples for Linux VmHWM, verified replay ranking hashes and kept the original timings. The affected counters and replays are retained in JSON. Scale workers used a separate lightweight coordinator. Reader RSS includes the runtime and query buffers.
- The agent fixture changes during each round. Shuffling edits changes some non-required output, so the improved core and controls have different response hashes across rounds. Strict recall was unchanged. Public retrieval ranking hashes were stable across all three reads of every engine and collection.

## 1. Matched unigram BM25

86,512 documents and 38,536 questions across eight public collections. All four engines received the same multilingual terms with deduplicated query terms, k1 = 1.2 and b = 0.75. A0 has no pair bonus or extra CJK pass. A0 and SQLite use floored RSJ IDF. Lucene and Tantivy use log(1 + odds) and quantized length norms.

| Engine | Query-weighted nDCG@10 | Macro nDCG@10 | Recall@10 | Build s | Open ms | Warm pass s | Disk MB |
|---|---:|---:|---:|---:|---:|---:|---:|
| IndexPier A0 | .868761 | .724536 | .941973 | 1.400 | 739.0 | 1.034 | 30.13 |
| SQLite FTS5 | .868761 | .724536 | .941973 | 4.592 | 119.9 | 378.423 | 50.11 |
| Tantivy | .868715 | .722132 | .941198 | 2.305 | 2.5 | 6.116 | 19.10 |
| Lucene | .868715 | .722132 | .941198 | 16.715 | 3761.9 | 14.510 | 16.61 |

The weighted gaps passed both cutoffs. SQLite matched exactly (limit .001), and each other control differed by .000047 (limit .003). ArguAna alone differed by .02055 (.40910 vs .38855). We removed 1,298 self hits and kept five missing judgments in the denominator. An independent FP32 ImpactIndex checked 386,419 returned positions including ArguAna depth 11. There were zero ID or score errors at relative tolerance 1e-5 and absolute tolerance 1e-7.

The warm timings include bindings and retrieval on prepared input. They exclude text analysis, token counting and label checks. These numbers depend on the adapters and query mix, especially long FTS5 OR queries. A0 trades a bigger file and longer open than Tantivy for a faster warm pass.

[Matched runs](../wave2b/fair-bm25.json) · [FP32 checks](impact-check.csv) · [all engines](overall.csv) · [per collection](scores.csv) · [timing ranges](timings.csv)

## 2. Which scoring features help?

A1 through A3 each enable a single feature group relative to A0. A4 runs the full original scorer. The individual effects need not add up.

| Variant | nDCG@10 | Δ vs A0 | Recall@10 | Warm pass s | Open ms |
|---|---:|---:|---:|---:|---:|
| A0 baseline | .868761 | 0 | .941973 | 1.034 | 739.0 |
| A1 parameters and exponent | .875580 | +.006819 | .943997 | 1.027 | 738.5 |
| A2 adjacent pairs | .872659 | +.003897 | .943347 | 1.183 | 1003.8 |
| A3 CJK second pass | .869549 | +.000788 | .942233 | 1.086 | 738.8 |
| A4 full | .880242 | +.011480 | .945819 | 1.248 | 1000.9 |

A4 costs 20.6% more warm time, 35.4% more open time and 25.7% more build time than A0. Disk size was unchanged. The largest per-collection p95 rose 32.9% and maximum warm RSS rose 3.0%. SciFact nDCG fell from .68940 to .68179. The small weighted A3 effect includes a larger gain on Japanese (.90792 to .91475).

On 36,182 QA questions, adaptive7 retained 93.79% with A0 at 624 mean tokens and 94.55% with A4 at 603. This threshold has no hard budget. At fixed 500 / 1,000 / 2,000 token caps, the score-independent prefix retained **80.13 / 92.07 / 95.37%** with A0 and **81.57 / 92.88 / 95.84%** with A4. A4 full3 and full5 retained 93.05% and 95.04% at 882 and 1,461 mean tokens.

[Scorer runs](../wave2b/ablation.json) · [packet counts for all policies](packets.csv)

## 3. How long until the warm advantage pays back?

The launch clock includes process and runtime initialization, opening and the first query. Prepared fixture loading, printing and shutdown are excluded. These are fresh processes on a warm OS cache. The break-even model compares one opening per session. Equal or higher warm cost yields infinity by rule. All measured A0 and A4 comparisons here had positive warm savings.

| Collection vs Tantivy | A0 open / launch break-even (queries) | A4 open / launch break-even | A4 / Tantivy launch ms | A4 / Tantivy warm µs per query |
|---|---:|---:|---:|---:|
| Korean | 1992 / 1933 | 2026 / 1969 | 296.64 / 55.00 | 28.59 / 151.38 |
| FiQA | 433 / 424 | 709 / 699 | 525.08 / 55.86 | 187.34 / 859.82 |

Observed session time in milliseconds including startup, A4 / Tantivy. Each checkpoint samples a prefix of the same process session.

| Collection | 1 | 10 | 100 | 1,000 | 5,000 |
|---|---:|---:|---:|---:|---:|
| Korean | 297 / 55 | 297 / 57 | 301 / 71 | 330 / 205 | 438 / 798 |
| FiQA | 525 / 56 | 529 / 64 | 552 / 142 | 726 / 921 | 1474 / 4359 |

The worst absolute median A4 launch-model error across these ten checkpoints was 2.07% (FiQA, 1,000). Short sessions can deviate more in the open-only model. For one Korean query that model underestimated Tantivy by 26.69%.

[Raw sessions](../wave2b/cold-warm.json) · [all break-even estimates](break-even.csv) · [predictions, observations and signed errors](checkpoints.csv)

## 4. Scale and the first bottleneck

Both synthetic tracks completed all three rounds at every point for five engines. Each point has 256 rare (B1), medium (B2) and common (B3) queries each. This workload includes query analysis. S1 is structured logs and S2 is variable-length multilingual Markdown with synthetic words. S2 medium and common probes use English terms. The scale comparison uses each engine's normal ranking path.

| Editable | Documents | Open s | B1 p95 ms | B2 p95 ms | B3 p95 ms | Disk MiB | Peak reader MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| S1 | 10k | .018 | .004 | .011 | .022 | .26 | 39.37 |
| S1 | 100k | .221 | .004 | .038 | .133 | 2.83 | 78.97 |
| S1 | 500k | 1.116 | .006 | .201 | .660 | 14.65 | 199.02 |
| S1 | 1M | 2.268 | .008 | .546 | 1.727 | 29.54 | 337.41 |
| S2 | 10k | .098 | .004 | .020 | .030 | 2.03 | 50.70 |
| S2 | 100k | 1.244 | .004 | .110 | .130 | 21.55 | 181.02 |
| S2 | 500k | 8.093 | .006 | .582 | .618 | 116.85 | 737.46 |
| S2 | 1M | 16.424 | .010 | 1.668 | 1.575 | 233.68 | 1321.77 |

- The first formal trigger was **10k on both tracks**. Process RSS exceeded 3× raw bytes (34.92× and 7.34×). The runtime dominates small inputs. This ratio alone cannot diagnose a ranking bottleneck.
- The first absolute memory trigger was **500k on S2**. At 1M the mapped reader cut peak memory to 142 MiB and opened in 0.31 ms but used 865 MiB on disk. The SQLite snapshot used 75 MiB of peak memory, with 11.07 ms B3 p95.
- The first latency trigger was **1M on both tracks**. From 500k to 1M the p95 growth divided by document growth exceeded 1.25 on B2 and B3. Editable B2 was 2.03× and 1.97× the Tantivy time. Editable B3 still beat Tantivy (1.727 vs 8.690 ms and 1.575 vs 4.253 ms). Editable never crossed 10 ms. Profile medium-frequency accumulation and test pruning against exact top-k before choosing a new algorithm.

[Raw timings and frequencies](../wave2b/scale-curve.json) · [all points, ranges and trigger labels](scale.csv)

## 5. Agent evidence under a hard token cap

1,200 files plus ignore rules, 9,955 initially eligible passages, 64 queries across six scenarios. Each response includes the full serialized JSON. The same strict recall held at 500, 1,000 and 2,000 tokens. The tables below use 1,000 tokens. A required span needs live text, a matching path, a covering line range and the required literal.

| System | Spans | Complete queries | Tokens per retained span | Duplicate % | Query p50 / p95 ms | Edit p50 / p95 ms |
|---|---:|---:|---:|---:|---:|---:|
| IndexPier c850881 | 74/96 | 42/64 | 51.9 | 0 | .36 / .83 | 334.13 / 350.75 |
| IndexPier c77f55e | 86/96 | 54/64 | 97.0 | 0 | 1.71 / 329.34 | 86.86 / 583.54 |
| Multilingual FTS5 + rg | 86/96 | 54/64 | 297.2 | 36.96 | 4.06 / 13.59 | 24.16 / 27.56 |
| Tantivy | 86/96 | 54/64 | 297.2 | 36.96 | 2.12 / 6.84 | 47.81 / 55.90 |
| Appendix, unicode61 + rg | 77/96 | 45/64 | 262.9 | 38.68 | 2.54 / 13.56 | 19.08 / 27.30 |

- **Safety gates passed in this fixture.** No stale citation, live-text mismatch, filter violation or budget overflow in 576 revised responses and 30 additional first responses after edits. The old version had 28 filter violations per 64-query pass at each budget. Its lower token use came with lower recall and missing filter support.
- **All strict gains came from S1.** Complete rule-plus-exception responses rose from 0/12 to 12/12, above the 30 percentage point gain target. Overall recall rose from 77.08% to 89.58%. The paired 95% bootstrap interval for the gain was +6.59 to +18.45 points. Both multilingual controls tied the revised core on all 64 cases. The control packers take whole passages in order without deduplication. The token gap reflects this policy too.
- All ten strict misses were S5 heading cases. The core supplied the title in separate heading metadata. Counting those titles would give 96/96, outside the strict metric. S4 multilingual hits were 12/12 for the revised core and both multilingual controls and 3/12 for stock unicode61.
- **Latency remains a problem.** In S3 the revised phrase path can scan remaining passages. S3 p50 was 323.20 ms. Full-workload p95 ranged from 327.54 to 331.15 ms. S6 measures explicit refresh and first search including reader reopen, excluding watcher delay and MCP. All ten edits succeeded per round. The two ignore-file changes required full reconciliation and took median 575 and 584 ms. With ten edits per round p95 is the maximum. Optimize phrase selection and ignore-rule changes separately.
- The compact synthetic cases share templates. Extra budget increased output tokens without adding a required span. A larger, independently labeled sample with long evidence and harder distractors is needed before generalizing the recall or efficiency results.

[Raw agent runs](../wave2b/ai-eval.json) · [group metrics](ai.csv) · [gates](ai-gates.csv) · [paired intervals](paired.csv) · [strict misses](misses.csv)

## Reproduce

Use the [clean worktree instructions](../../wave2/README.md) for dependencies and input verification. The full run requires the pinned sources, CPU 2 and sufficient local scratch space. The offline check uses the five committed JSON files.

```bash
taskset -c 2 bash wave2/run.sh
python -m wave2.report --check
python -m unittest -v test_wave2
```

For the extended test run after building the fixtures, also compile the optional mapped control. The remaining PISA/IResearch bridge test requires separate native libraries. The repository provides build recipes for Linux AArch64 and macOS ARM64.

```bash
g++ -std=c++17 -O3 -ffp-contract=off -shared -fPIC \
  -I"$(python -c 'import sysconfig;print(sysconfig.get_path("include"))')" \
  native_rivals/mapped.cpp -o "native_rivals/_mapped$(python -c 'import sysconfig;print(sysconfig.get_config_var("EXT_SUFFIX"))')"
PYTHONPATH="$PWD/local-results/c77f55e/src" taskset -c 2 python -m unittest -v
```
