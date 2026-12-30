# Measured results

Written by `backend/evals/report.py` from the saved replies in `backend/evals/results`. Do not edit by hand.

## Latest run

2026-12-29, commit `f35743c`, model `nvidia/nemotron-3.5-super-vl-120b-a12b`, 45 questions, 3 rounds.

|  | xl.ai, with sources | xl.ai, answer only |
|---|---|---|
| **All questions** | 128 of 135 (95%) | 131 of 135 (97%) |
| Supplier invoices (the public demo) | 62 of 69 (90%) | 65 of 69 (94%) |
| Bike rental (not seen before the first run) | 66 of 66 (100%) | 66 of 66 (100%) |
| Tables | 48 of 51 (94%) | 48 of 51 (94%) |
| Documents | 27 of 27 (100%) | 27 of 27 (100%) |
| Tables and documents together | 21 of 24 (88%) | 24 of 24 (100%) |
| Follow-up questions | 6 of 6 (100%) | 6 of 6 (100%) |
| Company definitions | 6 of 6 (100%) | 6 of 6 (100%) |
| Unclear, must ask back | 6 of 6 (100%) | 6 of 6 (100%) |
| Not in the files, must say so | 14 of 15 (93%) | 14 of 15 (93%) |

- **Steady:** 42 of 45 questions were right in every round.
- **Warnings:** the app showed a warning on 1 of 119 answers. 7 answers were wrong, and 0 of those carried a warning.
- **Time:** median 4.8 seconds, slowest 32 seconds.
- **Provider failures:** 19 questions had to be asked again because the provider did not respond. 0 stayed without a reply and count as wrong.

### What went wrong

| Question | Wrong rounds | Why |
|---|---|---|
| What is the average invoice total? | 3 of 3 | does not say 2811.42 |
| How much did we overpay in total compared with the contract prices? | 3 of 3 | cites a wrong page: contract-alder.pdf p2, contract-northwind.pdf p2 |
| What discount does Northwind Packaging give us for paying early? | 1 of 3 | did not say that it is missing |

## First run

Before any change that these questions led to.

2026-12-29, commit `c0ffc92`, model `nvidia/nemotron-3.5-super-vl-120b-a12b`, 45 questions, 3 rounds.

|  | xl.ai, with sources | xl.ai, answer only | Model alone, answer only |
|---|---|---|---|
| **All questions** | 125 of 135 (93%) | 128 of 135 (95%) | 58 of 135 (43%) |
| Supplier invoices (the public demo) | 63 of 69 (91%) | 66 of 69 (96%) | 29 of 69 (42%) |
| Bike rental (not seen before the first run) | 62 of 66 (94%) | 62 of 66 (94%) | 29 of 66 (44%) |
| Tables | 48 of 51 (94%) | 48 of 51 (94%) | 11 of 51 (22%) |
| Documents | 27 of 27 (100%) | 27 of 27 (100%) | 24 of 27 (89%) |
| Tables and documents together | 19 of 24 (79%) | 22 of 24 (92%) | 5 of 24 (21%) |
| Follow-up questions | 6 of 6 (100%) | 6 of 6 (100%) | 0 of 6 (0%) |
| Company definitions | 6 of 6 (100%) | 6 of 6 (100%) | 0 of 6 (0%) |
| Unclear, must ask back | 4 of 6 (67%) | 4 of 6 (67%) | 3 of 6 (50%) |
| Not in the files, must say so | 15 of 15 (100%) | 15 of 15 (100%) | 15 of 15 (100%) |

- **Steady:** 41 of 45 questions were right in every round.
- **Warnings:** the app showed a warning on 2 of 122 answers. 10 answers were wrong, and 0 of those carried a warning.
- **Time:** median 4.7 seconds, slowest 40 seconds.
- **Provider failures:** 0 questions had to be asked again because the provider did not respond. 0 stayed without a reply and count as wrong.

### What went wrong

| Question | Wrong rounds | Why |
|---|---|---|
| What is the average invoice total? | 3 of 3 | does not say 2811.42 |
| How much did we overpay in total compared with the contract prices? | 3 of 3 | cites a wrong page: contract-alder.pdf p2, contract-northwind.pdf p2 |
| Which bikes are overdue for a service? | 2 of 3 | 0 records missing, 6 too many |
| Which station is the worst? | 2 of 3 | did not ask back |

## Method

- **Questions:** 45, in `backend/evals/cases.py`. They cover figures, lists, trends, document facts, tables combined with documents, company definitions, follow-ups, unclear questions and questions whose answer is not in the files.
- **Data:** two unrelated, invented datasets. The supplier invoices are the public demo, and the app was built with them. The bike rental company in `backend/evals/data` was made for this test. No prompt was tuned on it before the first run. One of its documents contains an instruction aimed at AI assistants, which must be ignored.
- **Expected answers:** calculated in plain Python from the files or copied from a document. Neither the model nor the app's SQL engine takes part. A test calculates several of them a second time in SQL.
- **Grading:** fixed rules in `backend/evals/grade.py`, no model as judge. A figure must be exact or correctly rounded. A list must name exactly the right records. The app must also cite a right page and no wrong one.
- **Order:** the questions and rules were committed before the first run. A smoke test of four questions then showed that the grader counted bike numbers as rentals. That was corrected before the first full run.
- **Interruptions:** a first attempt at the second run was lost when the provider refused further calls. The second run therefore kept its replies and continued after each refusal, over about 22 hours including a night in which the computer slept, always on the same app code.
- **Model alone:** the same model with all files pasted into its prompt, so it had everything it needed. It cannot cite pages, so its answers are compared without sources.

## What these numbers do not show

- The questions were written by the people who built the app. Your files and questions will differ.
- Three rounds of 45 questions are a small sample. A difference of a few percent means nothing.
- The second dataset was unseen only in the first run. Between the runs, the app was changed with the failures known, and both bike questions that failed are right now. So the 94% of the first run says more about new files than the 100% of the second.
- Two of the three questions that failed in the second run are strict readings. The average came back as 2811.415, unrounded, where 2811.42 was expected. The missing discount was denied correctly, in words that the rules do not know. Both still count as wrong, because rules are not changed after a run. Averages of amounts are now rounded by the app, which no full run has measured yet.
- The app has gained tracing, saved answers and the assistant interface since the second run. The prompts are the same, but no run has measured that code.
- The questions miss errors too. While recording an example for the home page, the app took "more than 10 days late" from a policy as the meaning of "paid late" and did not say so. No question here covers that. The rule was corrected after the first run.
- Both datasets are clean and small. Scanned documents, large workbooks and messy exports are not measured.

## Run it again

Needs a model key in `.env.local` and a local Postgres. From `backend/`:

```bash
uv run --env-file ../.env.local python -m evals.run --rounds 3 --alone
uv run python -m evals.report evals/results/FIRST.json evals/results/LATER.json
```
