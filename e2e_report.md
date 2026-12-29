# End-to-end check of DordBot (2026-12-29)

## What I did
- Started the backend the way `backend/README.md` says (`.venv/bin/uvicorn backend.main:app --reload`), on port 8765 because 8000 was already in use. Process id 15882 (it started worker 15887). I stopped only that process at the end; the port is free again.
- At startup it said: `DordBot search ready: SemanticEmbedder | index: backend/data_semantic`, 37 people indexed. The server was ready about 10 seconds after starting.
- I sent every PDF with curl to `POST /recommend/pdf`. This is the endpoint the web page's "recommend from PDF" button calls, and it returns the matches, coverage, confidence and gaps. (The page's other PDF button, `/cfp/upload`, saves a copy of the text to `backend/data/cfp_cache/`. I did not use it, so no files were written. The cache still has the same 2 files as before.)
- No code was changed, `frontend/` was not touched, nothing was committed, and no API key was used or printed.

## Results with real PDFs
All four returned HTTP 200. A "match" means the element got at least one person at or above the 0.25 cutoff.

demo_cfp.pdf
- Time: first call 0.33 s, second call 0.03 s. Response size 1,875 bytes.
- 5 work elements, 4 with a match. Coverage 0.80, confidence 0.37, 1 gap.
- Top 3 for the first five elements:
  1. Surender Baswana, Sumit Ganguly, Manindra Agrawal
  2. Urbi Chatterjee, Debapriya Basu Roy, Rajat Moona
  3. Adithya Vadapalli, Angshuman Karmakar, Anshu Yadav
  4. Indranil Saha, Sunil Simon (only two above the cutoff)
  5. no match. This is the planted nonsense line "Analysis of medieval poetry and its themes.", which correctly became the 1 gap.

11_FFG_AI_Ecosystems_2026.pdf
- Time: first call 0.58 s, second call 0.49 s. Response size 15,513 bytes.
- 42 work elements, 34 with a match. Coverage 0.81, confidence 0.30, 8 gaps.
- Top 3 for the first five elements:
  1. Swarnendu Biswas, Piyush Rai (only two)
  2. no match
  3. no match
  4. no match
  5. Debadatta Mishra, Subhajit Roy, Indranil Saha
- The person who comes first most often is Piyush Rai (8 elements).

09_NSF_20-503_AI_Research_Institutes.pdf
- Time: first call 1.90 s, second call 1.79 s. Response size 44,280 bytes.
- 133 work elements, 87 with a match. Coverage 0.65, confidence 0.27, 46 gaps.
- Top 3 for the first five elements:
  1. no match
  2. Piyush Rai, Soumya Dutta, Purushottam Kar
  3. Soumya Dutta, Subhajit Roy, Piyush Rai
  4. Hamim Zafar, Piyush Rai, Purushottam Kar
  5. Arnab Bhattacharya (only one)
- The person who comes first most often is Nisheeth Srivastava (15 elements).

01_ANR-DST_AppliedMath_AI_2026.pdf
- Time: first call 0.30 s, second call 0.28 s. Response size 10,146 bytes.
- 26 work elements, 22 with a match. Coverage 0.85, confidence 0.34, 4 gaps.
- Top 3 for the first five elements:
  1. no match
  2. Pritam Choudhury (only one)
  3. Nisheeth Srivastava (only one)
  4. Gunjan Kumar, Purushottam Kar, Indranil Saha
  5. Nitin Saxena, Subhajit Roy, Indranil Saha

The second call gave exactly the same names, scores, coverage and gaps as the first call for every PDF. Only the random element ids changed.

## Bad inputs
Both gave a clean error. Neither crashed the server; the health check still answered after them.
- Empty file: HTTP 400, `{"detail":"Empty file"}`.
- Text file renamed to .pdf: HTTP 400, `{"detail":"No extractable text detected; please OCR or trim to textual sections"}`.

## Speed
Nothing took longer than 10 seconds. The slowest call was the NSF PDF at about 1.9 s. The "first call loads the model" effect did not show up, because the app loads the model at startup (the "warm up" step in `main.py`). The model cost is paid in the ~10 second startup, not on the first request.

## Errors or crashes
None. Every good PDF returned 200 and both bad inputs returned 400 with a clear message. The only warning in the server log is a harmless library message about the Mac's built-in SSL version (`NotOpenSSLWarning`), which appears at startup.

## Things that looked wrong or worth raising
1. The response does not include the text of each work element, only a random id. The web page therefore shows "Work element 1, 2, 3 ..." with names under it, and the user cannot see which part of the CfP each name was matched to. Only the gaps list shows text.
2. Real CfPs are split into many elements that are paperwork rather than research work, and some of them still get matched to people. NSF gave 133 elements. Its gaps include lines such as "This document has been archived and replaced by NSF 20-604." and budget or indirect-cost rules. FFG's gaps include a contact line with a phone number and email address. Elements 2 to 4 of FFG got no match, and they look like this kind of admin text. This makes coverage partly a measure of how much paperwork the PDF has, not of how well the team fits.
3. Many matches sit just above the 0.25 cutoff (for example 0.251, 0.254, 0.258, 0.263). These are weak and look close to chance, so a top-3 list with one or two names often reflects how loose the cutoff is rather than a real fit.
4. The same few people come first again and again across a whole CfP (Nisheeth Srivastava on 15 NSF elements; Piyush Rai on 8 FFG elements). This fits the known problem that thin profiles attract broad AI text.
5. `selected_employee_id` is empty (`null`) for every element in every response, so the app never actually picks one person per element. It only lists candidates.
6. Confidence is between 0.27 and 0.37 on every PDF, even the demo one, which is low in all cases. It does not separate a good CfP from a poor one very much.
7. The error message for a fake PDF suggests OCR. That is fine for a scanned PDF, but for a file that is not a PDF at all a message like "this does not look like a PDF" would be clearer. Minor.
