"""Build the search index from the enriched profiles (topics + paper titles).

Run from the project folder (after build_enriched_profiles.py):
    .venv/bin/python -m backend.scripts.build_enriched_index
Then test it:
    .venv/bin/python -m backend.scripts.evaluate_search --data-dir backend/data_enriched

How one person's numbers are made:
  1. topics -> 384 numbers (same as the current index in backend/data_semantic)
  2. each paper title -> 384 numbers on its own, then the average of those.
     (One title at a time because the model reads only about 256 word-pieces;
     30 titles glued together would be cut off.)
  3. mix: TOPIC_WEIGHT of the topics + the rest from the papers.
People with no papers get the topics only.

Why 0.85: tested on all 30 search tests with every profile enriched. One long
text, and "best of topics or papers", scored lower or wrongly matched the "nobody"
questions. Blends from 0.6 to 0.9 topics all scored within one test of each other;
0.85 topics / 0.15 papers was best (21/24 first) and still answered "no match" for
all six "nobody" questions. The gain over topics alone is small, so treat it as
"papers help a little", not as a proven big improvement.

Each person is still one row in the index, so the app's search code does not change.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from backend.services.embed import SemanticEmbedder
from backend.services.vector_store import FaissStore

TOPIC_WEIGHT = 0.85


def unit(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-12)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", default="backend/data/employees.enriched.json")
    ap.add_argument("--out", default="backend/data_enriched")
    ap.add_argument("--topic-weight", type=float, default=TOPIC_WEIGHT)
    args = ap.parse_args()

    emps = json.load(open(args.src, encoding="utf-8"))
    embedder = SemanticEmbedder()
    topics = unit(embedder.encode([e.get("skills_text") or "" for e in emps]))

    rows = []
    for e, t in zip(emps, topics):
        titles = e.get("paper_titles") or []
        if titles:
            papers = unit(unit(embedder.encode(titles)).mean(axis=0))
            rows.append(unit(args.topic_weight * t + (1 - args.topic_weight) * papers))
        else:
            rows.append(t)

    store = FaissStore()
    store.add(np.stack(rows).astype(np.float32), emps)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    store.persist(str(out))
    label = {"type": "semantic", "model": embedder.model_name,
             "profile": "topics + paper titles", "topic_weight": args.topic_weight}
    (out / "embedder.json").write_text(json.dumps(label, indent=2), encoding="utf-8")
    print("Indexed %d people (%d with papers) into %s" % (
        len(emps), sum(1 for e in emps if e.get("paper_titles")), out))


if __name__ == "__main__":
    main()
