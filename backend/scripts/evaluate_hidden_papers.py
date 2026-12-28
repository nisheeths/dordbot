"""A fairer test of paper titles: hide each person's newest papers and search for them.

Run from the project folder:
    .venv/bin/python -m backend.scripts.evaluate_hidden_papers
    .venv/bin/python -m backend.scripts.evaluate_hidden_papers --details   (every question)

Why: the 0.85/0.15 blend was chosen on the same 30 search tests that scored it.
Here the questions are new and were never used to choose anything.

How it works:
  1. Each person's full paper list, cleaned the same way as build_enriched_profiles
     (no data sets/reviews, duplicate titles removed).
  2. People with at least MIN_PAPERS papers are "test people": their HIDE newest
     papers are hidden.
  3. Hidden titles are removed from EVERY person's list (a co-author's profile
     must not contain the question either). An assertion proves none is left.
  4. Profiles are rebuilt from what is left, with the same rule as before
     (newest, at most 30). All 37 people stay in the index.
  5. Each hidden title is one question. Correct = any of our people whose paper
     list has that paper (so co-authors count).
  6. Indexes are built in memory only. Nothing is written; the app is not changed.

The blend weight 0.85 was fixed BEFORE this test. The other weights are shown
only to see whether the result is stable, not to pick a new winner.
"""
import argparse
import json
from math import comb
from pathlib import Path

import numpy as np

from backend.scripts.build_enriched_index import TOPIC_WEIGHT, unit
from backend.scripts.build_enriched_profiles import NOT_PAPERS, papers_from_override, pick_titles
from backend.services.embed import SemanticEmbedder
from backend.services.vector_store import FaissStore

MIN_PAPERS = 8
HIDE = 3
CUTOFF = 0.25
OTHER_WEIGHTS = [0.6, 0.7, 0.8, 0.9]

# Titles from fields nobody in a CS department works on. Written by hand for this test.
NOBODY_TITLES = [
    "Courtly love and allegory in fourteenth-century French lyric poetry",
    "The use of concrete in Roman aqueducts and the Pantheon dome",
    "Slow fermentation of sourdough bread and its effect on flavour",
    "Marriage alliances among Rajput clans in early modern Rajasthan",
    "Iconography of saints in Byzantine church mosaics",
    "Traditional techniques for dyeing silk with natural indigo",
    "Metre and rhyme in Old English heroic verse",
    "Grazing practices of nomadic herders in the Mongolian steppe",
    "Ornamentation in Baroque harpsichord performance",
    "Ritual pottery from Bronze Age burial sites in Crete",
    "Regional spice blends in South Indian vegetarian cooking",
    "Gothic cathedral facades and the symbolism of rose windows",
    "Pruning and grafting of apple orchards in cold climates",
    "Kinship terms in the folk songs of Bengali boatmen",
    "Embroidery patterns on Victorian christening gowns",
]


def key(title):
    """A title with only letters and digits, lower case: used to spot the same paper."""
    return "".join(ch for ch in title.lower() if ch.isalnum())


def clean_papers(papers):
    """Same cleaning as pick_titles: real papers with a year, newest first, no duplicates."""
    papers = [p for p in papers if p.get("kind") not in NOT_PAPERS and p.get("year")]
    papers = sorted(papers, key=lambda p: -p["year"])   # stable: ties keep the source order
    seen, out = set(), []
    for p in papers:
        k = key(p["title"])
        if k and k not in seen:
            seen.add(k)
            out.append(p)
    return out


def load_people(args):
    emps = json.load(open(args.employees, encoding="utf-8"))
    pubs = {r["id"]: r for r in json.load(open(args.publications, encoding="utf-8"))}
    overrides = {}
    if Path(args.overrides).exists():
        overrides = json.load(open(args.overrides, encoding="utf-8"))
    people = []
    for e in emps:
        r = pubs.get(e["id"], {})
        papers, match = r.get("papers", []), r.get("match", "none")
        if e["id"] in overrides:
            papers, match = papers_from_override(overrides[e["id"]])   # read from cache only
        papers = clean_papers(papers) if match != "none" else []
        people.append({"id": e["id"], "name": e["name"], "topics": e.get("skills_text") or "",
                       "papers": papers})
    return people


def near_copy(k, hidden_keys):
    """True if this title is a hidden title, or one contains the other (e.g. a longer journal title)."""
    if k in hidden_keys:
        return True
    return any(len(min(k, h, key=len)) >= 15 and (k in h or h in k) for h in hidden_keys)


