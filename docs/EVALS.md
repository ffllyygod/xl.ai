# Measured results

Written by `backend/evals/report.py` from the saved replies in `backend/evals/results`. Do not edit by hand.

## Latest run

2027-01-01, commit `218380a`, model `anthropic/claude-haiku-5.5`, 45 questions, 3 rounds.

|  | xl.ai, with sources | xl.ai, answer only | Model alone, answer only |
|---|---|---|---|
| **All questions** | 129 of 135 (96%) | 132 of 135 (98%) | 96 of 135 (71%) |
| Supplier invoices (the public demo) | 65 of 69 (94%) | 67 of 69 (97%) | 50 of 69 (72%) |
| Bike rental (not seen before the first run) | 64 of 66 (97%) | 65 of 66 (98%) | 46 of 66 (70%) |
| Tables | 51 of 51 (100%) | 51 of 51 (100%) | 26 of 51 (51%) |
| Documents | 27 of 27 (100%) | 27 of 27 (100%) | 27 of 27 (100%) |
| Tables and documents together | 20 of 24 (83%) | 23 of 24 (96%) | 15 of 24 (62%) |
| Follow-up questions | 6 of 6 (100%) | 6 of 6 (100%) | 2 of 6 (33%) |
| Company definitions | 6 of 6 (100%) | 6 of 6 (100%) | 5 of 6 (83%) |
| Unclear, must ask back | 6 of 6 (100%) | 6 of 6 (100%) | 6 of 6 (100%) |
| Not in the files, must say so | 13 of 15 (87%) | 13 of 15 (87%) | 15 of 15 (100%) |

- **Steady:** 41 of 45 questions were right in every round.
- **Warnings:** the app showed a warning on 11 of 121 answers. 6 answers were wrong, and 0 of those carried a warning.
- **Time:** median 4.2 seconds, slowest 16 seconds.
- **Provider failures:** 0 questions had to be asked again because the provider did not respond. 0 stayed without a reply and count as wrong.

### What went wrong

| Question | Wrong rounds | Why |
|---|---|---|
| How much did we overpay in total compared with the contract prices? | 3 of 3 | cites a wrong page: contract-alder.pdf p2, contract-northwind.pdf p2; does not say 2825.18 |
| How much should we have charged for late returns in total? | 1 of 3 | cites a wrong page: rental-terms.pdf p1 |
| What discount does Northwind Packaging give us for paying early? | 1 of 3 | did not say that it is missing |
| Which mechanic repaired bike B-07? | 1 of 3 | did not say that it is missing |

## All runs

The same questions and the same rules each time. The app changed between the runs, and so did the model where the table says so.

| Run | App version | Model | Right answer | And right pages | Wrong | Of those with a warning | Median time |
|---|---|---|---|---|---|---|---|
| 2026-12-29 | `c0ffc92` | nemotron-3.5-super-vl-120b-a12b | 128 of 135 (95%) | 125 of 135 (93%) | 10 | 0 | 4.7 s |
| 2026-12-29 | `f35743c` | nemotron-3.5-super-vl-120b-a12b | 131 of 135 (97%) | 128 of 135 (95%) | 7 | 0 | 4.8 s |
| 2026-12-30 | `4abe18d` | nemotron-3.5-super-vl-120b-a12b | 134 of 135 (99%) | 131 of 135 (97%) | 4 | 0 | 4.0 s |
| 2027-01-01 | `77ff7d0` | claude-haiku-5.5 | 42 of 45 (93%) | 41 of 45 (91%) | 4 | 0 | 4.2 s |
| 2027-01-01 | `163e076` | claude-haiku-5.5 | 131 of 135 (97%) | 127 of 135 (94%) | 8 | 0 | 4.3 s |
| 2027-01-01 | `218380a` | claude-haiku-5.5 | 132 of 135 (98%) | 129 of 135 (96%) | 6 | 0 | 4.2 s |

### What went wrong in the run of 2026-12-29, version `f35743c`

| Question | Wrong rounds | Why |
|---|---|---|
| What is the average invoice total? | 3 of 3 | does not say 2811.42 |
| How much did we overpay in total compared with the contract prices? | 3 of 3 | cites a wrong page: contract-alder.pdf p2, contract-northwind.pdf p2 |
| What discount does Northwind Packaging give us for paying early? | 1 of 3 | did not say that it is missing |

### What went wrong in the run of 2026-12-30, version `4abe18d`

