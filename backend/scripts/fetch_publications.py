"""Fetch each faculty member's paper titles from DBLP (and OpenAlex, if a key is set).

Run from the project folder:
    .venv/bin/python -m backend.scripts.fetch_publications --only urbi-chatterjee,amey-karkare
    .venv/bin/python -m backend.scripts.fetch_publications            # all 37 people

What it does, person by person:
  1. Ask DBLP "which authors have this name?"
  2. For every author with exactly that name, read their DBLP page and look for
     proof that it is our person: the same homepage, an IIT Kanpur affiliation,
     or co-authors who are also on our faculty list.
  3. If OPENALEX_API_KEY is set: find the person on OpenAlex too (only accepted
     when OpenAlex lists IIT Kanpur), and read their recent works.
  4. Write everything to backend/data/publications.json, and write the truly
     unclear cases to backend/data/publications_review.md for a human to check.

Rules it keeps:
  * DBLP only through https://api.dblp.org/v1/ (never dblp.org itself), with
    app=dordbot_0.1 on every request, and at most one request per second.
  * Every raw reply is saved in backend/data/publications_cache/. A second run
    reads the saved copy and sends no request at all.
  * The OpenAlex key is read from the environment variable OPENALEX_API_KEY. It is
    removed from the address before the cache file name is made, so it is never
    written to disk.
"""
import argparse
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional

DATA = Path("backend/data")
CACHE = DATA / "publications_cache"
DBLP_API = "https://api.dblp.org/v1"
OPENALEX_API = "https://api.openalex.org"
APP = "dordbot_0.1"
MIN_GAP_SECONDS = 1.1          # a little over 1 request per second, per site
MAX_CANDIDATES = 4             # DBLP authors with the same name we look at, per person
OPENALEX_FROM_YEAR = 2015      # works older than this are not fetched from OpenAlex

_last_call: Dict[str, float] = {}
stats = {"from_cache": 0, "from_web": 0}


# ---------------------------------------------------------------- web + cache

def _get(url: str, cache_name: str) -> Optional[bytes]:
    """Return the reply for `url`: from the cache if we have it, else from the web.

    `cache_name` is the readable file name for the saved copy. It never contains
    the OpenAlex key.
    """
    path = CACHE / cache_name
    if path.exists():
        stats["from_cache"] += 1
        return path.read_bytes()

    host = urllib.parse.urlparse(url).netloc
    for attempt in range(4):
        wait = MIN_GAP_SECONDS - (time.time() - _last_call.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": "dordbot/0.1 (research prototype)"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
            stats["from_web"] += 1
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            return body
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (401, 403) and "openalex" in host:
                raise SystemExit(
                    "\nOpenAlex rejected the key (HTTP %d). Usual causes: the email link was not "
                    "clicked yet, the key was copied with a space or missing characters, or "
                    "the clipboard held something else. Check it at openalex.org/settings/api "
                    "and run again." % e.code)
            if e.code == 429 or e.code >= 500:
                # Too many requests (or server trouble): wait, then try again.
                pause = int(e.headers.get("Retry-After") or 0) or 60 * (attempt + 1)
                print("    site said %d, waiting %ds before trying again" % (e.code, pause))
                time.sleep(pause)
                continue
            raise
    raise RuntimeError("gave up on %s after several waits" % host)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


# ---------------------------------------------------------------- name helpers

def norm_name(name: str) -> str:
    """'Rajat Mittal 0001' -> 'rajat mittal'; also drops accents, dots and hyphens."""
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"\b\d{4}\b", " ", name)          # DBLP's number for same-name people
    name = re.sub(r"[.\-]", " ", name.lower())
    return " ".join(name.split())


def norm_url(url: str) -> str:
    u = url.strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    u = re.sub(r"(index\.html?|home)$", "", u)
    return u.rstrip("/")


def clean_title(title: str) -> str:
    title = " ".join(title.split())
    return title.rstrip(".").strip()


def title_key(title: str) -> str:
    """Used to spot the same paper twice (e.g. a preprint and the final version)."""
    return re.sub(r"[^a-z0-9]", "", title.lower())


# ---------------------------------------------------------------- DBLP

