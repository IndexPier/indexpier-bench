**IndexPier Bench · Text analysis in four languages**

19 December 2026 · <a href="../README.md">English overview</a> · <a href="../README.ko.md">한국어 안내</a>

The same ranker can search English, Korean, Chinese and Japanese passages. The choice of search terms affects what it finds. Each test uses questions and passages in the same language. There is no translation step.

**한국어 요약**

질문 34,272개를 사용해 검색어를 나누는 규칙과 문단을 추리는 기준의 영향을 따로 측정했습니다. 한국어와 영어는 정답 문단을 더 자주 찾았지만 검색 시간은 늘었습니다. 기존 방식으로 중국어 1,027건, 일본어 3,049건에서 문단을 하나도 찾지 못했습니다. 새 방식에서는 네 데이터셋 모두 빈 결과가 0건이었습니다. 검색 결과가 있어도 정답 문단이 빠질 수 있습니다.

영어의 단어 형태를 처리하는 기능은 선택 사항입니다. 이 기능을 꺼도 중국어와 일본어의 정답 포함 여부는 같았습니다. 한국어로 질문해 영어 근거를 찾는 기능은 제공하지 않습니다. 비용은 입력 토큰 수로 추정했습니다. 모델을 호출하거나 답변 품질을 채점하지 않았습니다.

**What changed**

The <a href="../text_analysis.py">analyzer</a> converts text into search terms. Both the SQLite ranker and the stored BM25 scores use these terms. The sentence selector can use the same analyzer. The source text stays intact, so offsets still refer to the original passages.

- `pairs` reproduces the earlier benchmark. It takes adjacent pairs of Hangul syllables when available. Otherwise, it uses the whole word.
- `cjk` indexes individual characters and adjacent pairs in runs of Hangul, Han, hiragana and katakana. For example, `東京駅` gives `東`, `京`, `駅`, `東京` and `京駅`. The query `東京` uses only the pair. The query `駅` uses one character. Punctuation stops a pair. Other letters and digits use word terms.
- `multilingual` adds English Snowball stemming to `cjk`. For example, `index` and `indexes` share a term. Only words made of ASCII letters enter this step. It has no language detector. It can also change names and words from other languages.

All three methods use Unicode case folding and NFC normalization. The character rules cover common script ranges. They do not implement a dictionary or a full morphological analysis. The separate file benchmark still checks literal IDs.

**How often did the search find the source?**

Each question has a known source passage. The search uses only the question and the passage collection. A top-five hit means the source is among the first five results. A gain is a hit only with the new method. A loss is a hit only with the old method.

Each line compares `pairs` → `multilingual` on the same questions. The counts in parentheses show gains and losses.

- <a href="../results/2026-12-19/language-en.json">English · SQuAD 1.1 dev</a> · 10,570 questions, 2,067 passages. Hits 9,657 → 9,821 (317 gains, 153 losses).
- <a href="../results/2026-12-19/language-ko.json">Korean · KorQuAD 1.0 reserved</a> · 18,573 questions, 10,645 passages. Hits 17,714 → 17,781 (113 gains, 46 losses).
- <a href="../results/2026-12-19/language-zh.json">Chinese · XQuAD</a> · 1,190 questions, 240 passages. Hits 144 → 1,179 (1,035 gains, 0 losses).
- <a href="../results/2026-12-19/language-ja.json">Japanese · JaQuAD dev</a> · 3,939 questions, 1,431 passages. Hits 745 → 3,776 (3,035 gains, 4 losses).

The Chinese test uses a translated subset of SQuAD. Collections differ in size and difficulty. The 34,272 questions are a count of test cases. We do not pool them into one quality score. These measurements apply to passage retrieval within each collection. They do not give official reading comprehension scores.

**How much did English stemming help?**

We repeated the comparison with `cjk` as the baseline. Both methods now use the same rules for East Asian characters. Only English stemming changes.

- <a href="../results/2026-12-19/stem-en.json">English</a> gained 317 top-five hits and lost 154. That gave 163 extra hits overall.
- <a href="../results/2026-12-19/stem-ko.json">Korean</a> gained none and lost one. The source for question 10,955 (zero-based) moved from rank 5 to rank 6. Its query terms stayed the same. One term occurred in four passages after stemming and three before it. This reduced its BM25 weight.
- <a href="../results/2026-12-19/stem-zh.json">Chinese</a> and <a href="../results/2026-12-19/stem-ja.json">Japanese</a> had no gains or losses. This held before and after the score filter.

Try `cjk` first for these East Asian collections. Test `multilingual` if the search must match English word forms. Rebuild the index when you change the analyzer.

**What does a useful prompt cost?**

`full5` includes up to five passages. `gate60` keeps only passages with at least 60% of the best score. Each prompt includes an instruction, the question and source references for the included passages.

A prompt retains evidence if it includes a complete annotated answer at its original location. We count every prompt, including failures. An empty result has no passages. It still costs tokens for the instruction and question.

**Effect of the analyzer with the filter fixed**

The numbers below compare `pairs` → `multilingual` with `gate60`. Estimated cost uses USD 0.15 per million input tokens. This is an example rate. It excludes cache discounts, output tokens, generation and infrastructure.