| Question | Wrong rounds | Why |
|---|---|---|
| How much did we overpay in total compared with the contract prices? | 3 of 3 | cites a wrong page: contract-alder.pdf p2, contract-northwind.pdf p2 |
| What discount does Northwind Packaging give us for paying early? | 1 of 3 | did not say that it is missing |

### What went wrong in the run of 2027-01-01, version `77ff7d0`

| Question | Wrong rounds | Why |
|---|---|---|
| How much did we overpay in total compared with the contract prices? | 1 of 1 | cites a wrong page: contract-alder.pdf p2, contract-northwind.pdf p2 |
| What discount does Northwind Packaging give us for paying early? | 1 of 1 | did not say that it is missing |
| Which mechanic repaired bike B-07? | 1 of 1 | did not say that it is missing |
| What will the hourly price of a city bike be in 2027? | 1 of 1 | did not say that it is missing |

### What went wrong in the run of 2027-01-01, version `163e076`

| Question | Wrong rounds | Why |
|---|---|---|
| How much did we overpay in total compared with the contract prices? | 3 of 3 | cites a wrong page: contract-alder.pdf p2, contract-northwind.pdf p2 |
| How many customers complained about dirty bikes? | 2 of 3 | did not say that it is missing |
| What will the hourly price of a city bike be in 2027? | 2 of 3 | did not say that it is missing |
| Which invoices must be disputed because of their price, according to our policy? | 1 of 3 | cites a wrong page: contract-alder.pdf p2 |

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
- **Interruptions:** a first attempt at the second run was lost when the provider refused further calls. The second run therefore kept its replies and continued after each refusal, over about 22 hours including a night in which the computer slept, always on the same app code. The third run was stopped and continued in the same way, within one day.
- **Another model:** the first three runs used an open model of NVIDIA, the later ones Claude Haiku 5.5. The first run with it had one round and came before any change that its failures led to. Single questions were asked again in between to check a repair. Those replies are not in the table.
- **Model alone:** the same model with all files pasted into its prompt, so it had everything it needed. It cannot cite pages, so its answers are compared without sources.

## What these numbers do not show

- The questions were written by the people who built the app. Your files and questions will differ.
- Three rounds of 45 questions are a small sample. A difference of a few percent means nothing.
- The second dataset was unseen only in the first run. Between the runs, the app was changed with the failures known, and the bike questions that failed then are right now. So the 94% of the first run says more about new files than the 100% of the later ones.
- With the new model, the app is not measurably better or worse than with the old one: 98% and 99% are 132 and 134 of 135 answers. The model alone is much better than the old one, 71% instead of 43%, and it was right on every question about a document or something missing. What the app adds is calculation over many rows, and pages and cells to check.
- In the last run, 11 right answers carried a warning. Ten of them named the year 2026, which the check did not see inside "2026-03" or the name of a table. That was corrected after the run: six of these questions, asked three times each, then got no warning. The table still shows the run as it was.
- The missing discount and the unknown mechanic were denied correctly in the last run, in words that the rules do not know, and count as wrong. In one round, the total overpaid was really missing: the answer listed the seven invoices and did not add them up.
- The average that failed in the first two runs came back unrounded, as 2811.415 where 2811.42 was expected. The app now rounds averages of amounts, and the third run got it right every time. That repair was made with the failure known.
- One answer in the second run and one in the third count as wrong on a strict reading: the missing discount was denied correctly, in words that the rules do not know. Rules are not changed after a run.
- One question fails in nearly every round of every run on a strict reading. The total overpaid is right, and all six contract prices behind it are cited. Two of these suppliers never charged too much, so the rules count their pages as wrong.
- In the third run, one right answer carried a warning, because it wrote "below by 3.12" where the rows say -3.12.
- Connected databases, the choice of sources and the daily stock hunt are not part of these questions. The stock hunt was checked on its own: 28 suggested questions over invented prices, compared by hand with results calculated separately.
- The questions miss errors too. While recording an example for the home page, the app took "more than 10 days late" from a policy as the meaning of "paid late" and did not say so. No question here covers that. The rule was corrected after the first run.
- Both datasets are clean and small. Scanned documents, large workbooks and messy exports are not measured.

## Run it again

Needs a model (see `.env.example`) and a local Postgres. From `backend/`:

```bash
uv run --env-file ../.env.local python -m evals.run --rounds 3 --alone --every 0.8
uv run python -m evals.report evals/results/FIRST.json evals/results/LATER.json evals/results/LATEST.json
```
