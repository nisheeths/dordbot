"""Score the CfP splitter: original vs word-list version vs meaning-filter version. Reads only.

Run from the project folder:
    .venv/bin/python -m backend.scripts.evaluate_splitter 2>/dev/null
    .venv/bin/python -m backend.scripts.evaluate_splitter --show 2>/dev/null   # list every new piece
    .venv/bin/python -m backend.scripts.evaluate_splitter --top3 2>/dev/null   # top 3 for real topics

Three versions are scored side by side:
  original = the original splitting rule (_original_chunks, unchanged code)
  wordlist = the cleaning + the "6% admin words" test (what the app uses: decompose_cfp)
  meaning  = the cleaning + the meaning filter (v2 option, not used by the app)
Real-topic pieces that a filter DROPS are listed first: that is the worst error.
PDFs without labels are NOT scored: only piece counts, and every kept/dropped piece of the
meaning filter is written to splitter_v2/review/<pdf>.txt for review by hand.

Labels: "y" = real research topic, "n" = everything else.
  - 01 and 05: Rehan's labels, read from labelling_sheet.md (the ONLY documents the fix was tuned on).
  - 03 and demo_cfp: Claude's labels, from heldback_labels_claude.json (held back, not tuned on).
  - any other PDF in real_cfps/: no labels, only counts (review those by hand with --show).

The new splitter cuts the text differently, so a new piece gets the label of the old
element its text mostly comes from (measured by shared word pairs).
  precision = share of output pieces that are real topics
  recall    = share of labelled real-topic elements that are still mostly (>= 50%) in the output
"""
import argparse
import glob
import hashlib
import json
import re
from pathlib import Path

from backend.services.decompose import (LONG_DOC_CHARS, _clean_long_document, _meaning_scores,
                                        _original_chunks, _split_sentence_groups, decompose_cfp)
from backend.services.pdf_text import extract_pdf_text

ROOT = Path(__file__).resolve().parents[2]
READ_LIMIT = 1000  # roughly what the meaning model reads of one piece (256 word-pieces)


def word_pairs(text):
    w = re.findall(r"[a-z0-9]+", text.lower())
    return set(zip(w, w[1:]))


