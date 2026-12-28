"""Clean the faculty skill lists.

Reads  backend/data/employees.iitk.json   (never changed)
Writes backend/data/employees.clean.json  (same people, cleaner skills_text)
       backend/data/cleaning_report.md    (before / after, for a human to check)

Run from the project folder:
    .venv/bin/python -m backend.scripts.clean_profiles
"""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
SRC = DATA / "employees.iitk.json"
OUT = DATA / "employees.clean.json"
REPORT = DATA / "cleaning_report.md"

# Words that never describe research: titles, chair names and other people's
# names that the scraper copied from the faculty web page.
JUNK_WORDS = {
    "professor", "chair", "memorial", "foundation", "director", "deputation",
    "iit", "gandhinagar", "prabhu", "goel", "ritu", "batra", "poonam", "rao",
    "remala", "rama", "tapas", "jainendra", "navlakha", "manas", "mandal", "satya",
}

# Joining words. A phrase containing one is usually a broken fragment,
# like "learning and bayesian" cut out of "machine learning and bayesian statistics".
CONNECTORS = {"and", "of", "for", "in", "to", "on", "with", "the", "a", "an"}

# Real topics that contain a joining word, so they must not be thrown away.
KEEP_PHRASES = {"internet of things", "vlsi for cryptography"}

# Topics added by hand where the web page had nothing. Each one needs a source.
MANUAL_ADD = {
    # From the "About" section of his own LinkedIn profile (seen 27 Dec 2026):
    # "optimization, including online and stochastic optimization techniques, and
    # non convex optimization, statistical learning theory, high dimensional
    # statistics, ... extreme multi-label learning, automated program repair,
    # and air-quality monitoring".
    "purushottam-kar": [
        "online optimization", "stochastic optimization", "non-convex optimization",
        "statistical learning theory", "high dimensional statistics",
        "extreme multi-label learning", "automated program repair",
        "air-quality monitoring",
    ],
    # Official IIT Kanpur profile (iitk.ac.in/dr-anil-seth): "Research Interest: Logic in
    # Computer Science." (Not the Anil Seth at IIT Ropar, who is a different person.)
    "anil-seth": ["logic in computer science"],
    # His own homepage (yadav-anshu.github.io): "My research interests are in Theoretical
    # Cryptography, especially constructions of advanced cryptographic primitives".
    "anshu-yadav": ["constructions of advanced cryptographic primitives"],
    # Official IIT Kanpur profile (iitk.ac.in/dr-mainak-chauduri): Research Interest and
    # Specialization "Computer Architecture". Official IITK featured-research page: his project
    # "Heterogeneous Advanced Cache and Memory Architectures ..." (DRAM caches). "last-level
    # caches" comes from the titles of his selected publications on the same official profile.
    "mainak-chaudhuri": [
        "computer architecture", "cache and memory architectures",
        "dram caches", "last-level caches",
    ],
    # His own homepage (cse.iitk.ac.in/users/piyush), Welcome section: "machine learning and
    # artificial intelligence", "probabilistic generative models", "optimization/inference
    # algorithms", ML "that can work well in resource-constrained settings".
    "piyush-rai": [
        "artificial intelligence", "probabilistic generative models",
        "optimization/inference algorithms",
        "machine learning in resource-constrained settings",
    ],
    # Official IIT Kanpur profile (iitk.ac.in/sutanu-gayen): Research Interest "Foundations of
    # Machine Learning and Probabilistic Algorithms"; Research Area "Algorithms; Databases and
    # Data Streaming; Theoretical Computer Science". His homepage: "the theory of machine learning".
    "sutanu-gayen": [
        "foundations of machine learning", "theory of machine learning",
        "theoretical computer science", "databases and data streaming",
    ],
    # Official IIT Kanpur profile (iitk.ac.in/angshuman-karmakar): Research Interest "Post Quantum
    # Cryptography, Side-Channel attacks and Computation on encrypted data and Cryptology".
    # (Restores a phrase the connector rule had cut.)
    "angshuman-karmakar": ["computation on encrypted data"],
}

# Typos copied from the web page.
SPELLING = {"computible": "computable"}

# Single words left over after fragments were removed (they mean nothing alone).
GLOBAL_DROP = {"foundations", "application"}

# Fixes found by reading the lists by hand. Check each one on the person's homepage.
MANUAL_DROP = {
    # These two topics belong to the entry next to his on the web page (Rajat Mittal).
    "subhajit-roy": {"quantum computing", "semidefinite programming"},
    # Leftovers of longer phrases ("human factors in computing", "computation on
    # encrypted data", "societal and humanistic aspects of computation").
    "nisheeth-srivastava": {"computing"},
    "angshuman-karmakar": {"computation"},
    "sruti-srinivasa-ragavan": {"humanistic aspects"},
}


def is_part_of(small, big):
    """True if the words of `small` appear in a row inside `big`."""
    return " " + small + " " in " " + big + " "


def clean_one(person, name_words):
    text = person["skills_text"].lower()
    for typo, fix in SPELLING.items():
        text = text.replace(typo, fix)
    raw = [p.strip() for p in text.split(";") if p.strip()]
    manual = MANUAL_DROP.get(person["id"], set())
    kept = []
    for phrase in raw:
        words = phrase.split()
        if any(w.startswith("professor") for w in words):   # "professorsoma" etc.
            continue
        if any(w in JUNK_WORDS or w in name_words for w in words):
            continue
        if any(w in CONNECTORS for w in words) and phrase not in KEEP_PHRASES:
            continue
        if phrase in GLOBAL_DROP or phrase in manual:
            continue
        kept.append(phrase)
    kept = kept + MANUAL_ADD.get(person["id"], [])
    # Keep the longest version: drop "natural" and "natural language" when
    # "natural language processing" is already there.
    final = []
    for phrase in kept:
        if any(phrase != other and is_part_of(phrase, other) for other in kept):
            continue
        if phrase not in final:
            final.append(phrase)
    return final


def main():
    people = json.load(open(SRC, encoding="utf-8"))
    name_words = {w for p in people for w in p["name"].lower().split()}
    cleaned, lines, thin = [], [], []
    for p in people:
        phrases = clean_one(p, name_words)
        q = dict(p)
        q["skills_text"] = "; ".join(phrases)
        cleaned.append(q)
        flag = ""
        if len(phrases) < 2:
            flag = "  <-- NEEDS DATA"
            thin.append(p["name"])
        lines.append("### %s%s\nBefore: %s\n\nAfter: %s\n" % (
            p["name"], flag, p["skills_text"], q["skills_text"] or "(nothing left)"))
    json.dump(cleaned, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    head = "# Skill list cleaning report\n\nPeople needing data (fewer than 2 topics left): %s\n\n" % (
        ", ".join(thin) or "none")
    REPORT.write_text(head + "\n".join(lines), encoding="utf-8")
    print("wrote", OUT.name, "and", REPORT.name)
    print("needs data:", thin or "none")
    for p in cleaned:
        print("%-24s %s" % (p["name"], p["skills_text"]))


if __name__ == "__main__":
    main()
