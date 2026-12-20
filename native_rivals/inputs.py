"""Download public fixtures into a new folder and check the archived input digests."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from live_bench import BEIR
from .controls import JAR_SHA256
from .run import checked_inputs, NAMES


def fetch(url, dest):
    subprocess.run(["curl", "-fsSL", "--retry", "2", "--max-time", "300", url,
                    "-o", dest], check=True)


def prepare(folder):
    folder.mkdir(parents=True)
    fetch("https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v1.1.json",
          folder / "dev-v1.1.json")
    for split in ("train", "dev"):
        name = f"KorQuAD_v1.0_{split}.json"
        fetch(f"https://korquad.github.io/dataset/{name}", folder / name)
    fetch("https://raw.githubusercontent.com/google-deepmind/xquad/"
          "7d30520c717524000f0d9d2f9c10a069acd9d285/xquad.zh.json", folder / "xquad.zh.json")
    fetch("https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC/resolve/"
          "f9928e8819596a601b8887cc5f8598b15d589a82/test.json", folder / "sqac-test.json")
    articles = []
    for i in range(4):
        part = f"jaquad_dev_{i:04d}.json"
        fetch("https://huggingface.co/datasets/SkelterLabsInc/JaQuAD/resolve/"
              "05600ff310a0970823e70f82f428893b85c71ffe/data/dev/" + part, folder / part)
        articles.extend(json.loads((folder / part).read_bytes())["data"])
    text = json.dumps({"data": articles}, ensure_ascii=False, separators=(",", ":"))
    (folder / "jaquad.json").write_text(text + "\n")
    for name in BEIR:
        fetch(f"https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/{name}.zip",
              folder / (name + ".zip"))
    for name in NAMES:
        checked_inputs(name, folder)
    jar = folder / "lucene-core-10.6.1.jar"
    fetch("https://repo.maven.apache.org/maven2/org/apache/lucene/lucene-core/10.6.1/" + jar.name,
          jar)
    if sha256(jar.read_bytes()).hexdigest() != JAR_SHA256:
        raise ValueError("unexpected Lucene archive")
    print("Verified eight public collections and Lucene 10.6.1.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("python -m native_rivals.inputs NEW_FOLDER")
    prepare(Path(sys.argv[1]))
