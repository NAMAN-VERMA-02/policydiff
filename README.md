# policydiff

Upload (or type in) an expiring policy and its renewal. Get one calm page that says what changed, with the bad news first.

Private and local: it runs on your machine. The only thing that leaves it is a file you upload, which is sent to the Gemini (or Anthropic) API to be read (see Privacy).

## Run it

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
$env:GEMINI_API_KEY = "..."      # needed only for reading photos and PDFs (ANTHROPIC_API_KEY also works)
.venv\Scripts\python -m uvicorn app.main:app
```

Open http://127.0.0.1:8000. Without a key the app still works through **Enter manually**. For a key-free demo of the upload path, set `POLICYDIFF_EXTRACTOR=fake` (uploads return a fixed sample policy, or the contents of a JSON file).

Tests: `.venv\Scripts\python -m pytest` (77 tests, all offline).

## How it works

![policydiff pipeline drawn as an engineering drawing: Upload → Router → LLM extract → Review form → compare.py → Verdict](docs/pipeline.svg)


```mermaid
flowchart LR
    A[Photo / screenshot / HEIC / PDF] --> B{Text PDF?}
    B -- yes, pdfplumber --> C[Text]
    B -- no --> D[Page images]
    C --> E["Gemini (default gemini-3.5-flash) or Claude<br/>JSON schema output"]
    D --> E
    E --> F[Editable form<br/>user checks and fixes]
    M[Enter manually] --> F
    F --> G[compare.py]
    G --> H[Result page<br/>summary + red / green / grey]