def dblp_search(name: str) -> List[Dict]:
    q = urllib.parse.urlencode({"q": name, "format": "json", "h": 30, "app": APP})
    body = _get("%s/search/author/api?%s" % (DBLP_API, q), "dblp_search_%s.json" % _slug(name))
    hits = (json.loads(body).get("result", {}).get("hits", {}) or {}).get("hit", []) or []
    out = []
    for h in hits:
        info = h.get("info", {})
        pid = (info.get("url") or "").split("/pid/")[-1]
        if pid:
            out.append({"pid": pid, "name": info.get("author", "")})
    return out


def dblp_person(pid: str) -> Dict:
    """Read one DBLP author page: homepages, affiliations, and all papers."""
    url = "%s/pid/%s.xml?app=%s" % (DBLP_API, pid, APP)
    body = _get(url, "dblp_pid_%s.xml" % _slug(pid))
    root = ET.fromstring(body)
    person = root.find("person")
    urls, affils = [], []
    if person is not None:
        urls = [u.text or "" for u in person.findall("url")]
        affils = [n.text or "" for n in person.findall("note") if n.get("type") == "affiliation"]

    papers = []
    for r in root.findall("r"):
        entry = list(r)[0]
        if entry.tag == "proceedings":      # edited volumes: the person is an editor, not an author
            continue
        t = entry.find("title")
        y = entry.find("year")
        if t is None:
            continue
        title = clean_title("".join(t.itertext()))
        coauthors = [norm_name("".join(a.itertext())) for a in entry.findall("author")]
        papers.append({
            "title": title,
            "year": int(y.text) if y is not None and (y.text or "").isdigit() else None,
            "kind": "preprint" if entry.tag == "informal" else entry.tag,
            "coauthors": coauthors,
        })
    return {"pid": pid, "name": root.get("name", ""), "urls": urls, "affiliations": affils, "papers": papers}


def dblp_evidence(person: Dict, emp: Dict, faculty_names: set) -> Dict:
    """Collect reasons to believe this DBLP author is our faculty member."""
    ev = {}
    home = norm_url(emp.get("homepage") or "")
    for u in person["urls"]:
        nu = norm_url(u)
        if home and (nu == home or nu.startswith(home) or home.startswith(nu) and "/" in nu):
            ev["same_homepage"] = u
        if "iitk.ac.in" in nu:
            ev["iitk_homepage"] = u
    for a in person["affiliations"]:
        if "kanpur" in a.lower():
            ev["iitk_affiliation"] = a
    # Co-authors who are also on our faculty list (not counting the person themself).
    me = norm_name(emp["name"])
    shared = set()
    for p in person["papers"]:
        for c in p["coauthors"]:
            if c != me and c in faculty_names:
                shared.add(c)
    if shared:
        ev["iitk_coauthors"] = sorted(shared)
    return ev


def match_dblp(emp: Dict, faculty_names: set) -> Dict:
    """Pick the DBLP author who is our person, or say why we could not."""
    target = norm_name(emp["name"])
    hits = [h for h in dblp_search(emp["name"]) if norm_name(h["name"]) == target]
    if not hits:
        return {"status": "not found", "candidates": []}

    cands = []
    for h in hits[:MAX_CANDIDATES]:
        person = dblp_person(h["pid"])
        ev = dblp_evidence(person, emp, faculty_names)
        # Strong proof = homepage or affiliation. Two or more faculty co-authors also counts.
        strong = bool(ev.get("same_homepage") or ev.get("iitk_homepage") or ev.get("iitk_affiliation")
                      or len(ev.get("iitk_coauthors", [])) >= 2)
        cands.append({"pid": h["pid"], "dblp_name": h["name"], "papers": len(person["papers"]),
                      "evidence": ev, "strong": strong, "_person": person})

    strong = [c for c in cands if c["strong"]]
    weak = [c for c in cands if not c["strong"] and c["evidence"]]
    if len(strong) == 1:
        chosen, status = strong[0], "confirmed"
    elif len(strong) > 1:
        chosen, status = None, "ambiguous: several authors have proof"
    elif len(cands) == 1 and weak:
        chosen, status = cands[0], "likely (one faculty co-author)"
    elif len(cands) == 1:
        chosen, status = None, "ambiguous: one name match, no proof"
    else:
        chosen, status = None, "ambiguous: several name matches, no proof"

    def short(papers):
        return [{"title": p["title"], "year": p["year"], "kind": p["kind"]} for p in papers]

    result = {
        "status": status,
        "pid": chosen["pid"] if chosen else None,
        "candidates": [dict({k: v for k, v in c.items() if k != "_person"},
                            sample_titles=[p["title"] for p in c["_person"]["papers"][:5]]) for c in cands],
        "papers": short(chosen["_person"]["papers"]) if chosen else [],
        # Papers of every candidate, so OpenAlex can settle unclear cases later. Not saved.
        "_candidate_papers": {c["pid"]: short(c["_person"]["papers"]) for c in cands},
    }
    return result


