# xl.ai: data + document analyst

## Context

xl.ai was an "ask your spreadsheet or database" app. Goal now: a standout gen AI project that is useful to companies, deployed on Vercel, using NVIDIA-hosted models, with frequent git commits.

**Where the repo is today**

| Part | State |
|---|---|
| Legacy Flask app (~39k lines of Python, committed as `30ff12f`) | Uploads, SQL connectors, dashboards, PDF reports. Never verified end to end. Built on the Assistants API, shut down Aug 26, 2026. Runs model-written Python inside the server and unguarded SQL. |
| "xl.ai" base (Dec 22, **uncommitted**) | New landing page (`client/src/Home.jsx`, `Terrain.jsx`), exact column math (`backend/analysis.py`), local login. 11 Python and 3 client tests pass. No LLM running. |
| Missing | LLM answers, Excel, PDF, charts, saved work, hosted login, deployment, evals |

**Decisions you made:** data + document analyst; showcase that is ready for a pilot; archive then remove legacy; FastAPI + LangGraph with the existing React app; open demo plus Clerk login.

**Hard constraint:** NVIDIA's trial terms forbid production use and confidential, personal or financial data, and NVIDIA may use inputs to improve its products. So the public release is a demo on synthetic data, uploads carry a clear notice, and the LLM provider is set by environment variables. A real company pilot needs a paid provider first.

## What we are building

Ask one question across tables and documents, and get an answer you can check.

Demo story (synthetic data): supplier invoices in a CSV, supplier contracts and a purchasing policy as PDFs. *"Which invoices were billed above the contract rate?"* The rate is in a PDF, the charge is in the table. The product stays general: no code may assume this schema, and tests also use an unrelated dataset.

```
┌ Sources ──────┬ Conversation ─────────────────┬ Evidence ───────────┐
│ invoices.csv  │ Which invoices are above the  │ SQL that ran        │
│ acme.pdf      │ contract rate?                │ Result rows         │
│ policy.pdf    │ ✓ Planned ✓ Read contracts    │ acme.pdf, page 4    │
│ + Add file    │ ✓ Ran SQL ✓ Checked numbers   │ What the model saw  │
│               │ Answer [1][2]  + chart        │                     │
└───────────────┴───────────────────────────────┴─────────────────────┘
```

What makes it more than a chat wrapper:
- **The model plans, the engine computes.** Numbers come from SQL over all rows.
- **Automatic checks.** Every number and citation in the answer must exist in the results or passages.
- **"What the model saw" panel.** Only the schema, capped result rows and retrieved passages are sent, never whole files.
- **Company definitions.** Saved terms such as "revenue = net of refunds" are applied to later questions.
- **Published evals.** The README shows measured accuracy only.

## Architecture

One Vercel project using Services (beta), configured in root `vercel.json`: `client/` (Vite, with SPA fallback) and `backend/` (FastAPI, owns `/api/*`).

**LangGraph flow** (`backend/graph/`)
```
load_context → plan ─┬→ write_sql → guard → run_sql ─(error: repair, max 2)─┐
                     ├→ retrieve passages ──────────────────────────────────┤
                     └→ clarify (interrupt: ask user, then resume)          │
        done ← chart ← verify ←──────────────── answer ←────────────────────┘
                         └(fail: one rewrite, then show the results with a warning)
```
A "both" question may need the passages before the SQL (contract rate → filter). The plan node sets the order.

| Concern | Choice |
|---|---|
| LLM | `backend/llm.py`: `ChatOpenAI` with `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`. Start with `nvidia/nemotron-3.5-super-vl-120b-a12b` (lists function calling, 262K context). Add a smaller routing model only if measurements justify it. |
| Embeddings | `nvidia/nemotron-3.5-embed-1b`. Confirm its dimension before creating the column. Store the model name with each chunk. |
| Tables | DuckDB, fresh in-memory connection per request, loaded with that workspace's tables only. Plain decimals load as `DECIMAL`, not float. |
| SQL safety | `sqlglot`: one `SELECT`, known tables only, function allowlist. DuckDB: external access off, configuration locked, memory, time and row caps. |
| Documents | PDF, TXT and MD text by page, chunked with page numbers. Hybrid search: Postgres full text + pgvector, exact scan per workspace. |
| Storage | Neon Postgres for accounts data, files, chunks, threads, runs and LangGraph checkpoints. Files stay in Postgres for v1 (4 MB cap), so deleting a source removes everything in one transaction. |
| Streaming | Server-sent events from `POST /api/ask`: `step`, `sql`, `rows`, `passages`, `token`, `needs_input`, `done`. Replaces Socket.IO. |
| Login | Clerk. Organizations act as workspaces. Backend verifies the JWT. Every data query goes through one module that requires `workspace_id`. |
| Limits | Per-user and global quotas in Postgres. When the model is rate-limited, fall back to exact calculations from `analysis.py`. Suggested demo questions can show a stored run, labelled as saved. |

**Reuse:** `backend/analysis.py` (strict CSV checks, `Decimal` math; drop its Ollama path), `tests/test_analysis.py` cases, look and composer from `client/src/Home.jsx` + `home.css` + `Terrain.jsx`, `recharts` (already installed), `.github/workflows/foundation.yml`.

## Phases

Each phase is its own branch: small commits pushed as work lands, then a PR merged once CI and the preview deployment pass. `main` deploys to production.

