"""Show the keyword file (each person's topics), and why a word search can or cannot find someone.

Run from the project folder:
    .venv/bin/python -m backend.scripts.show_keywords 2>/dev/null
    .venv/bin/python -m backend.scripts.show_keywords --text "network problems that keep changing over time" 2>/dev/null

With --text, it checks every word of your search against everyone's topics. A word search can
only find someone through a word they share. If no word is shared, it has nothing to go on.
"""
import argparse
import json
import re

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS


def load_people(path):
    data = json.load(open(path, encoding="utf-8"))
    return data if isinstance(data, list) else data.get("employees", data)


def words(text):
    return re.findall(r"[a-z]+", text.lower())


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", default="backend/data/employees.clean.json")
    parser.add_argument("--text", help="a search text to check word by word")
    args = parser.parse_args()
    people = load_people(args.file)

    if not args.text:
        print("%d people, from %s\n" % (len(people), args.file))
        for p in people:
            print("%-24s %s" % (p["name"], p.get("skills_text", "")))
        return

    print('Search: "%s"\n' % args.text)
    shared_any = False
    for w in dict.fromkeys(words(args.text)):          # each word once, in order
        if w in ENGLISH_STOP_WORDS:
            continue
        hits = [p["name"] for p in people if w in words(p.get("skills_text", ""))]
        shared_any = shared_any or bool(hits)
        print("  %-12s %s" % (w, ", ".join(hits) if hits else "(in nobody's topics)"))
    print("\n%s" % ("A word search can only rank people by the shared words above, even when a shared "
                    "word is not what the search is really about."
                    if shared_any else
                    "No word is shared with anyone's topics, so a word search has nothing to go on."))


if __name__ == "__main__":
    main()