# ---------------------------------------------------------------- OpenAlex

def _oa_url(path: str, params: Dict, key: str) -> str:
    params = dict(params)
    params["api_key"] = key
    return "%s/%s?%s" % (OPENALEX_API, path, urllib.parse.urlencode(params))


def match_openalex(emp: Dict, key: str) -> Dict:
    """Find the person on OpenAlex. Only accepted if OpenAlex links them to IIT Kanpur."""
    url = _oa_url("authors", {"search": emp["name"], "per_page": 10}, key)
    body = _get(url, "openalex_author_%s.json" % _slug(emp["name"]))
    results = json.loads(body).get("results", [])
    target = norm_name(emp["name"])
    cands = []
    for r in results:
        insts = [i.get("display_name", "") for i in (r.get("last_known_institutions") or [])]
        insts += [a.get("institution", {}).get("display_name", "") for a in (r.get("affiliations") or [])]
        kanpur = any("kanpur" in i.lower() for i in insts)
        same_name = norm_name(r.get("display_name", "")) == target or any(
            norm_name(n) == target for n in (r.get("display_name_alternatives") or []))
        if same_name:
            cands.append({"id": r["id"].split("/")[-1], "name": r.get("display_name"),
                          "works_count": r.get("works_count"), "iitk": kanpur})
    iitk = [c for c in cands if c["iitk"]]
    if len(iitk) == 1:
        chosen, status = iitk[0], "confirmed"
    elif len(iitk) > 1:
        # OpenAlex often splits one person into several profiles; take the biggest
        # IIT Kanpur one and note the others.
        chosen = max(iitk, key=lambda c: c["works_count"] or 0)
        status = "confirmed (largest of %d IIT Kanpur profiles)" % len(iitk)
    else:
        chosen, status = None, "not found at IIT Kanpur"
    out = {"status": status, "id": chosen["id"] if chosen else None, "candidates": cands, "papers": []}
    if chosen:
        params = {"filter": "author.id:%s,publication_year:>%d" % (chosen["id"], OPENALEX_FROM_YEAR - 1),
                  "per_page": 100, "sort": "publication_year:desc",
                  "select": "title,publication_year,type,authorships"}
        body = _get(_oa_url("works", params, key), "openalex_works_%s.json" % chosen["id"])
        for w in json.loads(body).get("results", []):
            if not w.get("title"):
                continue
            # Did *this* author give IIT Kanpur as their address on *this* paper?
            # This drops papers of other people that OpenAlex wrongly put in the profile.
            iitk = False
            for a in w.get("authorships") or []:
                if ((a.get("author") or {}).get("id") or "").endswith(chosen["id"]):
                    places = [i.get("display_name") or "" for i in a.get("institutions") or []]
                    places += a.get("raw_affiliation_strings") or []
                    iitk = any("kanpur" in p.lower() for p in places)
            out["papers"].append({"title": clean_title(w["title"]), "year": w.get("publication_year"),
                                  "kind": w.get("type"), "iitk": iitk})
    return out


# ---------------------------------------------------------------- main

def merge_papers(*lists: List[Dict]) -> List[Dict]:
    """One list, newest first, with each paper only once (the first source wins)."""
    seen, out = set(), []
    for source, papers in lists:
        for p in papers:
            k = title_key(p["title"])
            if k and k not in seen:
                seen.add(k)
                out.append(dict(p, source=source))
    out.sort(key=lambda p: -(p["year"] or 0))
    return out


