## Method

- **Questions:** 45, in `backend/evals/cases.py`. They cover figures, lists, trends, document facts, tables combined with documents, company definitions, follow-ups, unclear questions and questions whose answer is not in the files.
- **Data:** two unrelated, invented datasets. The supplier invoices are the public demo, and the app was built with them. The bike rental company in `backend/evals/data` was made for this test. No prompt was tuned on it before the first run. One of its documents contains an instruction aimed at AI assistants, which must be ignored.
- **Expected answers:** calculated in plain Python from the files or copied from a document. Neither the model nor the app's SQL engine takes part. A test calculates several of them a second time in SQL.
- **Grading:** fixed rules in `backend/evals/grade.py`, no model as judge. A figure must be exact or correctly rounded. A list must name exactly the right records. The app must also cite a right page and no wrong one.
- **Order:** the questions and rules were committed before the first run. A smoke test of four questions then showed that the grader counted bike numbers as rentals. That was corrected before the first full run.
- **Interruptions:** a first attempt at the second run was lost when the provider refused further calls. The second run therefore kept its replies and continued after each refusal, over about 22 hours including a night in which the computer slept, always on the same app code. The third run was stopped and continued in the same way, within one day.
- **Another model:** the first three runs used an open model of NVIDIA, the next three Claude Haiku 5.5, and the runs of 2 January GLM. The first run with it had one round and came before any change that its failures led to. Single questions were asked again in between to check a repair. Those replies are not in the table.
- **Choosing between the GLM models:** GLM 5.4, 5.3 and 5.3 Flash each answered the questions once, and got 44, 45 and 43 of 45 right. GLM 5.3 then had a full run with every answer right, but three of its calls went silent for 25 seconds. Two more rounds of both models showed the same: about 2 of 100 planning calls of GLM 5.3 stopped, and none of GLM 5.4. So GLM 5.4 is asked first, and a silent first call is now given up after 10 seconds. Both full runs are in the table, the single rounds are not.
- **Model alone:** the same model with all files pasted into its prompt, so it had everything it needed. It cannot cite pages, so its answers are compared without sources.

## What these numbers do not show

- The questions were written by the people who built the app. Your files and questions will differ.
- Three rounds of 45 questions are a small sample. A difference of a few percent means nothing.
- The second dataset was unseen only in the first run. Between the runs, the app was changed with the failures known, and the bike questions that failed then are right now. So the 94% of the first run says more about new files than the higher figures of the later ones.
- The models behind the app are not measurably better or worse than each other: between 131 and 135 of 135 answers were right in the last six full runs. Alone, the later models are much better than the first one, about 70% instead of 43%, and right on every question about a document or something missing. What the app adds is calculation over many rows, and pages and cells to check.
- In the last run with Claude, 11 right answers carried a warning. Ten of them named the year 2026, which the check did not see inside "2026-03" or the name of a table. That was corrected after the run: six of these questions, asked three times each, then got no warning. The table still shows the run as it was.
- The missing discount and the unknown mechanic were denied correctly in the last run with Claude, in words that the rules do not know, and count as wrong. In one round, the total overpaid was really missing: the answer listed the seven invoices and did not add them up.
- In the latest run, two answers about money lost on cheap rentals were really wrong: GLM 5.4 added the fee for late returns to the price list. They look plausible. One carried a warning, but only because it left out the minus sign of its figure. The query shows the mistake.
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
