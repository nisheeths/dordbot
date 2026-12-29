"""Score the three splitters on the held-back PDFs 07-12 with heldback_labels_claude_2.json.

Run from the project folder:
    .venv/bin/python -m backend.scripts.score_heldback2 2>/dev/null

A "key snippet" is a phrase that marks a real research topic. A piece counts as a real-topic piece
if it contains at least one snippet (case, spacing and ligatures ignored).
  topics found = share of key snippets that appear in at least one kept piece (recall)
  precision    = kept pieces that contain a snippet / all kept pieces (a LOWER bound: a topic's other
                 sentences do not contain a snippet, but this is the same for all three versions)
Reads only. Changes nothing.
"""
import json
import re
import unicodedata
from pathlib import Path

from backend.scripts.evaluate_splitter import VERSIONS, pieces_for
from backend.services.pdf_text import extract_pdf_text

ROOT = Path(__file__).resolve().parents[2]


def norm(s):
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"\s+", " ", s).strip()


def main():
    key = json.loads((ROOT / "heldback_labels_claude_2.json").read_text(encoding="utf-8"))
    totals = {v: [0, 0, 0, 0] for v in VERSIONS}  # snippets, found, pieces, topic pieces
    for name, info in key.items():
        if name.startswith("_"):
            continue
        pdf = ROOT / "real_cfps" / name
        if not pdf.exists():
            print(f"missing {name}")
            continue
        text = extract_pdf_text(pdf.read_bytes()).text
        snips = [norm(s) for s in info["snippets"]]
        print(f"\n=== {name}   real topics in key: {len(snips)}")
        for v in VERSIONS:
            pieces = [norm(p) for p in pieces_for(text, v)]
            found = [s for s in snips if any(s in p for p in pieces)]
            topic_pieces = sum(1 for p in pieces if any(s in p for s in snips))
            prec = f"{topic_pieces}/{len(pieces)}" + (f" = {100*topic_pieces//max(1,len(pieces))}%" if pieces else "")
            print(f"  {v:9s} pieces {len(pieces):4d} | topics found {len(found)}/{len(snips)} | topic pieces {prec}")
            missed = [s for s in snips if s not in found]
            if v != "original" and missed:
                print(f"            MISSED: {[m[:50] for m in missed]}")
            t = totals[v]
            t[0] += len(snips); t[1] += len(found); t[2] += len(pieces); t[3] += topic_pieces
    print("\n=== ALL SIX TOGETHER")
    for v in VERSIONS:
        s, f, p, tp = totals[v]
        print(f"  {v:9s} topics found {f}/{s} | pieces {p} | topic pieces {tp} ({100*tp//max(1,p)}%) | junk pieces {p-tp}")


if __name__ == "__main__":
    main()