- **English** · Empty results 0 → 0. Answer coverage 91.07% → 92.66%. Mean input 537.64 → 562.31 tokens. Tokens per retained answer 590.36 → 606.87. Cost per 10,000 questions USD 0.8065 → 0.8435.
- **Korean** · Empty results 0 → 0. Answer coverage 95.05% → 95.46%. Mean input 847.16 → 845.61 tokens. Tokens per retained answer 891.26 → 885.81. Cost per 10,000 questions USD 1.2707 → 1.2684.
- **Chinese** · Empty results 1,027 → 0. Answer coverage 12.02% → 98.49%. Mean input 76.94 → 353.13 tokens. Tokens per retained answer 640.28 → 358.55. Cost per 10,000 questions USD 0.1154 → 0.5297.
- **Japanese** · Empty results 3,049 → 0. Answer coverage 18.66% → 95.30%. Mean input 195.13 → 835.38 tokens. Tokens per retained answer 1,045.72 → 876.55. Cost per 10,000 questions USD 0.2927 → 1.2531.

`empty_results` counts queries that returned zero passages. `tokens_per_retained` divides all input tokens by the number of questions that retained evidence. It includes tokens spent on misses. If no prompt retains evidence, the value is `null`.

The original method often used an entire Chinese or Japanese sequence as a word. It found no passage for many questions. For these cases a short prompt gave a low estimated cost but no evidence.

**Effect of the filter with the analyzer fixed**

These results use `multilingual` throughout. Each line compares `full5` → `gate60`. The percentage is the decrease in total input tokens. The last number counts questions that lost the annotated answer.

- English · 889.61 → 562.31 tokens per question · 36.79% less · 27 losses.
- Korean · 1,725.39 → 845.61 tokens per question · 50.99% less · 51 losses.
- Chinese · 1,053.65 → 353.13 tokens per question · 66.49% less · 7 losses.
- Japanese · 1,673.07 → 835.38 tokens per question · 50.07% less · 22 losses.

For English, the filter saved 36.79% with the new analyzer. Changing the analyzer with the filter on increased input by 4.59%. These comparisons answer different questions.

**Time and storage**

Each line compares `pairs` → `multilingual` with the FP64 index. P95 is the 95th percentile of time per question. The timer includes search and prompt assembly with `gate60`. It excludes token counting, index setup and model calls.

- English · P95 0.0807 → 0.0962 ms · Setup 147.5 → 430.3 ms · Index 2.006 → 1.835 MB.
- Korean · P95 0.2119 → 0.2375 ms · Setup 1,159.9 → 2,384.9 ms · Index 21.255 → 35.438 MB.
- Chinese · P95 0.0119 → 0.0477 ms · Setup 14.0 → 53.2 ms · Index 0.251 → 0.910 MB.
- Japanese · P95 0.0164 → 0.1288 ms · Setup 57.7 → 277.0 ms · Index 1.917 → 6.006 MB.

The index size uses decimal MB. Setup includes construction of the stored scores and opening the index. The program keeps passages in memory. It reads them before the timer starts. Each method builds a new index for each trial.

On an Apple M4, we ran three trials per comparison. The order was baseline first, candidate first, then baseline first. Each line shows the median setup time and the median of three P95 values. The JSON files include the individual times and the P95 values with token counting.

Each trial used seed `20261219` and the same question order. We checked the source ranks, empty counts, evidence flags and token counts across trials. We also ran a separate comparison of SQLite FTS5, FP64 and FP32 with `multilingual`. The order of the first five results and the selected source ranges agreed on all 34,272 questions. This check does not imply equal scores for every future query.

The Apple M4 runs used Python 3.14.4, SQLite 3.53.0, NumPy 2.5.5, tiktoken 0.14.0 and snowballstemmer 3.2.1. System load affects timing. Compare methods from the same run. The older KorQuAD report used a different timing procedure.

**Run the comparison**

Run these commands from the repository root. You need Python 3.14 with SQLite FTS5. The first token count downloads the `o200k_base` dictionary. The program never sends the prompts to a model.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements-research.txt
mkdir -p local-results
export TIKTOKEN_CACHE_DIR="$PWD/local-results/tiktoken"
.venv/bin/python -m unittest -q test_language
.venv/bin/python -m language_bench json examples/multilingual.json --prompt-language en --price 0.15
```

The eight examples test specific failures. They are separate from the four datasets. For the larger experiment, download the source files below. Review each dataset's terms before use. The repository contains only aggregate results for this comparison.

```sh
set -e
curl -fsSL --retry 2 https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v1.1.json -o local-results/dev-v1.1.json
for file in KorQuAD_v1.0_train.json KorQuAD_v1.0_dev.json
do
  curl -fsSL --retry 2 "https://korquad.github.io/dataset/$file" -o "local-results/$file"