**0. Clean base**
- Commit the Dec 22 work, then tag that commit `archive/legacy-flask` and push the tag. Confirm the tag is on GitHub **before** deleting anything.
- Remove the legacy backend, root `step.py`, `Utilities.py`, Docker files, `client/src.zip`, and the unused legacy client components, hooks, sections and packages.
- The repo is public: ignore `.omc/`, `.omx/`, `.vercel/`; scan history for secrets; add `.env.example`. Add `.gitignore` exceptions for sample CSV/PDF files, which are currently ignored.
- Save this design to `docs/superpowers/specs/`; rewrite the README, roadmap and CI.

**1. First live answer (tables)**
- `scripts/check_model.py`: test tool calling, JSON output, latency and embedding size against your key. Results decide the final model.
- FastAPI app, DuckDB engine, SQL guard, graph for table questions, SSE, new workspace page.
- Deploy to Vercel early. *Exit: a sample question answered live on the public URL with SQL and rows shown.*

**2. Documents and combined questions**
- Neon schema and migrations, PDF ingestion, hybrid search, page citations, verify node, clarify interrupt with Postgres checkpoints.
- *Exit: the invoice vs contract question works and cites the right page.*

**3. Accounts and uploads**
- Clerk, workspaces, CSV/XLSX/PDF/TXT/MD upload, deletion, quotas, trial-data notice. Retire `local.py`, `local_accounts.py`, `local.html`.
- *Exit: two accounts cannot reach each other's data by any endpoint.*

**4. Company features and polish**
- Company definitions, charts, saved reports with rerun, "what the model saw" panel, mobile and accessibility pass, landing page copy matched to real features.

**5. Proof**
- `evals/`: about 40 questions over two unrelated datasets covering numbers, citations, combined questions, and questions that must be refused. Publish measured results, a demo script and an architecture page.

**Later (not in this release):** paid LLM provider for a pilot, read-only Postgres connector with SQL approval, larger uploads through Vercel Blob, OCR for scanned PDFs, scheduled reports, Slack.

## Your part

- **Accounts:** NVIDIA API key; accept Neon and Clerk from the Vercel Marketplace. Put keys in `.env.local` or run `! vercel env add`. Do not paste them in chat.
- **Code you write (5–10 lines each, I prepare the spot and explain trade-offs):** when to ask for clarification instead of guessing; what counts as a verified number (rounding, percentages); how to share the rate limit between demo visitors and signed-in users.

## Risks

| Risk | Handling |
|---|---|
| NVIDIA rate limit (reported ~40 requests/min, not confirmed by NVIDIA docs) | Few model calls per question, quotas, exact-math fallback, saved demo runs |
| Vercel Services is beta | Fallback: FastAPI serves the built client through `app.frontend()` |
| DuckDB settings are defense in depth, not a full sandbox | SQL guard + per-request data isolation now; OS-level sandbox before any pilot |
| Clerk production login may need a custom domain | Check in phase 3; use the development instance on `*.vercel.app` until then |
| Instructions hidden in files | Model has no tools with side effects; file text is marked untrusted; answers are verified |

## Verification

- **Every commit:** `python -m unittest discover -s tests`, client lint and build in CI. Model calls are faked, so CI needs no key.
- **Must-have tests:** `0.10 + 0.20 = 0.30` exactly; SQL guard rejects writes, multiple statements, file-reading functions and unknown tables; repair loop stops at 2; interrupt resumes in a new process; invented number or citation is caught; two-workspace isolation; malformed CSV and scanned PDF give clear errors.
- **Every phase:** open the preview URL in a real browser at 1440 and 390 px, run the exit scenario, check console and function logs.
- **Before calling it done:** run evals against the live model, then on production: open demo → ask the combined question → open the cited page → sign up → upload → ask → delete the source and confirm it is gone.

## Changes after approval

- **Phase 2, search:** full-text only. NVIDIA's `nemotron-3.5-embed-1b` and `-8b` answered "DEGRADED function cannot be invoked" and the older ones 404. No vector column was created, because its dimension is unknown. Add pgvector once a provider is available.
- **Phase 2, home page:** a 3D field of the demo invoices replaced the dot terrain, on request.
- **Phase 3, uploads:** the rows of a table are stored as CSV text and the original table file is not kept. PDFs and text files are kept for viewing.
- **Phase 3, deletion:** removing or replacing a file deletes all conversations of the workspace. Saved graph state quotes rows and pages and cannot be split by file.
- **Phase 3, teams:** Clerk organizations work as shared workspaces but are switched off in the Clerk project, so each account has a personal workspace for now.
- **Phase 4, workbooks:** the limit of 10 sheets was too low for real files and is now 60. Sheets with the same columns are combined, so a year of monthly sheets costs the model one table description.
- **Phase 4, reports:** a report stores the query and not the answer. Removing a file deletes the reports that use it, because a query can contain values copied from a document. Replacing it keeps them.
- **Phase 4, charts:** drawn without a chart library and without the model. The kind of chart follows from the columns.
- **Phase 5, evals:** 45 questions, each asked three times, also to the same model without the app. The provider's limit is lower than the reported 40 calls a minute at times, so a run can pause and continue.
- **Phase 5, home page:** rebuilt around working examples, on request. It replays recorded answers of the demo, so it works while the model provider does not.
