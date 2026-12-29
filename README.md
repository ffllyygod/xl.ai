# xl.ai

Ask questions across your tables and documents, and check where every answer comes from.

## Status

In active rebuild. The [design](docs/superpowers/specs/2026-12-29-data-document-analyst-design.md) lists the phases and what each must prove.

| Phase | State |
|---|---|
| 0. Clean base | Done |
| 1. Live answers over tables | Next |
| 2. Documents and combined questions | Planned |
| 3. Accounts and uploads | Planned |
| 4. Company definitions, charts, saved reports | Planned |
| 5. Published evals | Planned |

Today the app runs locally and answers with exact column calculations and keyword search. No language model is connected yet.

## Run locally

Needs Python 3.12+ and Node 24.

```bash
cd client && npm ci && npm run build && cd ..
python3 -m backend.local
```

Open http://127.0.0.1:5173/. Use that exact address, because the server checks the request origin.

## Test

```bash
python3 -m unittest discover -s tests
node tests/client.test.mjs
cd client && npm run lint && npm run build
```

## Earlier version

The original Flask app is kept at the tag [`archive/legacy-flask`](https://github.com/ffllyygod/xl.ai/tree/archive/legacy-flask).
