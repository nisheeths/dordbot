"""Save (or compare) the full output of all 30 search test questions on both indexes.

Reads only; changes nothing in the app.

    .venv/bin/python -m backend.scripts.search_snapshot --save splitter_v2/search_baseline.json 2>/dev/null
    .venv/bin/python -m backend.scripts.search_snapshot --compare splitter_v2/search_baseline.json 2>/dev/null

For every question it records exactly what the app returns: the work elements the
splitter made (text) and the top 3 people with their scores (no cutoff, and with 0.25).
"--compare" says SAME or lists every difference.
"""
import argparse
import json
from pathlib import Path

from backend.models.schemas import RecommendRequest
from backend.services.decompose import decompose_cfp
from backend.services.embed import load_embedder
from backend.services.match import recommend_team
from backend.services.vector_store import FaissStore

ROOT = Path(__file__).resolve().parents[2]
TEST_FILES = ["backend/data/search_tests.json", "backend/data/search_holdout.json"]
INDEXES = ["backend/data_semantic", "backend/data_enriched"]


INDEX_FILES = ["index.faiss", "metadata.json", "embedder.json"]


def snapshot():
    """Returns (results, skipped index folders). An index folder that is missing, or lacks
    one of its index files, is skipped: e.g. backend/data_enriched, which is not on the
    semantic-search branch."""
    out, skipped = {}, []
    for index in INDEXES:
        if not all((ROOT / index / f).is_file() for f in INDEX_FILES):
            print(f"skipped {index} (not present on this branch)")
            skipped.append(index)
            continue
        store = FaissStore()
        store.load(str(ROOT / index))
        embedder = load_embedder(ROOT / index)
        for tf in TEST_FILES:
            for t in json.loads((ROOT / tf).read_text(encoding="utf-8"))["tests"]:
                row = {"elements": [[e.text, e.keyphrases] for e in decompose_cfp(t["query"])]}
                for cutoff in (-1.0, 0.25):
                    res = recommend_team(RecommendRequest(text=t["query"], top_k=3, min_similarity=cutoff),
                                         store, embedder)
                    row[str(cutoff)] = [[[c.name, repr(c.similarity), c.rationale] for c in a.candidates]
                                        for a in res.assignments]
                    row["coverage_" + str(cutoff)] = repr(res.coverage_score)
                out[f"{index} | {tf} | {t['id']}"] = row
    return out, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save")
    ap.add_argument("--compare")
    args = ap.parse_args()
    now, skipped = snapshot()
    used = len(INDEXES) - len(skipped)
    if args.save:
        Path(args.save).parent.mkdir(parents=True, exist_ok=True)
        Path(args.save).write_text(json.dumps(now, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"saved {len(now)} results ({len(now) // max(used, 1)} questions x {used} indexes)")
    if args.compare:
        old = json.loads(Path(args.compare).read_text(encoding="utf-8"))
        # saved results for a skipped index cannot be checked here: leave them out and say how many
        ignored = [k for k in old if k.split(" | ")[0] in skipped]
        for k in ignored:
            del old[k]
        if ignored:
            print(f"ignored {len(ignored)} saved results for the skipped index")
        if not now:
            print("compared 0 results: nothing to compare (no index folder found)")
            raise SystemExit(1)
        diffs = [k for k in sorted(set(old) | set(now)) if old.get(k) != now.get(k)]
        where = "" if not skipped else f" on {used} index" + ("" if used == 1 else "es")
        print(f"compared {len(now)} results{where}: " + ("SAME" if not diffs else f"{len(diffs)} DIFFER"))
        for k in diffs:
            print("  differs:", k)


if __name__ == "__main__":
    main()
