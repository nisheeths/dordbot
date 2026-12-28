"""Add recent paper titles to each faculty profile, in a NEW file.

Run from the project folder (after fetch_publications.py):
    .venv/bin/python -m backend.scripts.build_enriched_profiles

Reads   backend/data/employees.clean.json   (not changed)
        backend/data/publications.json      (from fetch_publications.py)
Writes  backend/data/employees.enriched.json

Every person keeps all their old fields (skills_text is unchanged) and gets:
    paper_titles   the chosen titles, newest first
    papers_text    the same titles joined with "; "
    papers_match   how we know these papers are this person's ("none" = no papers added)

Which papers: newest first, at most MAX_TITLES, from FROM_YEAR onward. If that
leaves fewer than MIN_TITLES (people who published less lately), we fill up with
their next-newest older papers, so they are not left with nothing.
"""
import argparse
import json
from pathlib import Path

MAX_TITLES = 30
FROM_YEAR = 2022     # "last 5 years" as of 2026
MIN_TITLES = 10


# OpenAlex also lists things that are not papers (data sets, reviews of papers, ...).
NOT_PAPERS = {"dataset", "peer-review", "software", "other", "conference-abstract", "erratum",
              "paratext", "editorial", "letter", "retraction"}


def pick_titles(papers):
    papers = [p for p in papers if p.get("kind") not in NOT_PAPERS]
    dated = sorted([p for p in papers if p.get("year")], key=lambda p: -p["year"])
    seen, unique = set(), []          # the same title twice (preprint + journal): keep the newest
    for p in dated:
        key = "".join(ch for ch in p["title"].lower() if ch.isalnum())
        if key not in seen:
            seen.add(key)
            unique.append(p)
    dated = unique
    chosen = [p for p in dated if p["year"] >= FROM_YEAR][:MAX_TITLES]
    if len(chosen) < MIN_TITLES:
        chosen = dated[:MIN_TITLES]
    return [p["title"] for p in chosen]


def papers_from_override(ov):
    """Papers for a person whose match was decided by hand (publications_overrides.json).

    Reads the saved DBLP page (from the cache, so no request is sent). If the
    override has keep_if_coauthor_in, only papers with one of those co-authors stay.
    """
    from backend.scripts.fetch_publications import dblp_person
    person = dblp_person(ov["dblp_pid"])
    keep = set(ov.get("keep_if_coauthor_in") or [])
    papers = [p for p in person["papers"] if not keep or keep & set(p["coauthors"])]
    dropped = len(person["papers"]) - len(papers)
    print("  override %s: kept %d papers, dropped %d" % (ov["dblp_pid"], len(papers), dropped))
    return papers, "hand-confirmed DBLP " + ov["dblp_pid"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--employees", default="backend/data/employees.clean.json")
    ap.add_argument("--publications", default="backend/data/publications.json")
    ap.add_argument("--overrides", default="backend/data/publications_overrides.json")
    ap.add_argument("--out", default="backend/data/employees.enriched.json")
    args = ap.parse_args()

    emps = json.load(open(args.employees, encoding="utf-8"))
    pubs = {r["id"]: r for r in json.load(open(args.publications, encoding="utf-8"))}

    overrides = {}
    if Path(args.overrides).exists():
        overrides = json.load(open(args.overrides, encoding="utf-8"))

    out, with_papers = [], 0
    for e in emps:
        r = pubs.get(e["id"], {})
        papers, match = r.get("papers", []), r.get("match", "none")
        ov = overrides.get(e["id"])
        if ov:
            papers, match = papers_from_override(ov)
        titles = pick_titles(papers) if match != "none" else []
        with_papers += bool(titles)
        out.append(dict(e, paper_titles=titles, papers_text="; ".join(titles),
                        papers_match=match if titles else "none"))

    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Wrote %s: %d people, %d with papers, %d topics only" % (
        args.out, len(out), with_papers, len(out) - with_papers))


if __name__ == "__main__":
    main()