def read_rehan_labels():
    """Labels typed into labelling_sheet.md, matched with the full texts in labelling_elements.json."""
    full = json.loads((ROOT / "labelling_elements.json").read_text(encoding="utf-8"))
    labels, cur = {}, None
    for line in (ROOT / "labelling_sheet.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            cur = line[3:].split(" (")[0]
            labels[cur] = []
        m = re.match(r"^\| (\d+) \|.*\| *([yYnN]) *\|$", line.strip())
        if m:
            labels[cur].append(m.group(2).lower())
    out = {}
    for name, texts in full.items():
        if len(labels.get(name, [])) != len(texts):
            raise SystemExit(f"{name}: {len(texts)} elements but {len(labels.get(name, []))} labels")
        out[name] = {"texts": texts, "labels": labels[name], "by": "Rehan"}
    return out


def find_pdfs():
    """All PDFs in real_cfps/ plus demo_cfp.pdf; the same file twice is used once."""
    seen, pdfs = set(), []
    for p in sorted(glob.glob(str(ROOT / "real_cfps" / "*.pdf"))) + [str(ROOT / "demo_cfp.pdf")]:
        if not Path(p).exists():
            continue
        h = hashlib.sha256(Path(p).read_bytes()).hexdigest()
        if h not in seen:
            seen.add(h)
            pdfs.append(Path(p))
    return pdfs


def score(pieces, old_texts, old_labels):
    """Precision/recall of `pieces` against labelled old elements."""
    old_pairs = [word_pairs(t) for t in old_texts]
    piece_labels = []
    for p in pieces:
        pp = word_pairs(p)
        best = max(range(len(old_texts)), key=lambda i: len(pp & old_pairs[i]))
        piece_labels.append(old_labels[best])
    all_pairs = set().union(*[word_pairs(p) for p in pieces]) if pieces else set()
    y_idx = [i for i, l in enumerate(old_labels) if l == "y"]
    kept = [i for i in y_idx if len(old_pairs[i] & all_pairs) >= 0.5 * max(len(old_pairs[i]), 1)]
    tp = piece_labels.count("y")
    return {"precision": (tp, len(pieces)), "recall": (len(kept), len(y_idx)),
            "piece_labels": piece_labels}


def units_found(pieces, units):
    """How many topic sentences sit (>= 70% of their word pairs) inside the part of one
    piece that the model reads (its first READ_LIMIT characters)."""
    found = 0
    for u in units:
        up = word_pairs(u)
        if any(len(up & word_pairs(p[:READ_LIMIT])) >= 0.7 * len(up) for p in pieces):
            found += 1
    return found, len(units)


def frac(t):
    n, d = t
    return f"{n}/{d} = {100 * n / d:.0f}%" if d else "n/a"


def top3(texts, store, embedder):
    from backend.models.schemas import RecommendRequest, WorkElement
    from backend.services.match import recommend_team
    els = [WorkElement(id=str(i), text=t, keyphrases=[]) for i, t in enumerate(texts)]
    res = recommend_team(RecommendRequest(cfp_elements=els, top_k=3, min_similarity=0.25), store, embedder)
    out = []
    for a in res.assignments:
        cands = [f"{c.name} {c.similarity:.2f}" for c in a.candidates]
        out.append(", ".join(cands) if cands else "no strong match")
    return out


def pieces_for(text, version):
    """The work-element texts each version makes (same steps as decompose_cfp)."""
    if version == "original":
        return _original_chunks(text)
    if len(text.strip()) > LONG_DOC_CHARS:
        chunks = _clean_long_document(text, version)
    else:
        chunks = _original_chunks(text)
    return [g for ch in chunks for g in _split_sentence_groups(ch)]


VERSIONS = ("original", "wordlist", "meaning")


def junk_with_expert(pieces, labels, engine):
    """Pieces labelled 'n' that still get someone at the 0.25 cutoff, and who comes first most."""
    junk = [p for p, l in zip(pieces, labels) if l == "n"]
    if not junk:
        return 0, 0, "-"
    from collections import Counter
    firsts = Counter(a.split(" ")[0] + " " + a.split(" ")[1] for a in top3(junk, *engine)
                     if a != "no strong match")
    top = firsts.most_common(1)
    return sum(firsts.values()), len(junk), (f"{top[0][0]} x{top[0][1]}" if top else "-")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true", help="print every meaning-filter piece with its label")
    ap.add_argument("--top3", action="store_true", help="top 3 faculty for real-topic pieces (all three versions)")
    ap.add_argument("--junk", action="store_true", help="junk pieces that still get an expert (index A)")
    ap.add_argument("--index", default="backend/data_semantic")
    ap.add_argument("--review-dir", default="splitter_v2/review")
    args = ap.parse_args()

    labelled = read_rehan_labels()
    claude = json.loads((ROOT / "heldback_labels_claude.json").read_text(encoding="utf-8"))
    engine = None
    if args.top3 or args.junk:
        from backend.services.embed import load_embedder
        from backend.services.vector_store import FaissStore
        store = FaissStore()
        store.load(str(ROOT / args.index))
        engine = (store, load_embedder(ROOT / args.index))

    lost_lines, report_lines = [], []
    for pdf in find_pdfs():
        name = pdf.name
        text = extract_pdf_text(pdf.read_bytes()).text
        out = {v: pieces_for(text, v) for v in VERSIONS}
        if name in labelled:
            info = labelled[name]
            if info["texts"] != out["original"]:
                print(f"WARNING {name}: labelled elements differ from the original splitter output")
            role = "TUNED ON (labels: Rehan)"
        elif name in claude:
            info = {"texts": out["original"], "labels": claude[name]["labels"], "by": "Claude"}
            role = "HELD BACK (labels: Claude)"
        else:
            info = None
            role = "HELD BACK (no labels; not scored)"

        lines = [f"\n=== {name}  [{role}]"]
        for v in VERSIONS:
            pieces = out[v]
            longest = max((len(p) for p in pieces), default=0)
            line = f"  {v:8s}: {len(pieces):3d} elements, longest {longest:5d} chars"
            if info:
                sc = score(pieces, info["texts"], info["labels"])
                line += f" | precision {frac(sc['precision'])} | recall {frac(sc['recall'])}"
                if engine and args.junk:
                    n, d, who = junk_with_expert(pieces, sc["piece_labels"], engine)
                    line += f" | junk with an expert {n}/{d} (first most: {who})"
            if name in claude and "topic_units" in claude[name]:
                line += f" | topic sentences readable {frac(units_found(pieces, claude[name]['topic_units']))}"
            lines.append(line)
        report_lines += lines

        long_doc = len(text.strip()) > LONG_DOC_CHARS
        cands = [g for ch in _clean_long_document(text, "none") for g in _split_sentence_groups(ch)] \
            if long_doc else []
        if info and long_doc:
            # every labelled real-topic piece that a filter throws away
            cl = score(cands, info["texts"], info["labels"])["piece_labels"]
            for v in ("wordlist", "meaning"):
                kept = set(out[v])
                for c, l in zip(cands, cl):
                    if l == "y" and c not in kept:
                        lost_lines.append(f"  {name} | {v:8s} drops: {' '.join(c.split())[:160]}")
            if name in claude and "topic_units" in claude[name]:
                for u in claude[name]["topic_units"]:
                    for v in ("wordlist", "meaning"):
                        if units_found(out[v], [u])[0] == 0:
                            lost_lines.append(f"  {name} | {v:8s} loses topic sentence: {u[:140]}")

        if not info and long_doc:
            # unlabelled: write what the meaning filter keeps and drops, for review by hand
            sc = _meaning_scores(cands) or [float("nan")] * len(cands)
            kept = set(out["meaning"])
            rd = ROOT / args.review_dir
            rd.mkdir(parents=True, exist_ok=True)
            rows = [f"{name}: meaning filter (margin in decompose.MEANING_MARGIN). "
                    f"score = admin similarity - research similarity; dropped when above the margin.",
                    f"pieces: original {len(out['original'])}, wordlist {len(out['wordlist'])}, "
                    f"meaning {len(out['meaning'])} (before the filter {len(cands)})", ""]
            for tag, want in (("DROPPED", False), ("KEPT", True)):
                rows.append(f"##### {tag}")
                for c, x in zip(cands, sc):
                    if (c in kept) == want:
                        rows.append(f"[{x:+.3f}] {' '.join(c.split())}")
                rows.append("")
            (rd / (pdf.stem + ".txt")).write_text("\n".join(rows), encoding="utf-8")

        if args.show:
            after = out["meaning"]
            labels = score(after, info["texts"], info["labels"])["piece_labels"] if info else ["?"] * len(after)
            report_lines.append("  meaning-filter pieces:")
            for i, (p, l) in enumerate(zip(after, labels), 1):
                report_lines.append(f"    {i:2d} [{l}] {len(p):4d}  {' '.join(p.split())[:150]}")

        if args.top3 and info:
            for v in VERSIONS:
                labels = score(out[v], info["texts"], info["labels"])["piece_labels"]
                real = [p for p, l in zip(out[v], labels) if l == "y"]
                report_lines.append(f"  -- top 3 for real-topic elements, {v} ({len(real)}):")
                for p, ans in zip(real, top3(real, *engine)):
                    report_lines.append(f"     [{len(p):4d}] {' '.join(p.split())[:70]}\n            -> {ans}")

    print("##### LABELLED REAL TOPICS THAT A FILTER DROPS (worst error) #####")
    print("\n".join(lost_lines) if lost_lines else "  none")
    print("\n".join(report_lines))
    print(f"\nReview files for unlabelled PDFs: {args.review_dir}/")


if __name__ == "__main__":
    main()
