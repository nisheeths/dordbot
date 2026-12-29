# Splitter fix: result note

Date: 2026-12-29. Changed file: `backend/services/decompose.py` (only this one).
New files: `backend/scripts/make_labelling_sheet.py`, `labelling_sheet.md` (labels by Rehan),
`labelling_elements.json`, `heldback_labels_claude.json` (labels by Claude),
`backend/scripts/evaluate_splitter.py`, this note.
Not touched: frontend/, _backup_original/, pr_bundle/, pr2_bundle/, match.py, embed.py, the cutoff, any index.

Re-run everything:

    .venv/bin/python -m backend.scripts.evaluate_splitter 2>/dev/null
    .venv/bin/python -m backend.scripts.evaluate_splitter --show 2>/dev/null
    .venv/bin/python -m backend.scripts.evaluate_splitter --top3 2>/dev/null
    .venv/bin/python -m backend.scripts.test_real_cfps 2>/dev/null

## What changed, in plain words

- Inputs of 2,000 characters or less (typed questions, demo_cfp.pdf) use the original code, unchanged.
- Longer documents are cleaned. The cleaning removes page numbers, "Page x of y", form blanks, lone web or e-mail addresses, signature and certificate lines, and lines repeated 3 or more times. It joins wrapped lines back together and recognises more bullet styles (o, a), (i), i.). A heading is glued in front of the next piece instead of being searched alone. Any piece over 900 characters is cut into sentence groups. Finally it drops pieces with fewer than 4 words, repeats, form fields, and pieces where 6% or more of the words are general "how to apply" words.
- Tuned only on PDFs 01 and 05.

## Nothing that worked before broke

- demo_cfp.pdf: still exactly the same 5 elements.
- All 30 search tests (20 + 10 held back) give byte-for-byte the same output as before, on both indexes.
  Each test question is still exactly one, unchanged element.

## Precision and recall of "real research topic" elements

Precision = share of output elements that are real topics. Recall = share of labelled topics still (mostly) in the output.

Tuned documents (labels by Rehan):
- 01: before 65 elements, precision 8/65 = 12%, recall 8/8. After 26 elements, precision 20/26 = 77%, recall 8/8.
- 05: before 51 elements, precision 1/51 = 2%, recall 1/1. After 43 elements, precision 22/43 = 51%, recall 1/1.
- Longest element: 01 from 2,325 to 509 characters; 05 from 7,697 to 880. None over 900 now.

Held-back documents (labels by Claude, written before seeing the new output):
- 03: before 18 elements, precision 1/18 = 6%. After 44 elements, precision 10/44 = 23% by the automatic count.
  Checked by hand it is lower: only **5 of 44** pieces (11%) are really topic text: the theme sentence and the four scope areas a) to d).
  The automatic count gives 10 because pieces cut from the mixed first element inherit its "y" label.
  The 5 sentences that say what is wanted were readable by the model 0/5 times before (they sat past the
  ~1,000-character reading limit inside a 3,934-character element) and 5/5 times after.
- demo_cfp: 5/5 before and after (unchanged, as required).
- No other PDFs (02, 04) are in real_cfps/ yet; the script will pick them up automatically.

**The fix helped much less on the held-back document than on the tuned ones.** Precision went from 12% to 77% and from 2% to 51% on the tuned documents, but only from 6% to about 11% (hand count) on 03.
The gain on 03 is mainly in recall: its real topic can now be read and matched at all.

## What still looks wrong on held-back 03 (my review of `--show`)

- About 35 of the 44 pieces are grant terms and conditions: "the grantee institution shall…", audit, assets, intellectual property, publication rules.
  The general word list does not cover words like grant, grantee, audit, IPR, royalty. Adding them now would be tuning on a held-back document, so I did not.
- Sentences still cut in two where a line break falls before a capital letter:
  "…registered under the" / "Companies Act…", and "…the rights of the" / "Intellectual property…".
  The join rule only joins when the next line starts with a small letter.
- The evaluation questions ("Is the model architecture proposed… suitable…?") survive.
  One fragment, "Trusted AI development, deployment, and use?", lost its first half because that half was dropped as admin text.
- The eligibility list (IITs, NITs, private universities) was glued together as a chain of headings into one piece.
- Background ("About IndiaAI…", "Within the mission, the Safe & Trusted pillar…") is kept. That's harmless for splitting, but it gets Pritam Choudhury (0.43).

Also still wrong on the tuned documents: in 05, rules without admin words (advisory committee, literature review, deliverables, contact officers, some form labels) are kept. In 01, a few background sentences are kept.

## Top 3 for the real topics (normal index A, cutoff 0.25)

01, before: 8 blocks; the sub-topics were glued into blocks of 800 to 1,400 characters.
After: 20 separate sub-topics, each with its own answer, for example:
- Algebraic modeling, tensor decomposition: Nitin Saxena 0.42, Subhajit Roy, Indranil Saha (new: Nitin Saxena appears)
- Control-theoretic foundations, statistical learning theory: Gunjan Kumar 0.64, Purushottam Kar 0.58, Sutanu Gayen 0.56
- Fundamental limits / complexity of generalization: Satyadev Nandakumar 0.50, Manindra Agrawal, Nitin Saxena
- Multi-agent / game theory: Sunil Simon 0.39 (game theory is in his profile)
- PDE sub-topics: weak scores (0.28 to 0.37), Priyanka Bagade and Indranil Saha. Still the "outside CSE profiles" problem, not a splitting problem.

03, before: the one topic element (3,934 characters) went to Pritam Choudhury 0.34, Rajat Moona, Subhajit Roy.
After:
- System & Operations resilience: Urbi Chatterjee 0.44, Rajat Moona 0.36, Debadatta Mishra 0.36
- Security & Privacy (data leakage, model extraction): Adithya Vadapalli 0.42, Sayak Ray Chowdhury 0.35, Subhajit Roy 0.34
- Data & Model Behaviour (robustness, prompt injection): Satyadev Nandakumar 0.32, Piyush Rai 0.30, Sruti Srinivasa Ragavan 0.29
- Safety & Fairness: Pritam Choudhury 0.28, Nisheeth Srivastava 0.25 (weak, attractor)
- The security and privacy people the first report said were missing now appear.

05, before: the whole themes table (5,792 characters) went to Pritam Choudhury 0.28.
After: 22 theme pieces; 11 say "no strong match", and the rest have weak scores of 0.26 to 0.40.
That is the right behaviour for a policy document. Pritam Choudhury still comes first on pieces that mention India.

demo_cfp: identical before and after.

## Junk that still gets an expert (from test_real_cfps.py, index A)

- 01: junk elements with a match went from 23 to 2. Pritam Choudhury came first 9 times before and once after.
- 05: from 17 to 7. Pritam Choudhury came first 6 times before and 5 after.
- 03 (held back): from 11 to 15 (it got worse, because the giant rules element became many small rule pieces). Pritam Choudhury came first 6 times before and 8 after.

## Next steps (not done)

1. Look at the cutoff: on clean pieces, real topics score 0.40 to 0.64 and the remaining junk 0.25 to 0.37.
2. The attractor profile ("indian knowledge traditions"): a question for the professor, not something to delete silently.
3. Get labels for more held-back CfPs (02, 04) before changing the word list again, so new rules are tested on documents they were not built from.
