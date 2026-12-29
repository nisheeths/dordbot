# Splitter fix v2: meaning filter instead of the admin word list

Date: 2026-12-29. Changed file: `backend/services/decompose.py` (only this one in the app).
Extended: `backend/scripts/evaluate_splitter.py` (now scores three versions).
New files: `backend/data/admin_examples.md` (byte-for-byte copy of the approved `admin_examples_draft.md`),
`backend/scripts/search_snapshot.py`, `_backup_original/decompose_wordlist_version.py` (the v1 file, untouched),
folder `splitter_v2/` (frozen margin, tuning curve, baseline, run outputs, review files), this note.
Not touched: frontend/, match.py, score.py, embed.py, main.py, any index, the 0.25 cutoff, pr_bundle/, pr2_bundle/.
Nothing committed.

Re-run everything:

    .venv/bin/python -m backend.scripts.evaluate_splitter --junk 2>/dev/null
    .venv/bin/python -m backend.scripts.search_snapshot --compare splitter_v2/search_baseline.json 2>/dev/null
    .venv/bin/python -m backend.scripts.test_real_cfps 2>/dev/null

## Bottom line

On the one labelled held-back document (03) the meaning filter is about as good as the word list, not clearly better.
Precision is a bit higher, the same 5/5 topic sentences survive, and one more junk piece gets an expert (16 vs 15).
On the two tuned documents it is clearly worse, because the margin had to stay high so that no real theme in 05 was lost.
**Decision (Rehan, 2026-12-29): the app keeps using the word-list version.** The default of `admin_filter` in
`_clean_long_document` is `"wordlist"`, so the app's output is exactly the v1 output again (checked on every PDF).
The meaning filter stays in the file as an option (`admin_filter="meaning"`) and the evaluator still scores it, so it
can be re-tested when more held-back CfPs have labels. The app never loads the model for this filter now.

## What changed, in plain words

- All the layout steps are the same as v1: joining wrapped lines, removing page numbers, blanks, lone URLs, repeated
  headers, bullet styles, gluing headings, cutting pieces to 900 characters or less, dropping tiny pieces, repeats and form fields.
  (Checked: with the admin test switched off, both versions give exactly the same pieces on every PDF.)
- Only the last step is new. Before, a piece was dropped if 6% or more of its words were on a list of "how to apply" words.
  Now the same MiniLM model the search uses compares each piece with two sets of short texts:
  - the 20 general admin sentences in `admin_examples.md` (written by hand, not copied from any CfP);
  - all 118 faculty topic phrases in `employees.clean.json` (topics only, no paper titles, no test questions).
- score = (closest admin sentence) minus (closest faculty topic). The piece is dropped when the score is above 0.14.
- The model is loaded once, only when the first long document arrives. If it cannot load, the app prints one warning and
  uses the old word list. It does not crash. (Tested by breaking the model on purpose: the output was exactly the word-list output.)
- Inputs of 2,000 characters or less still use the original code. They never load the model.

## How the margin was chosen (only 01 and 05)

Each line shows the margin, then 01's precision and recall, the y-pieces dropped in 01, the same for 05, and the pooled precision.

- -0.20: 01 19/23, recall 8/8, 2 dropped | 05 0/0, recall 0/1, 23 dropped | 83%
- -0.10: 01 20/27, recall 8/8, 1 dropped | 05 2/2, recall 0/1, 21 dropped | 76%
- 0.00: 01 20/34, recall 8/8, 1 dropped | 05 13/18, recall 1/1, 10 dropped | 63%
- +0.02: 01 20/34, recall 8/8, 1 dropped | 05 16/22, recall 1/1, 7 dropped | 64%
- +0.06: 01 21/44, recall 8/8, 0 dropped | 05 20/30, recall 1/1, 3 dropped | 55%
- +0.10: 01 21/51, recall 8/8, 0 dropped | 05 22/43, recall 1/1, 1 dropped | 46%
- **+0.14: 01 21/57, recall 8/8, 0 dropped | 05 23/51, recall 1/1, 0 dropped | 41% (chosen)**
- +0.20: 01 21/75, recall 8/8, 0 dropped | 05 23/65, recall 1/1, 0 dropped | 31%
- +0.30: 01 21/92, recall 8/8, 0 dropped | 05 23/72, recall 1/1, 0 dropped | 27%

(Full curve in steps of 0.02, and every scored piece of 01 and 05: `splitter_v2/margin_tuning_01_05.txt`.)

Why +0.14 and not +0.02:
- Read literally, "recall 8/8 and 1/1" allows +0.02 (pooled precision 64%).
- But 05's only "y" element is the whole themes table, so recall still shows 1/1 when half the themes are gone.
  At +0.02 the filter drops 7 pieces labelled y in 05, and 6 of them are genuine policy themes
  (for example "Financing STI…" and "Frontier Technologies & Infrastructure…").
- You said a lost real topic is the worst error, so I added a stricter condition: no y-labelled piece may be dropped.
  +0.14 is the best precision under that condition.