def write_review(rows: List[Dict], path: Path):
    lines = ["# Publication matches to check by hand", "",
             "Generated by backend/scripts/fetch_publications.py. Only people whose match",
             "was truly unclear are listed. Everyone else was confirmed automatically.", ""]
    todo = [r for r in rows if r["needs_review"]]
    if not todo:
        lines.append("Nobody needs checking.")
    for r in todo:
        lines += ["## %s (homepage: %s)" % (r["name"], r["homepage"]), "",
                  "DBLP: %s" % r["dblp"]["status"]]
        for c in r["dblp"]["candidates"]:
            lines.append("- DBLP candidate %s (`%s`), %d papers, proof: %s" % (
                c["dblp_name"], c["pid"], c["papers"], json.dumps(c["evidence"]) if c["evidence"] else "none"))
            for t in c.get("sample_titles", []):
                lines.append("    - %s" % t)
        if r.get("openalex"):
            lines.append("")
            lines.append("OpenAlex: %s" % r["openalex"]["status"])
            for c in r["openalex"]["candidates"]:
                lines.append("- OpenAlex candidate %s (`%s`), %s works, IIT Kanpur: %s" % (
                    c["name"], c["id"], c["works_count"], c["iitk"]))
        lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--employees", default=str(DATA / "employees.clean.json"))
    ap.add_argument("--only", default="", help="comma-separated ids, e.g. urbi-chatterjee,amey-karkare")
    ap.add_argument("--out", default=str(DATA / "publications.json"))
    ap.add_argument("--review", default=str(DATA / "publications_review.md"))
    ap.add_argument("--ask-key", action="store_true",
                    help="type the OpenAlex key when asked (hidden, kept in memory only)")
    args = ap.parse_args()

    emps = json.load(open(args.employees, encoding="utf-8"))
    faculty_names = {norm_name(e["name"]) for e in emps}
    if args.only:
        wanted = set(args.only.split(","))
        emps = [e for e in emps if e["id"] in wanted]

    key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if args.ask_key and not key:
        import getpass
        key = getpass.getpass("OpenAlex key (hidden): ").strip()
    if not key:
        print("OPENALEX_API_KEY is not set: using DBLP only this run.\n")

    rows = []
    for e in emps:
        print("%-26s" % e["name"], end=" ", flush=True)
        d = match_dblp(e, faculty_names)
        cand_papers = d.pop("_candidate_papers")
        dblp_papers = d.pop("papers")
        row = {"id": e["id"], "name": e["name"], "homepage": e.get("homepage"), "dblp": d}
        oa_papers = []
        if key:
            o = match_openalex(e, key)
            oa_papers = o.pop("papers")
            row["openalex"] = o
        oa_iitk = [p for p in oa_papers if p.get("iitk")]
        oa_keys = {title_key(p["title"]) for p in oa_papers}

        if d["pid"]:
            # DBLP is sure. Add OpenAlex papers only where they carry the IIT Kanpur address.
            row["papers"] = merge_papers(("dblp", dblp_papers), ("openalex", oa_iitk))
            row["match"] = "dblp " + d["status"]
        elif oa_papers:
            # DBLP was unclear but OpenAlex found the IIT Kanpur person. Pick the DBLP
            # candidate who shares the most titles with them, and keep only shared titles
            # (so papers of a same-name stranger in that DBLP record are left out).
            best_pid, best_shared = None, []
            for pid, papers in cand_papers.items():
                shared = [p for p in papers if title_key(p["title"]) in oa_keys]
                if len(shared) > len(best_shared):
                    best_pid, best_shared = pid, shared
            if len(best_shared) >= 3:
                d["pid"] = best_pid
                d["status"] = "confirmed through OpenAlex (%d shared titles)" % len(best_shared)
            row["papers"] = merge_papers(("dblp", best_shared if d["pid"] else []), ("openalex", oa_iitk))
            row["match"] = "openalex " + row["openalex"]["status"]
        else:
            row["papers"] = []
            row["match"] = "none"
        # Needs a human only if neither DBLP nor OpenAlex could decide.
        # (If OpenAlex found our IIT Kanpur person but they have no recent papers, and the
        # only DBLP candidate shares no title with them, that DBLP author is someone else.
        # Nothing to check by hand: the person simply has no papers to add.)
        row["needs_review"] = (row["match"] == "none" and bool(d["candidates"])
                               and not row.get("openalex", {}).get("id"))
        rows.append(row)
        print("DBLP: %-40s papers: %3d%s" % (d["status"], len(row["papers"]),
                                             "   OpenAlex: " + row["openalex"]["status"] if key else ""))

    if not args.only:   # a test run on a few people does not overwrite the full results
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        write_review(rows, Path(args.review))
        print("\nWrote %s and %s" % (args.out, args.review))
    print("Replies read from cache: %d, fetched from the web: %d" % (stats["from_cache"], stats["from_web"]))


if __name__ == "__main__":
    main()
