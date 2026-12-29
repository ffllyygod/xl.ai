# xl.ai

Ask questions across your tables and documents, and check where every answer comes from.

## Status

In active rebuild. The [design](docs/superpowers/specs/2026-12-29-data-document-analyst-design.md) lists the phases and what each must prove.

| Phase | State |
|---|---|
| 0. Clean base | Done |
| 1. Live answers over tables | Done, [live demo](https://xl-ai.vercel.app) |
| 2. Documents and combined questions | Next |
| 3. Accounts and uploads | Planned |
| 4. Company definitions, charts, saved reports | Planned |
| 5. Published evals | Planned |

## How an answer is made

1. The model turns the question into one SQL query. It sees column names, types and short category lists, not whole files.
2. `backend/xlai/guard.py` accepts a single read-only `SELECT` over known tables and functions.
3. DuckDB runs it in a throwaway database with file and network access switched off.
4. The model describes at most 50 result rows. The page shows the query and rows, and links figures to their cells.

A failed query returns to the model twice at most. If the model is unavailable, simple column questions are calculated directly. The DuckDB settings reduce risk but are not a full sandbox, so an operating system sandbox is required before real company data.

## Run locally

Needs [uv](https://docs.astral.sh/uv/) and Node 24. Copy `.env.example` to `.env.local` and add a key to use a model.

```bash
cd backend && uv run --env-file ../.env.local uvicorn main:app --port 8000
cd client && npm ci && npm run dev
```

Open the address Vite prints. Check a new key or model with `uv run --env-file ../.env.local python scripts/check_model.py` from `backend/`.

## Test

```bash
cd backend && uv run python -m unittest discover -s tests
cd client && npm test && npm run lint && npm run build
```

No test calls a model provider.

## Earlier version

The original Flask app is kept at the tag [`archive/legacy-flask`](https://github.com/ffllyygod/xl.ai/tree/archive/legacy-flask).