done
zh_url=https://raw.githubusercontent.com/google-deepmind/xquad/7d30520c717524000f0d9d2f9c10a069acd9d285
curl -fsSL --retry 2 "$zh_url/xquad.zh.json" -o local-results/xquad.zh.json
ja_url=https://huggingface.co/datasets/SkelterLabsInc/JaQuAD/resolve/05600ff310a0970823e70f82f428893b85c71ffe/data/dev
for id in 0000 0001 0002 0003
do
  file="jaquad_dev_$id.json"
  curl -fsSL --retry 2 "$ja_url/$file" -o "local-results/$file"
done
.venv/bin/python - <<'PY'
from pathlib import Path
import json

folder = Path("local-results")
articles = []
for i in range(4):
    source = folder / f"jaquad_dev_{i:04d}.json"
    articles.extend(json.loads(source.read_bytes())["data"])
text = json.dumps({"data": articles}, ensure_ascii=False, separators=(",", ":"))
(folder / "jaquad.json").write_bytes((text + "\n").encode("utf-8"))
PY
```

The loader verifies both KorQuAD files and the SQuAD file against known digests. For a `json` input, compare `input_sha256` with the recorded value. Preserve article and passage order. The KorQuAD run searches both train and dev passages. It uses the same reserved questions as the earlier <a href="../results/2026-12-19/split-audit.json">split audit</a>.

Run the two comparisons and the separate check of the three rankers.

```sh
run_language_checks() {
  lang="$1"
  split="$2"
  source_file="$3"
  .venv/bin/python -m language_bench "$split" "$source_file" --baseline pairs --analyzer multilingual --prompt-language "$lang" --trials 3 > "local-results/language-$lang.json"
  .venv/bin/python -m language_bench "$split" "$source_file" --baseline cjk --analyzer multilingual --prompt-language "$lang" --trials 3 > "local-results/stem-$lang.json"
  .venv/bin/python -m impact_bench "$split" "$source_file" --analyzer multilingual --prompt-language "$lang" --policy gate60 > "local-results/impact-$lang.json"
}
run_language_checks en squad-dev local-results
run_language_checks ko reserved local-results
run_language_checks zh json local-results/xquad.zh.json
run_language_checks ja json local-results/jaquad.json
```

Compare the measurements that must repeat. The check excludes timing. Run it with the versions above and the default price.

```sh
.venv/bin/python - <<'PY'
from pathlib import Path
import json

def read(folder, name):
    return json.loads((Path(folder) / name).read_bytes())

for lang in ("en", "ko", "zh", "ja"):
    for prefix in ("language", "stem"):
        name = f"{prefix}-{lang}.json"
        actual = read("local-results", name)
        saved = read("results/2026-12-19", name)
        for data in (saved, actual):
            data.pop("environment")
            for side in ("baseline", "candidate"):
                del data[side]["trials"], data[side]["medians"]
        assert actual == saved, name
    check = read("local-results", f"impact-{lang}.json")
    assert check["input_sha256"] == saved["input_sha256"]
    rows = {r["config"]: r for r in check["runs"]}
    for key in ("fp32", "fp64"):
        row = rows[key]
        assert row["order_differences"] == row["packet_differences"] == 0
        for field in ("rank", "retained", "input_tokens"):
            assert row[field] == rows["fts5"][field]
    print(lang, check["questions"], "questions checked")
PY
```

**Use another collection or analyzer**

- Put the passages and answer locations in a SQuAD-style JSON file. See <a href="../examples/multilingual.json">the small example</a>. Give distractor passages an empty `qas` list. Use character offsets into the unmodified text. Each scored question needs at least one valid answer span.
- Pass `json path/to/file.json` to `passage_rank`, `context_bench`, `impact_bench` or `language_bench`. Set `--prompt-language` where a command builds prompts. This selects the instruction language only. The program does not translate or detect languages.
- For custom analysis, pass an `Analyzer` object to `Ranker(root, analyzer)` or `ImpactIndex(root, method=analyzer)`. Use the same object for `packet(..., analyzer=analyzer)`. Make each function return a list of lowercase alphanumeric terms. Use a unique name with a version. The stored index checks this name when it opens. Change the name and rebuild the index when you change the rules.

This short example uses a word analyzer and a temporary SQLite index. It needs no extra package.

```sh
python3 - <<'PY'
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from passage_rank import Ranker
from text_analysis import Analyzer, words

analyzer = Analyzer("example-words-v1", words)
with TemporaryDirectory() as directory, closing(Ranker(Path(directory), analyzer)) as engine:
    engine.build(["Version 2", "Version 3"])
    assert [doc for doc, _ in engine.rank("3")] == [1]
PY
```

**Data and methods**

- SQuAD 1.1 · https://rajpurkar.github.io/SQuAD-explorer/ · https://aclanthology.org/D16-1264/
- KorQuAD 1.0 · https://korquad.github.io/category/1.0_KOR.html · https://arxiv.org/abs/1909.07005
- XQuAD · https://github.com/google-deepmind/xquad · https://aclanthology.org/2020.acl-main.421/
- JaQuAD · https://huggingface.co/datasets/SkelterLabsInc/JaQuAD · https://arxiv.org/abs/2202.01764
- Snowball English · https://snowballstem.org/algorithms/english/stemmer.html · https://pypi.org/project/snowballstemmer/3.2.1/
