"""Show the old word search and the new meaning search side by side, for a demo.

Run from the project folder:
    .venv/bin/python -m backend.scripts.demo_compare 2>/dev/null
    .venv/bin/python -m backend.scripts.demo_compare --query "your own search text" 2>/dev/null

The cutoff is applied exactly like in the app: a person scoring below it is not listed,
and if nobody is left the answer is "no strong match".
"""
import argparse

from backend.models.schemas import RecommendRequest
from backend.scripts.evaluate_search import load_engine
from backend.services.match import recommend_team

DEMO_QUERIES = [
    "efficient methods for network problems that keep changing over time",
    "trojan-resilient and tamper-proof silicon",
    "provably correct controllers for autonomous vehicles",
    "joint analysis of confidential records without disclosure",
    "medieval poetry analysis",
]


def answer(engine, text, cutoff):
    store, embedder = engine
    request = RecommendRequest(text=text, top_k=3, min_similarity=cutoff)
    candidates = recommend_team(request, store, embedder).assignments[0].candidates
    if not candidates:
        return ["no strong match"]
    return ["%s (%.2f)" % (c.name, c.similarity) for c in candidates]


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--query", action="append", help="a search text; repeat for several")
    parser.add_argument("--old-dir", default="backend/data_clean_tfidf")
    parser.add_argument("--new-dir", default="backend/data_semantic")
    parser.add_argument("--cutoff", type=float, default=0.25)
    args = parser.parse_args()

    old = load_engine(args.old_dir)
    new = load_engine(args.new_dir)
    for text in (args.query or DEMO_QUERIES):
        print('\nSEARCH: "%s"' % text)
        print("  old (word search):    " + ", ".join(answer(old, text, args.cutoff)))
        print("  new (meaning search): " + ", ".join(answer(new, text, args.cutoff)))


if __name__ == "__main__":
    main()
