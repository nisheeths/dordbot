import json
import re
import uuid
from collections import Counter
from pathlib import Path
from typing import List, Optional
import yake
from ..models.schemas import WorkElement

_key = yake.KeywordExtractor(lan="en", n=3, top=8)


def _split_paragraphs(text: str) -> List[str]:
    parts = re.split(r"\n\s*\n", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _split_bullets(text: str) -> List[str]:
    lines = [l.rstrip() for l in text.splitlines()]
    items, cur = [], []
    for l in lines:
        if re.match(r"^\s*([-*•]|(\d+[\.)]))\s+", l):
            if cur:
                items.append(" ".join(cur).strip())
                cur = []
            items.append(re.sub(r"^\s*([-*•]|(\d+[\.)]))\s+", "", l).strip())
        else:
            cur.append(l.strip())
    if cur:
        items.append(" ".join(cur).strip())
    return [i for i in items if i]


# ---------------------------------------------------------------------------
# ADDED (Dec 2026): cleaning for long, real Call-for-Proposal documents.
#
# Why: a real CfP PDF has headings, page numbers, rules, forms, budgets and
# deadlines next to the research topics. The original splitter turned every one
# of those into a "work element" and searched an expert for it. It also glued
# text into pieces of up to 9,500 characters, while the meaning model reads only
# about the first 1,000 characters of a piece.
#
# Short inputs (a typed question, a short clean list such as demo_cfp.pdf) do NOT
# go through this: they keep the original behaviour above, exactly.
# All rules below are general (layout, punctuation, a small list of common
# "how to apply" words). None mentions a word from one specific document.
# Tuned only on two documents (real_cfps/01 and 05); the others are held back.
# ---------------------------------------------------------------------------

LONG_DOC_CHARS = 2000    # inputs longer than this are treated as a full document
MAX_PIECE_CHARS = 900    # pieces longer than this are cut into sentence groups
HEADING_MAX_WORDS = 12   # a non-bullet line this short with no full stop = heading
MIN_WORDS = 4            # pieces with fewer words than this are dropped
ADMIN_LIMIT = 0.06       # word-list fallback only: drop a piece if 6% or more of its words are "admin" words

_URL = r"(?:https?://\S+|www\.\S+|\S+@\S+\.\w+)"
# Bullet marks: • - * and a lone letter "o" (common in Word documents);
# lettered/roman items such as a) (a) i. (iv)
_SYMBOL_BULLET = r"(?:[•●▪◦\-–*]|o(?=\s+[A-Z(]))"
_LETTER_BULLET = r"(?:\(?[a-h]\)|\(?(?:i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii)[.)])"
_BULLET_START = re.compile(r"^\s*(?:" + _SYMBOL_BULLET + "|" + _LETTER_BULLET + r")\s+")
# Section numbers such as "2." or "3.1." in front of a heading
_NUMBER_START = re.compile(r"^\s*\d+(?:\.\d+)*[.)]?\s+(?=[A-Z])")
# A bullet in the middle of a line: after the end of a sentence, or any round bullet
_INLINE_BULLET = re.compile(
    r"(?<=[.;:!?)])\s+(?=(?:[•●▪◦]|o|\(?[a-h]\)|\(?(?:i|ii|iii|iv|v|vi|vii|viii|ix|x)[.)])\s+[A-Z(])"
    r"|\s+(?=[•●▪◦]\s+)")
_PAGE_ONLY = re.compile(r"^\s*(?:page\s*)?[-–]?\s*\d{1,3}\s*[-–]?\s*(?:(?:of|/)\s*\d{1,3})?\s*$", re.I)
_PAGE_INLINE = re.compile(r"\bpage\s+\d{1,3}\s+(?:of|/)\s+\d{1,3}\b", re.I)
_FILL_IN = re.compile(r"[_.…]{6,}")  # "________" or "......" blanks of a form
_SIGN_LINE = re.compile(
    r"^\s*(?:(?:name\s*(?:and|&)\s*)?signature\b|date\s*:?\s*$|place\s*:?\s*$|certified that\b|"
    r"i\s*/\s*we\b|seal\b|stamp\b)", re.I)
_WORD_LIMIT = re.compile(r"\(\s*[<≤]?\s*\d+\s*words?\s*\)", re.I)  # "(300 words)" in a form
_SENT_END = re.compile(r"[.!?]['\")\]]?$")

# Small, general list of words that mark "how to apply" text rather than research.
# This is what the app uses (default "wordlist"). The meaning filter below is an option, not in use.
_ADMIN = re.compile(
    r"\b(?:proposals?|submi(?:t|ts|tted|tting|ssion|ssions)|upload\w*|eligib\w*|deadline|"
    r"closing date|last date|due date|applicants?|budget\w*|grant-in-aid|expenditures?|"
    r"salar(?:y|ies)|emoluments?|overheads?|contingency|consumables|funding|funded|"
    r"certificates?|certified|endorsement|undertakings?|signatures?|letter ?head|annex\w*|"
    r"templates?|format|pdf|e-?mail|contact|tel|phone|mobile|reviewers?|criteri(?:on|a)|"
    r"panel|pi\d*|co-pi\d*|shall|must|required|requested|principal investigator|"
    r"co-?investigators?|coordinators?|consortium|"
    r"partners?|portal|website|platform|guidelines|mandatory|terms and conditions|"
    r"january|february|march|april|june|july|august|september|october|november|december|"
    r"\d{1,2}[./]\d{1,2}[./]\d{2,4}|inr|eur|lakhs?|crores?|projects?|call|organi[sz]ations?|"
    r"regulations|procedures?|selection|institutes?|s\. ?no|duration)\b|[₹€]", re.I)


def _words(s: str) -> List[str]:
    return re.findall(r"[A-Za-z][A-Za-z'’\-]*", s)


def _admin_share(s: str) -> float:
    """Share of the words in s that are 'how to apply' words (0 to 1)."""
    return len(_ADMIN.findall(s)) / max(len(_words(s)), 1)


def _is_junk_block(b: str) -> bool:
    """Page number, empty form blank, lone web/e-mail address, or signature line."""
    if _PAGE_ONLY.match(b):
        return True
    if not _words(_FILL_IN.sub(" ", b)):
        return True
    rest = re.sub(_URL, " ", b)
    if rest != b and len(_words(rest)) <= 3:
        return True
    return bool(_SIGN_LINE.match(_NUMBER_START.sub("", b)) or _SIGN_LINE.match(b))


def _split_sentence_groups(text: str, limit: int = MAX_PIECE_CHARS) -> List[str]:
    """Cut a too-long piece into groups of whole sentences, each at most `limit` characters,
    so that the meaning model reads all of it instead of silently ignoring the end."""
    if len(text) <= limit:
        return [text]
    sentences = re.split(r"(?<=[.!?;])\s+(?=[A-Z(\"“])", text)
    parts: List[str] = []
    for s in sentences:
        while len(s) > limit:  # one sentence alone is too long: cut at a space
            cut = s.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            parts.append(s[:cut].strip())
            s = s[cut:].strip()
        parts.append(s)
    groups, cur = [], ""
    for p in parts:
        if cur and len(cur) + 1 + len(p) > limit:
            groups.append(cur)
            cur = p
        else:
            cur = (cur + " " + p).strip()
    if cur:
        groups.append(cur)
    return groups


def _clean_long_document(text: str, admin_filter: str = "wordlist") -> List[str]:
    """admin_filter: "wordlist" (default, what the app uses), "meaning" (falls back to the
    word list if the model cannot load) or "none"."""
    # 1. Blocks = text between blank lines. Remove page numbers, "Page x of y",
    #    trailing footnote/page numbers, form blanks, lone addresses, signature lines.
    blocks = [" ".join(b.split()) for b in re.split(r"\n\s*\n", text.strip())]
    blocks = [_PAGE_INLINE.sub(" ", b).strip() for b in blocks]
    blocks = [re.sub(r"(?<=[A-Za-z.,;:)])\s+\d{1,2}$", "", b) for b in blocks]
    blocks = [b for b in blocks if b and not _is_junk_block(b)]
    # 2. Repeated headers/footers: the same short line (numbers ignored) 3+ times.
    key = lambda b: re.sub(r"\d+", "#", b.lower())
    counts = Counter(key(b) for b in blocks if len(b) < 100)
    blocks = [b for b in blocks if not (len(b) < 100 and counts[key(b)] >= 3)]
    # 3. Join a wrapped line back on: the previous line has no full stop and
    #    this one starts with a small letter.
    joined: List[str] = []
    for b in blocks:
        if joined and not _SENT_END.search(joined[-1]) and not joined[-1].endswith(":") \
                and re.match(r"^[a-z(]", b) and not _BULLET_START.match(b):
            sep = "" if joined[-1].endswith("-") else " "
            joined[-1] = joined[-1] + sep + b
        else:
            joined.append(b)
    # 4. Split bullets (also bullets in the middle of a line); remember which are bullets.
    pieces = []  # (text, is_bullet)
    for b in joined:
        for part in _INLINE_BULLET.split(b):
            part = part.strip()
            is_bullet = bool(_BULLET_START.match(part))
            part = _BULLET_START.sub("", part).strip()
            if part and not _is_junk_block(part):
                pieces.append((part, is_bullet))
    # 5. A heading (short non-bullet line without a full stop) is not searched on its
    #    own: it is glued in front of the next piece (at most the last two headings).
    out: List[str] = []
    heads: List[str] = []
    for part, is_bullet in pieces:
        bare = _NUMBER_START.sub("", part).strip()
        if not is_bullet and len(_words(bare)) <= HEADING_MAX_WORDS and not _SENT_END.search(bare):
            heads = (heads + [bare.rstrip(":")])[-2:]
            continue
        if heads:
            bare = ": ".join(heads) + ": " + bare
            heads = []
        out.append(bare)
    # 6. Long pieces become sentence groups. Then drop tiny pieces, repeats and
    #    form fields.
    final, seen = [], set()
    for p in out:
        for g in _split_sentence_groups(p):
            k = " ".join(g.lower().split())
            if len(_words(g)) < MIN_WORDS or k in seen:
                continue
            if _FILL_IN.search(g) or _WORD_LIMIT.search(g):
                continue
            seen.add(k)
            final.append(g)
    # 7. Drop "how to apply" pieces: by the word list (default), or by meaning.
    #    ("none" skips this step; only used by the evaluation script.)
    if admin_filter == "none":
        return final
    if admin_filter == "meaning":
        keep = _meaning_keep(final)
        if keep is not None:
            return [g for g, k in zip(final, keep) if k]
        # the model could not be loaded: _meaning_keep printed a warning
    return [g for g in final if _admin_share(g) < ADMIN_LIMIT]


# ---------------------------------------------------------------------------
# ADDED (Dec 2026, v2): the meaning filter for step 7. NOT USED BY THE APP:
# on the held-back document it did not beat the word list (splitter_fix_report_v2.md),
# so the default stayed "wordlist". Kept so it can be re-tested on more labelled CfPs.
#
# Instead of counting "admin" words, it asks the same MiniLM model the search
# uses: "does this piece sound more like an admin rule or more like a research
# topic?"
#   admin side    = the 20 general example sentences in backend/data/admin_examples.md
#                   (written by hand, not copied from any CfP)
#   research side = every faculty topic phrase in backend/data/employees.clean.json
#   score = (best similarity to an admin example) - (best similarity to a topic phrase)
# A piece is dropped when score > MEANING_MARGIN.
# MEANING_MARGIN was chosen only on real_cfps/01 and 05 (see splitter_fix_report_v2.md)
# and then frozen. The model is loaded once, the first time a long document comes in.
# If it cannot be loaded, the word-list rule above is used and a warning is printed.
# ---------------------------------------------------------------------------

MEANING_MARGIN = 0.14
_DATA = Path(__file__).resolve().parents[1] / "data"
ADMIN_EXAMPLES_FILE = _DATA / "admin_examples.md"
RESEARCH_PHRASES_FILE = _DATA / "employees.clean.json"
_meaning = {}  # filled once: "embedder", "admin" and "research" vectors, or "failed"


def _admin_examples() -> List[str]:
    lines = ADMIN_EXAMPLES_FILE.read_text(encoding="utf-8").splitlines()
    return [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")]


def _research_phrases() -> List[str]:
    """Every faculty topic phrase (topics are separated by ';'), each once."""
    people = json.loads(RESEARCH_PHRASES_FILE.read_text(encoding="utf-8"))
    seen, out = set(), []
    for p in people:
        for t in (p.get("skills_text") or "").split(";"):
            t = " ".join(t.split())
            if t and t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
    return out


def _unit_rows(m):
    import numpy as np
    m = np.asarray(m, dtype=np.float32)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-12)


def _meaning_scores(pieces: List[str]):
    """Score of every piece (higher = more admin-like), or None if the model is unavailable."""
    if _meaning.get("failed"):
        return None
    try:
        if "embedder" not in _meaning:
            from .embed import SemanticEmbedder
            emb = SemanticEmbedder()
            _meaning["admin"] = _unit_rows(emb.encode(_admin_examples()))
            _meaning["research"] = _unit_rows(emb.encode(_research_phrases()))
            _meaning["embedder"] = emb
        if not pieces:
            return []
        p = _unit_rows(_meaning["embedder"].encode(pieces))
        return ((p @ _meaning["admin"].T).max(axis=1) - (p @ _meaning["research"].T).max(axis=1)).tolist()
    except Exception as e:  # never crash the app because of the filter
        _meaning.clear()
        _meaning["failed"] = True
        print("WARNING: meaning filter unavailable (%s: %s); using the admin word list instead."
              % (type(e).__name__, e), flush=True)
        return None


def _meaning_keep(pieces: List[str]) -> Optional[List[bool]]:
    scores = _meaning_scores(pieces)
    if scores is None:
        return None
    return [s <= MEANING_MARGIN for s in scores]


def _original_chunks(text: str) -> List[str]:
    """The original splitting rule, unchanged (bullets if 3 or more, else paragraphs)."""
    bullets = _split_bullets(text)
    return bullets if len(bullets) >= 3 else _split_paragraphs(text)


def decompose_cfp(text: str) -> List[WorkElement]:
    if len(text.strip()) > LONG_DOC_CHARS:
        chunks = _clean_long_document(text)   # CHANGED: full documents get cleaned
    else:
        chunks = _original_chunks(text)       # short inputs: original behaviour
    # CHANGED: nothing longer than the model can read; no effect on short pieces
    chunks = [g for ch in chunks for g in _split_sentence_groups(ch)]
    elements: List[WorkElement] = []
    for ch in chunks:
        phrases = [k for k, _ in _key.extract_keywords(ch)]
        elements.append(WorkElement(id=str(uuid.uuid4()), text=ch, keyphrases=phrases))
    return elements