```

1. **Reading.** Text PDFs go through `pdfplumber`; if a PDF has almost no text it is treated as a scan and its first 20 pages are sent as images. Photos are converted to JPEG (HEIC via `pillow-heif`) and shrunk. The model must answer through a `record_policy` tool whose input schema is the policy shape, so the output is always structured JSON. At most 120,000 characters of a PDF are sent.
2. **Checking.** Whatever was read, including a manual entry, lands in the same editable form. Nothing is compared until the user saves both policies.
3. **Comparing** (`app/compare.py`, `app/money.py`):
   - Money is parsed from `$1,000,000`, `1M`, `1.5MM`, `500k`, `1 million`, `$1M / $2M`, percentages. Equal amounts written differently are not a change.
   - Coverages, endorsements and exclusions are matched by normalized name (case, punctuation and filler words like "coverage" ignored). A short synonym list (for example Contents = Personal Property, GL = General Liability, Med Pay = Medical Payments) is applied first. Leftovers that are 80% similar are treated as a rename. Both kinds show in grey as "Matched as the same coverage" with the two names, and their values are still compared.
   - Red: lower limit, higher deductible, higher premium, dropped coverage, removed endorsement, new exclusion, different insured, a gap between the old end date and the new start date, or a figure that can't be compared (shown as "please check"). Green: the opposite. Grey: renames, new policy number.
   - The summary is three plain lines. Red items are listed first, premium last within red.

## Privacy

What this app does: it never writes an uploaded file to disk, it keeps each comparison (the fields you see, not the file) in a local SQLite file, and it deletes a comparison 24 hours after it was last changed. It has no analytics and does not train anything. Anyone with a comparison's long link can open it while it exists; there are no accounts.

What the AI provider does is the provider's policy, not this app's. The home page says which provider is in use and that the file is sent to it under its API terms. For Google Gemini, its Additional Terms (effective March 23, 2026, read on 9 Dec 2026) say that on unpaid quota, such as a free key, Google uses submitted content to improve its products and human reviewers may read it, and that on a billed Cloud project it does not use prompts or responses to improve its products but logs them for a limited time to detect misuse. Use a billed key for real client documents. I did not check Anthropic's API terms for this README, so read them before using the Claude path with client data.

## Email intake

Save a forwarded carrier email as an `.eml` file and add it on the home page. `app/intake.py` pulls out its PDF attachments with Python's standard `email` module (including PDFs inside a forwarded email); there is no mail server and nothing watches an inbox. Two PDFs go to Old and New, the one with the earlier start date as Old, and if the dates can't be read the page says to check the order. One PDF goes to the first empty slot. Only the first two PDFs are read, and a warning says when more were attached. Everything then goes through the same editable form.

## Check report

The result page has a "Download check report (PDF)" button. It opens `/report`, a plain page with the date, both policies' identifiers, every change labelled RED, GREEN or GREY in words, any incomplete-read warning, and the "check against the original documents" note, then opens the browser's print dialog, where "Save as PDF" makes the file. I chose this over a PDF library: it adds no dependency (the common pure-Python PDF writers pull in font libraries), it works on phones, and it looks the same as the page. The cost is that the PDF is made by the user's browser, not saved by the server, and the date is the day the report was opened.

## Accuracy eval

`eval/run_eval.py` scores extraction against hand-labelled public documents in `eval/specimens/`, with labels in `eval/labels/`. Labels were made by reading the documents (the page images where the text layer was ambiguous), not by running the extractor. The PDFs themselves are not in this repo (they belong to their publishers); the label files name each source file, so run `python eval/download_specimens.py` to fetch them from their original sources and re-run the eval. The Chubb link in its label file returns 404 now, so that one specimen cannot be re-downloaded; the script reports it and carries on.

| Document | What it is |
|---|---|
| `chubb_bop.pdf` | Chubb sample Businessowners declarations (carrier) |
| `swinerton_gl.pdf` | Ironshore CGL declarations stamped SAMPLE (carrier, hosted by a contractor) |
| `wake_gl.pdf` | Real GL declarations of Wake County, NC, published in a county bid addendum |
| `wv_brim_property.pdf` | Real excess property declarations of the State of West Virginia, published by its BRIM agency |
| `mcnicholas_home.pdf` | Annotated sample homeowners declarations ("Company ABZ"), hosted by a law firm. Not from a carrier or a state agency, and its text layer is garbled OCR |

I tried to add a Florida CFO sample declarations page but the site refused connections from this machine, so it is not included. Two of the five are real executed policies rather than specimens, and one is not from a carrier or regulator; read the numbers with that in mind. All five are declarations-style documents; a stack of renewal-vs-expiring pairs from a real agency is the better test and does not exist yet.

**Live extractor run** (`python eval/run_eval.py --live`, Gemini `gemini-3.5-flash`, one run, 5 documents, 7 Dec 2026):

| Check | Result |
|---|---|
| Fields (insured, policy no., carrier, dates, premium) | 28/29 (97%) |
| Coverages found (name matched at 0.6 similarity) | 38/38 (100%) |
| Limits correct, of matched coverages | 38/38 (100%) |
| Deductibles correct, of matched coverages | 35/38 (92%) |
| Coverage precision (returned that are real) | 38/42 (90%) |
| Endorsements found / precision | 34/35 (97%) / 34/34 (100%) |
| Exclusions found / precision | 27/27 (100%) / 27/27 (100%) |

The one field miss was a carrier written "SAFETY NATIONAL CASUALTY CORP" against my expanded label (an abbreviation, not a wrong carrier). The three deductible misses were not itemised. Model output varies between runs, so treat these as one sample on five documents, not a stable accuracy figure. The Claude path has not been run live.

**Offline run (what was actually run).** `python eval/run_eval.py` checks something weaker: does each hand label literally appear in the text the extractor would be sent? It is an upper bound on what the text path can deliver, not an accuracy score for the model.

| Check | Result |
|---|---|
| Fields (insured, policy no., carrier, dates, premium) found in text | 29/29 (100%) |
| Coverage names found | 31/38 (82%) |
| Limit and deductible values found | 51/52 (98%) |
| Endorsement titles found | 31/35 (89%) |
| Exclusion titles found | 23/27 (85%) |

Where it falls short: 5 of the 7 misses in coverage names are the homeowners sample, whose OCR text layer is garbled. The live run still read it fully (8/8 coverages), so the model copes with that text here, but there is no fallback to images yet. The rest are titles that wrap around form numbers in the text layer.

## Known limits

- Comparisons are kept in a local SQLite file (`data/policydiff.sqlite3`, or the path in `POLICYDIFF_DB`) and deleted 24 hours after their last change. Uploaded files themselves are never written to disk. There are no accounts: anyone who has the long link can open that comparison.
- The Claude extractor has been tested only with a stubbed client. The Gemini one has run live (above) and retries on 429/500/503.
- Long or partly unreadable files are read only in part (first 20 pages of a scan, first 120,000 characters of text). The result page then shows a yellow warning, because a missing endorsement or exclusion can look like a false "removed" or "new" item.
- Reading a client policy sends its text or images to the AI provider; see Privacy.
- The comparison has only been tested on made-up pairs, never on a real expiring and renewal pair from an agency.
- Coverage synonyms are a short fixed list in `app/compare.py` (Contents / Personal Property, GL, BI, PD, Med Pay, Workers Comp). Any other pair of names for the same coverage shows as one dropped and one new coverage. "BI" is read as bodily injury, never business income.
- Not legal or professional advice; the result page tells the user to check the original documents.