def ranks_for(store, qvecs, correct_rows):
    """For each question: position (1 = first) of the best-placed correct person, and who was first."""
    sims, idxs = store.search(qvecs, store.index.ntotal)
    out = []
    for i, ok in enumerate(correct_rows):
        order = list(idxs[i])
        pos = min(order.index(j) for j in ok) + 1
        out.append({"pos": pos, "top": int(order[0]), "top_sim": float(sims[i, 0])})
    return out


def sign_test(b, c):
    """Two-sided chance of a split at least this uneven if both indexes were equally good."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(comb(n, i) for i in range(0, k + 1)) / 2.0 ** n
    return min(1.0, 2 * p)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--employees", default="backend/data/employees.clean.json")
    ap.add_argument("--publications", default="backend/data/publications.json")
    ap.add_argument("--overrides", default="backend/data/publications_overrides.json")
    ap.add_argument("--details", action="store_true", help="print every question")
    args = ap.parse_args()

    people = load_people(args)

    # ---- 1. choose the hidden papers
    test_people = [p for p in people if len(p["papers"]) >= MIN_PAPERS]
    hidden = {}            # title key -> {"title", "owners": [person index]}
    for p in test_people:
        for paper in p["papers"][:HIDE]:
            h = hidden.setdefault(key(paper["title"]), {"title": paper["title"], "owners": []})
            h["owners"].append(people.index(p))
    hidden_keys = set(hidden)

    # ---- 2. who wrote each hidden paper (any of our people with it on their FULL list)
    for k, h in hidden.items():
        h["authors"] = [i for i, p in enumerate(people) if any(near_copy(key(x["title"]), {k}) for x in p["papers"])]

    # ---- 3. reduced profiles: hidden papers (and near-copies) removed from everyone
    removed_elsewhere = 0
    for i, p in enumerate(people):
        left = [x for x in p["papers"] if not near_copy(key(x["title"]), hidden_keys)]
        mine = sum(1 for h in hidden.values() if i in h["owners"])
        removed_elsewhere += len(p["papers"]) - len(left) - mine
        p["titles"] = pick_titles(left) if left else []

    # PROOF: no hidden title appears anywhere in any profile text.
    for p in people:
        profile = key(p["topics"] + " " + " ".join(p["titles"]))
        for k in hidden_keys:
            assert k not in profile, "LEAK: hidden title %r is in %s's profile" % (hidden[k]["title"], p["name"])
        for t in p["titles"]:
            assert not near_copy(key(t), hidden_keys), "LEAK: near-copy %r in %s" % (t, p["name"])

    questions = list(hidden.values())
    shared = [q for q in questions if len(q["authors"]) > 1]
    asked_twice = [q for q in questions if len(q["owners"]) > 1]

    counts = sorted(len(p["papers"]) for p in test_people)
    median = counts[len(counts) // 2]
    for q in questions:
        q["group"] = "few" if len(people[q["owners"][0]]["papers"]) < median else "many"

    # ---- 4. build the indexes (in memory)
    embedder = SemanticEmbedder()
    topic_vecs = unit(embedder.encode([p["topics"] for p in people]))
    paper_vecs = [unit(unit(embedder.encode(p["titles"])).mean(axis=0)) if p["titles"] else None
                  for p in people]

    def make_store(weight):
        rows = []
        for t, pv in zip(topic_vecs, paper_vecs):
            rows.append(t if (weight is None or pv is None) else unit(weight * t + (1 - weight) * pv))
        s = FaissStore()
        s.add(np.stack(rows).astype(np.float32), [{"id": p["id"], "name": p["name"]} for p in people])
        return s

    settings = [("topics only", None), ("blend %.2f (fixed)" % TOPIC_WEIGHT, TOPIC_WEIGHT)]
    settings += [("blend %.2f (check)" % w, w) for w in OTHER_WEIGHTS]

    qvecs = embedder.encode([q["title"] for q in questions])
    nvecs = embedder.encode(NOBODY_TITLES)
    results, nobody = {}, {}
    for name, w in settings:
        store = make_store(w)
        results[name] = ranks_for(store, qvecs, [q["authors"] for q in questions])
        sims, _ = store.search(nvecs, 1)
        nobody[name] = int((sims[:, 0] < CUTOFF).sum())

    # ---- 5. report
    print("\nHIDDEN-PAPERS TEST")
    print("  test people (>= %d papers): %d of %d" % (MIN_PAPERS, len(test_people), len(people)))
    print("  questions: %d  (%d hidden titles were shared by two test people, asked once)" % (
        len(questions), len(asked_twice)))
    print("  questions with more than one of our people as author: %d" % len(shared))
    print("  extra copies removed from other profiles (co-authors / near-copies): %d" % removed_elsewhere)
    print("  leak check: passed (no hidden title in any profile)")
    print("  few/many split: fewer than %d papers = 'few' (median of test people)" % median)
    groups = {g: [i for i, q in enumerate(questions) if q["group"] == g] for g in ("few", "many")}

    def line(rs, idx):
        n = len(idx)
        first = sum(rs[i]["pos"] == 1 for i in idx)
        top3 = sum(rs[i]["pos"] <= 3 for i in idx)
        avg = sum(rs[i]["pos"] for i in idx) / max(1, n)
        return "first %3d/%-3d top3 %3d/%-3d avg pos %4.1f" % (first, n, top3, n, avg)

    for label, idx in [("ALL", list(range(len(questions)))),
                       ("few papers (%d people)" % sum(1 for p in test_people if len(p["papers"]) < median), groups["few"]),
                       ("many papers (%d people)" % sum(1 for p in test_people if len(p["papers"]) >= median), groups["many"])]:
        print("\n  %s" % label)
        for name, _ in settings:
            print("    %-20s %s" % (name, line(results[name], idx)))

    print("\n  'nobody' titles (%d): correctly below the %.2f cutoff" % (len(NOBODY_TITLES), CUTOFF))
    for name, _ in settings:
        print("    %-20s %d/%d" % (name, nobody[name], len(NOBODY_TITLES)))

    # Is the difference real? Count questions where only one index is right.
    base, main_ = results["topics only"], results[settings[1][0]]
    only_papers = [i for i in range(len(questions)) if main_[i]["pos"] == 1 and base[i]["pos"] != 1]
    only_topics = [i for i in range(len(questions)) if base[i]["pos"] == 1 and main_[i]["pos"] != 1]
    p = sign_test(len(only_papers), len(only_topics))
    print("\n  REAL OR LUCK? (topics only vs blend %.2f, 'right person first')" % TOPIC_WEIGHT)
    print("    only the blend right: %d    only topics right: %d    (both right or both wrong: %d)" % (
        len(only_papers), len(only_topics), len(questions) - len(only_papers) - len(only_topics)))
    print("    if both were equally good, each such question is a coin flip;")
    print("    chance of a split this uneven by luck alone: p = %.4f  (below 0.05 = unlikely to be luck)" % p)
    better = worse = same = 0
    for i, pr in enumerate(people):
        idx = [j for j, q in enumerate(questions) if q["owners"][0] == i]
        if not idx:
            continue
        d = sum(main_[j]["pos"] == 1 for j in idx) - sum(base[j]["pos"] == 1 for j in idx)
        better += d > 0
        worse += d < 0
        same += d == 0
    print("    per person (their 3 questions): blend better for %d, worse for %d, same for %d; p = %.4f" % (
        better, worse, same, sign_test(better, worse)))

    def name_of(i):
        return people[i]["name"]

    def example(i):
        q = questions[i]
        print("    Q: %s" % q["title"])
        print("       right: %s" % ", ".join(name_of(a) for a in q["authors"]))
        print("       topics only: first = %-22s (right person at %d)" % (name_of(base[i]["top"]), base[i]["pos"]))
        print("       blend %.2f : first = %-22s (right person at %d)" % (TOPIC_WEIGHT, name_of(main_[i]["top"]), main_[i]["pos"]))

    helped = sorted(only_papers, key=lambda i: -(base[i]["pos"] - main_[i]["pos"]))[:3]
    hurt = sorted(only_topics, key=lambda i: -(main_[i]["pos"] - base[i]["pos"]))[:3]
    print("\n  WHERE PAPERS HELPED MOST")
    for i in helped:
        example(i)
    print("\n  WHERE PAPERS HURT MOST")
    for i in hurt:
        example(i)

    if args.details:
        print("\n  EVERY QUESTION (position of right person: topics / blend)")
        for i, q in enumerate(questions):
            print("    %2d / %2d  %s  [%s]" % (base[i]["pos"], main_[i]["pos"], q["title"][:80],
                                            ", ".join(name_of(a) for a in q["authors"])))


if __name__ == "__main__":
    main()
