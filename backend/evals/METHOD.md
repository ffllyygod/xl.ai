## Method

- **Questions:** 45, in `backend/evals/cases.py`. They cover figures, lists, trends, document facts, tables combined with documents, company definitions, follow-ups, unclear questions and questions whose answer is not in the files.
- **Data:** two unrelated, invented datasets. The supplier invoices are the public demo, and the app was built with them. The bike rental company in `backend/evals/data` was made for this test. No prompt was tuned on it before the first run. One of its documents contains an instruction aimed at AI assistants, which must be ignored.
- **Expected answers:** calculated in plain Python from the files or copied from a document. Neither the model nor the app's SQL engine takes part. A test calculates several of them a second time in SQL.
- **Grading:** fixed rules in `backend/evals/grade.py`, no model as judge. A figure must be exact or correctly rounded. A list must name exactly the right records. The app must also cite a right page and no wrong one.
- **Order:** the questions and rules were committed before the first run. A smoke test of four questions then showed that the grader counted bike numbers as rentals. That was corrected before the first full run.
- **Interruptions:** the first attempt at a second run, after changes to the app, ended when the provider refused further calls. Its replies were not saved, so that run has to start from the beginning. A run now keeps its replies and continues later, on the same app code only.
- **Model alone:** the same model with all files pasted into its prompt, so it had everything it needed. It cannot cite pages, so its answers are compared without sources.

## What these numbers do not show

- The questions were written by the people who built the app. Your files and questions will differ.
- Three rounds of 45 questions are a small sample. A difference of a few percent means nothing.
- The second dataset was unseen only in the first run. Later changes were made with its failures known. A change counts as measured only when a run on this page is newer than it.
- The questions miss errors too. While recording an example for the home page, the app took "more than 10 days late" from a policy as the meaning of "paid late" and did not say so. No question here covers that. The rule was corrected after the first run.
- Both datasets are clean and small. Scanned documents, large workbooks and messy exports are not measured.

## Run it again

Needs a model key in `.env.local` and a local Postgres. From `backend/`:

```bash
uv run --env-file ../.env.local python -m evals.run --rounds 3 --alone
uv run python -m evals.report evals/results/FIRST.json evals/results/LATER.json
```
