# Claims document review prototype (laptop only, synthetic data)

Reads health claim documents with a small local vision model, checks every quote against the page,
flags "possible issue, see clause X" with fixed rules, and leaves every decision to the adjuster.
Design: `SPEC_prototype_gaps.md`, PRD v2, TRD v2 (outside this repo).

## Run

Python 3.11 (`python`, not `py`, on the build laptop). Ollama with `qwen3-vl:4b-instruct`.

```powershell
python -m pip install -r requirements-docreview.txt
python scripts/make_claims.py                       # synthetic_claims/ + answer_key.json
python -m pytest tests/docreview                    # offline, no model
$env:DOCREVIEW_DEV = "1"; python -m uvicorn src.docreview.main:app --port 8002
python scoring/score.py --variant both              # live, ~12 min for 3 claims x clean/messy
```

Live reader test (AT-11): `$env:DOCREVIEW_LIVE = "1"; python -m pytest tests/docreview/test_reader_live.py -m live`

Use the `-instruct` tag. Plain `qwen3-vl:4b` is a thinking build: it ignores `think=false`
and fills the context with reasoning without ever returning JSON.

## Results

First live run, 7 Dec 2026, RTX 4050 6 GB, 3 synthetic claims x clean/messy, 3 pages each
(bill, discharge summary, policy page). About 95 s per claim: bill 40-60 s, discharge 27-36 s, policy 17-19 s.

### qwen3-vl:4b-instruct

| Metric | clean | messy |
|---|---|---|
| Claims ready | 3/3 | 3/3 |
| Field accuracy (usable value correct) | 96% | 96% |
| Field returned correctly anywhere | 100% | 100% |
| Quote verified but value wrong | 2 | 2 |
| Line items correct / usable / key | 20 / 19 / 20 | 19 / 19 / 20 |
| Flag recall | 100% | 100% |
| Flag precision | 100% | 100% |
| Claim 3 false alarms | 0 | 0 |
| Seconds per page | 32.6 | 30.5 |

Peak GPU memory: 4439 MiB

| Claim | Variant | Expected | Shown | Could not verify | Missed |
|---|---|---|---|---|---|
| CLM-2026-0001 | clean | C3.2, C5.1 | C3.2, C5.1 | - | - |
| CLM-2026-0002 | clean | C3.1, C4.1 | C3.1, C4.1 | - | - |
| CLM-2026-0003 | clean | - | - | - | - |
| CLM-2026-0001 | messy | C3.2, C5.1 | C3.2, C5.1 | - | - |
| CLM-2026-0002 | messy | C3.1, C4.1 | C3.1, C4.1 | - | - |
| CLM-2026-0003 | messy | - | - | - | - |

AT-12 (clean, proposed bars): field accuracy >= 90%: pass; claim 3 false alarms = 0: pass; flag recall 4/4: pass

What the misses are:
- Field accuracy 96%: the one miss per claim is `procedure` on claims 1 and 2. The bill also prints a
  procedure name ("Laparoscopic appendectomy") and the first page read wins over the discharge
  summary's fuller wording. The correct value was extracted every time (100% "anywhere"). This is
  also the "quote verified but value wrong" count: a real quote from another page, not invented text.
- Line items: claim 1's nursing line is right but unusable because the transcript dropped its amount;
  on the messy bill one line was misread.
- Messy scans scored the same as clean ones here. The messy set is mild; do not read this as robustness.

## How a page becomes a finding

1. Pass 1: the model classifies the page and transcribes it. Pass 2: it extracts fields and bill lines
   with a quote for each, constrained to a JSON schema and validated.
2. Quote check (no model): a quote must be on the page (exact, or 90% similar with every digit equal).
   The value must come from its quote, so "She is 34 years" from the quote "34 years" is dropped.
   A bill line needs both quotes found and qty x rate = amount.
3. Rules R1 to R5 run only on values that passed. Thresholds are read from the clause text.
4. A finding is shown only if its document quote is on the page (FR-1). Wording is always
   "possible issue, see clause X"; outcome words are refused in code and in the database.
5. Only `POST /v1/claim-files/{id}/outcome`, with the adjuster's own words, records an outcome (FR-3).

## Known gaps

- Quotes are checked against the model's own transcript, so a model can invent both. The score
  reports "quote verified but value wrong" to measure this. Independent OCR is not wired in.
- Transcripts and values are stored unencrypted in SQLite (TRD wants encryption).
- Policy clauses come from `answer_key.json`, not from reading the policy page.
- If the policy start or admission date cannot be read, R3 and R4 cannot fire and say nothing.
- C1.1, C2.1, C6.1 and Annexure I of C5.1 are not implemented (no data supports them).
- One claim is processed at a time (one 6 GB GPU); no queue, no login, no tenants.
- 3 synthetic claims say little about real TPA files. Treat the numbers as a plumbing check.