- To be honest about timing: I added that condition after seeing the 01/05 curve, but before running the filter on any other PDF.
  The margin was written to `splitter_v2/MARGIN_FROZEN.txt` (12:45) and not changed after that.
- How sensitive it is: the closest real theme in 05 scores +0.139, just under the margin. A slightly lower margin starts losing themes.
  The policy themes of 05 sit close to the admin side because no CSE faculty topic resembles them.

## Results, three versions side by side

Precision = share of output pieces that are real topics (label inherited from the old element, same rule as v1).
Recall = share of labelled real-topic elements still mostly in the output. Junk with an expert = pieces labelled "n"
that still get someone at cutoff 0.25 on index A.

01 (tuned, labels by Rehan)
- original: 65 elements, precision 8/65 = 12%, recall 8/8, junk with an expert 23
- word list: 26 elements, precision 20/26 = 77%, recall 8/8, junk with an expert 2
- meaning: 57 elements, precision 21/57 = 37%, recall 8/8, junk with an expert 16

05 (tuned, labels by Rehan)
- original: 51 elements, precision 1/51 = 2%, recall 1/1, junk with an expert 17
- word list: 43 elements, precision 22/43 = 51%, recall 1/1, junk with an expert 7
- meaning: 51 elements, precision 23/51 = 45%, recall 1/1, junk with an expert 11

03 (held back, labels by Claude)
- original: 18 elements, precision 1/18 = 6%, recall 1/1, topic sentences readable 0/5, junk with an expert 11
- word list: 44 elements, precision 10/44 = 23%, recall 1/1, topic sentences readable 5/5, junk with an expert 15
- meaning: 36 elements, precision 11/36 = 31%, recall 1/1, topic sentences readable 5/5, junk with an expert 16
- Checked by hand: word list 5 of 44 pieces are real topic text (11%); meaning 5 of 36 (14%).
  The same 5 in both: the theme sentence and the four scope areas a) to d).

demo_cfp (held back): 5 elements, 5/5 precision and recall in all three versions (identical texts).

## Labelled real topics a filter drops (worst error)

- Meaning filter, 01 and 05: none.
- Meaning filter, 03: the automatic check flags 3 pieces, and by hand none of them is a real topic.
  They inherit "y" from the big mixed first element of 03:
  "SCOPE: Organizations may submit their proposals… must address at least two of the following four areas:" (the lead-in to the
  four areas, which are all kept), "ELIGIBILITY CRITERIA: Applicants from India-based academic institutions…" and
  "All Institutions falling in the following categories would be eligible…".
- Word list, for comparison: drops the same three in 03 plus the call-intro sentence; one in 01 ("Even if at the early stages
  of research, all projects must consider… environmental and socio-economic impacts"); one in 05 ("DST invites proposals…").

## What the meaning filter does differently on 03 (my review)

- Better: it drops most grant terms and conditions that the word list kept (grantee institution, audit, assets, IPR, royalty,
  refund of unspent balance). It does this without any of those words on a list.
- Worse: it keeps more evaluation questions ("Is there evidence of prior successful collaboration…", "Monitoring & Evaluation…").
  Those questions talk about projects and methods, so they look like research to the model. They are most of the junk that
  gets an expert (Indranil Saha first 5 times).
- Still cut in two: "…registered under the" / "Companies Act…" (a layout problem, not a filter problem).

## Must not break

- demo_cfp.pdf: exactly the same 5 elements as the original rule. The model is not even loaded.
- All 30 search test questions, both indexes: 60 of 60 results the same as the baseline (elements, keyphrases, names, scores,
  coverage). The baseline (`splitter_v2/search_baseline.json`) was saved from the v1 code before any change today,
  because no saved baseline file existed.
- `test_real_cfps.py` runs without errors on all PDFs. Pieces with a match on index A, word list then meaning:
  01 22 then 37, 03 24 then 26, 05 18 then 23, 07 7 then 8, 08 10 then 15, 09 87 then 100, 10 81 then 90, 11 34 then 50, 12 235 then 268.
  (Full outputs: `splitter_v2/test_real_cfps_wordlist.txt` and `_meaning.txt`.)

## Unlabelled PDFs (07 to 12): counts only, not scored, nothing changed because of them

- 07: original 48, word list 15, meaning 10
- 08: original 45, word list 14, meaning 18
- 09: original 39, word list 133, meaning 127
- 10: original 153, word list 108, meaning 122
- 11: original 230, word list 42, meaning 63
- 12: original 553, word list 324, meaning 364

Every piece the meaning filter drops and keeps, with its score: `splitter_v2/review/<pdf>.txt`. I have not reviewed them.

## Limits

- Only one held-back document has labels, and I wrote those labels, not you. One document is too little to say either filter is better.
- The research side is "CSE faculty topics", so real topics outside CSE (policy themes in 05) look admin-like. That is why the margin has to be high.
- Next step: label 2 or 3 of 07 to 12 (by you, before looking at the review files) and rerun the same three-way comparison without changing anything.
