"""Score the search using questions whose right answers are known.

Run from the project folder:
    .venv/bin/python -m backend.scripts.evaluate_search
    .venv/bin/python -m backend.scripts.evaluate_search --data-dir backend/data_clean_tfidf
    .venv/bin/python -m backend.scripts.evaluate_search --data-dir backend/data_semantic

Every test in backend/data/search_tests.json has a search text, the people who
would be a correct answer, and a kind:
    "same words"       the search reuses words from the skill lists
    "different words"  the search means the same thing in other words
    "nobody"           nobody should match, so the search must say "no match"
"""
import argparse
import json

from backend.models.schemas import RecommendRequest
from backend.services.embed import load_embedder
from backend.services.match import recommend_team
from backend.services.vector_store import FaissStore


def load_engine(data_dir):
    """Load the saved index and the tool that turns text into numbers."""
    store = FaissStore()
    store.load(str(data_dir))
    embedder = load_embedder(data_dir)  # reads embedder.json: word counter or meaning model
    return store, embedder


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tests", default="backend/data/search_tests.json")
    parser.add_argument("--data-dir", default="backend/data")
    parser.add_argument("--cutoff", type=float, default=0.25,
                        help="a best score below this counts as 'no match'")
    args = parser.parse_args()

    tests = json.load(open(args.tests, encoding="utf-8"))["tests"]
    store, embedder = load_engine(args.data_dir)

    tally = {}  # kind -> {"total": n, "first": n, "top3": n}
    for t in tests:
        # -1.0 = keep everyone the search found, so we can score the ranking itself.
        # The cutoff is applied below.
        request = RecommendRequest(text=t["query"], top_k=3, min_similarity=-1.0)
        candidates = recommend_team(request, store, embedder).assignments[0].candidates
        names = [c.name for c in candidates]
        row = tally.setdefault(t["kind"], {"total": 0, "first": 0, "top3": 0})
        row["total"] += 1

        if t["kind"] == "nobody":
            ok = not candidates or candidates[0].similarity < args.cutoff
            row["first"] += ok
            row["top3"] += ok
            mark = "OK   " if ok else "WRONG"
        else:
            first = bool(names) and names[0] in t["expected"]
            top3 = any(n in t["expected"] for n in names)
            row["first"] += first
            row["top3"] += top3
            mark = "FIRST" if first else ("top 3" if top3 else "MISS ")

        shown = ", ".join("%s %.2f" % (c.name, c.similarity) for c in candidates)
        print("[%s] #%-2d %s\n        got: %s\n   expected: %s" % (
            mark, t["id"], t["query"], shown, t["expected"] or "nobody"))

    print("\nSUMMARY  (data: %s, cutoff %.2f)" % (args.data_dir, args.cutoff))
    for kind in ("same words", "different words", "nobody"):
        if kind in tally:
            r = tally[kind]
            if kind == "nobody":
                print("  %-16s correctly said 'no match': %d/%d" % (kind, r["first"], r["total"]))
            else:
                print("  %-16s right person first: %d/%d   in top 3: %d/%d" % (
                    kind, r["first"], r["total"], r["top3"], r["total"]))
    people = [r for k, r in tally.items() if k != "nobody"]
    first = sum(r["first"] for r in people)
    top3 = sum(r["top3"] for r in people)
    total = sum(r["total"] for r in people)
    print("  %-16s right person first: %d/%d   in top 3: %d/%d" % ("ALL", first, total, top3, total))


if __name__ == "__main__":
    main()
