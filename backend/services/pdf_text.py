import hashlib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional


@dataclass
class PdfTextResult:
    text: str
    pages: int
    chars: int
    sha256: str


# A line that starts a list item: "-", "*", a bullet symbol, or "1." / "2)"
_BULLET_RE = re.compile(r"^(?:[-*\u2022\u25aa\u25cf\u25e6\u2023\u00b7\u2219\uf0b7\uf0a7]|\d{1,2}[.)])(?:\s+|$)")


def _normalize_text(s: str) -> str:
    """Clean PDF text but KEEP the structure: paragraphs and list items stay separate.

    Lines inside one paragraph are joined with a space. A blank line ends a paragraph.
    A line that starts with a bullet or a number starts a new item. Items are written
    out separated by a blank line, which is what decompose_cfp splits on.
    """
    s = s.replace('\ufb01', 'fi').replace('\ufb02', 'fl').replace('\r', '')
    # de-hyphenate common line breaks: e.g., algo-\n rithm -> algorithm
    s = re.sub(r"(\w+)-\n(\w+)", r"\1\2", s)

    blocks: list = []   # finished paragraphs and list items
    cur: list = []      # lines of the paragraph being built
    pending = ""        # a bullet symbol that sat alone on its line

    def flush():
        if cur:
            blocks.append(" ".join(cur))
            cur.clear()

    for raw in s.split("\n"):
        line = re.sub(r"[ \t\u00a0]+", " ", raw).strip()
        line = re.sub(r"^[\u25aa\u25cf\u25e6\u2023\u00b7\u2219\uf0b7\uf0a7]", "\u2022", line)  # all bullet symbols -> •
        if not line:
            flush()
            continue
        if pending:                      # the bullet symbol and its text were on separate lines
            flush()
            cur.append(pending + " " + line)
            pending = ""
            continue
        m = _BULLET_RE.match(line)
        if m:
            flush()
            if line[m.end():].strip():   # bullet followed by text on the same line
                cur.append(line)
            else:                        # bullet alone: the text comes on the next line
                pending = line.strip()
        else:
            cur.append(line)
    flush()
    return "\n\n".join(blocks).strip()


def _extract_with_pymupdf(data: bytes) -> Optional[Dict]:
    try:
        import fitz  # PyMuPDF
    except Exception:
        return None
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        return None
    texts = []
    for page in doc:
        # "blocks" gives paragraph-sized chunks in reading order. Joining them with a blank
        # line keeps the paragraph and list structure that plain "text" mode loses.
        blocks = page.get_text("blocks", sort=True) or []
        t = "\n\n".join(
            (b[4] or "").strip() for b in blocks
            if len(b) > 6 and b[6] == 0 and (b[4] or "").strip()
        )
        texts.append(t)
    full = "\n\n".join(texts)
    return {"text": full, "pages": len(doc)}


def _extract_with_pdfminer(data: bytes) -> Optional[Dict]:
    try:
        from pdfminer.high_level import extract_text
    except Exception:
        return None
    try:
        text = extract_text(io.BytesIO(data)) or ""
        # pages count fallback unknown; leave as 0
        return {"text": text, "pages": 0}
    except Exception:
        return None


def extract_pdf_text(data: bytes) -> PdfTextResult:
    sha = hashlib.sha256(data).hexdigest()
    # try PyMuPDF first
    out = _extract_with_pymupdf(data)
    if out is None or not (out.get("text") or "").strip():
        # fallback to pdfminer
        out = _extract_with_pdfminer(data) or {"text": "", "pages": 0}
    text = _normalize_text(out.get("text") or "")
    return PdfTextResult(text=text, pages=int(out.get("pages") or 0), chars=len(text), sha256=sha)


def persist_cfp_text(cache_dir: Path, res: PdfTextResult, meta: Optional[Dict] = None) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    base = cache_dir / f"{res.sha256}"
    txt_path = base.with_suffix(".txt")
    json_path = base.with_suffix(".json")
    txt_path.write_text(res.text, encoding="utf-8")
    payload = {"pages": res.pages, "chars": res.chars, "sha256": res.sha256}
    if meta:
        payload.update(meta)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return txt_path
