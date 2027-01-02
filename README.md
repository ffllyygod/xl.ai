# xl.ai

Ask questions across your tables and documents, and check where every answer comes from.

**[Open the live demo](https://xl-ai.vercel.app)**, no login needed. All its companies and figures are invented.

![A question about supplier invoices. The answer names seven invoices billed above their contract price. One figure is selected, and its cell is marked in the sheet beside the answer.](docs/demo.png)

The contract prices are in PDFs and the charges are in a spreadsheet. xl.ai reads the prices, compares them with every invoice, and links each figure to its cell and each claim to its page.

## What it does

- **Combines files.** One question can use several tables, contracts and policies.
- **Reads your Postgres database.** Connect it once, choose tables, and every question reads them as they are at that moment. It never writes to them.
- **Uses only the sources you pick.** Choose files and tables next to the question box.
- **Calculates with a database.** The model writes a query and DuckDB runs it over every row. The model never does the arithmetic.
- **Checks its own answers.** Code looks up every figure and page number in the sources. A figure that is in none of them gets a warning.
- **Asks when a question is unclear.** "Which supplier is the best?" gets a question back, not a guess.
- **Says when the files do not contain the answer.**
- **Works inside AI assistants.** Claude and others can [query it through MCP](#use-it-from-an-ai-assistant).
- **Shows its work.** Every answer lists the exact text that the model received, the query with the columns it read, and the time, tokens and price of each step. [Live numbers](https://xl-ai.vercel.app/system) cover all demo questions.
- **Keeps company knowledge.** Signed-in teams add their own files, define their terms and save questions as reports.

In the latest full test, 98% of 135 answers were right, and 95% also cited the right pages. The same model without the app got 73%, and 55% on questions about tables. [Every failure is listed](docs/EVALS.md).

## Engineering in short

| Topic | What is in place | Where |
|---|---|---|
| Agent design | A fixed LangGraph flow with counted loops, a pause to ask the user, and state in Postgres | [`graph.py`](backend/xlai/graph.py) |
| Evaluation | 45 questions with answers calculated outside the app, graded by fixed rules, compared with the model alone | [Results](docs/EVALS.md) |
| Safety | SQL is parsed, checked and rebuilt. Queries sent by assistants run in a separate process with hard limits and no secrets | [`guard.py`](backend/xlai/guard.py), [`apart.py`](backend/xlai/apart.py) |
| Tracing | Time, tokens and failures of every step, without storing the question or the answer | [`trace.py`](backend/xlai/trace.py), [live page](https://xl-ai.vercel.app/system) |
| Failing well | A deadline and a second attempt for each model call, then rows without a summary, exact totals or a saved demo answer | [`llm.py`](backend/xlai/llm.py), [`saved.py`](backend/xlai/saved.py) |
| Load | One process finished 100 questions at the same time and added about 2 s, with a simulated model and a local database | [System design](docs/SYSTEM-DESIGN.md) |
| Customer databases | The login is encrypted for one workspace. Only fixed queries run there, in a read-only transaction, over a checked public address | [`databases.py`](backend/xlai/databases.py) |
| Separation | The workspace comes from a verified token or key. Tests try to cross from one account to another | [`store.py`](backend/xlai/store.py) |

**Not ready for company data yet.** It runs on development accounts, for invented or public files only. The [architecture page](docs/ARCHITECTURE.md) lists what a pilot needs.

## Find your way around

| To | Go to |
|---|---|
| See it in five minutes | [Demo script](docs/DEMO.md) |
| Know how often it is right | [Measured results](docs/EVALS.md) |
| See what limits it and how it would grow | [System design](docs/SYSTEM-DESIGN.md) |
| Understand the design and its costs | [Architecture](docs/ARCHITECTURE.md) |
| Read the original plan | [Design](docs/superpowers/specs/2026-12-29-data-document-analyst-design.md) |

| Folder | Contents |
|---|---|
| `backend/xlai` | FastAPI app, LangGraph flow, SQL guard, answer check, storage |
| `backend/evals` | Test questions, grading rules, saved replies |
| `client/src` | React app: home page, demo and workspace |

Built with FastAPI, LangGraph, DuckDB, Postgres, React and Clerk. Runs as one Vercel project.

## How an answer is made

1. The model sees column names, types and document names, not whole files. If a contract or policy matters, Postgres full-text search returns the matching pages.
2. The model writes one SQL query. Values from a document are copied into it, and code rejects the query if a copied value is on none of those pages.
3. `backend/xlai/guard.py` accepts a single read-only `SELECT` over known tables and functions. DuckDB runs it in a throwaway database with file and network access switched off.
4. The model describes at most 50 result rows. It may cite only pages whose values the query used.
5. `backend/xlai/verify.py` looks up every figure and citation of the answer in the rows and pages. A problem gets one correction, then a visible warning.

If the question is unclear, the graph pauses, asks once, and continues from the reply, on any server instance. A failed query returns to the model twice at most. If the model is unavailable, simple column questions are calculated directly.

## Use it from an AI assistant

xl.ai is also a [Model Context Protocol](https://modelcontextprotocol.io) server. The demo needs no key:

```bash
claude mcp add --transport http xl-ai https://xl-ai.vercel.app/api/mcp
```

| Tool | What it does |
|---|---|
| `list_sources` | Lists tables, columns, documents and defined terms |
| `ask` | Answers a question with its query, rows, cited pages and warnings. Can ask back |
| `run_sql` | Runs one read-only `SELECT`, returns at most 100 rows |
| `search_documents` | Finds passages with file and page |

For your own files, create a key in the workspace under "Connect an assistant". A key opens one workspace, can only read, lasts 90 days and is stored as a hash. Only admins can create or remove keys.

## Private workspaces

Sign in at `/workspace` and add CSV, TSV, XLSX, PDF, TXT or MD files: 4 MB each, 20 files and 12 MB in total. Members of a Clerk organization share one workspace. Everyone else has their own.

- **Databases:** an admin connects up to 3 Postgres databases and chooses up to 20 tables of each. Tables can be large: with 3.26 million rows, one question reads only what it needs. See [below](#connect-a-postgres-database).
- **Look through a table:** pick a day or a period, search, sort, group by name, day, month or year, open a group, and draw it. This works on all rows and needs no model. `backend/xlai/explore.py` turns a view into SQL for Postgres, or for DuckDB if the table came from a file.
- **Sources:** "Answer from" next to the question box limits a question to some files and tables. The server applies it to tables and document search, and the answer says what it was limited to. Another choice starts a conversation of its own, so earlier answers cannot bring in what was left out.
- **Workbooks:** up to 60 visible sheets. Column names may sit below a title. Sheets with the same columns, such as one per month, are combined into one table with a `sheet_name` column. A sheet that cannot be read is skipped, and the upload says why.
- **Definitions:** a term and its meaning, such as "net revenue: revenue minus refunds". The model is told to use it whenever a question contains the term, and its numbers count as given in the check of the answer.
- **Reports:** a saved question with its query, never its rows. A run skips the planning, reads the current files and describes the new result. The question is planned again if the query no longer fits, a document value has changed, or a definition it used has changed.
- **Charts:** drawn from the result rows by plain code in `client/src/lib/chart.js`. A result that was cut off is never drawn.
- **Sent to the model:** every answer shows the exact messages that the language model received.
- **Login:** `backend/xlai/auth.py` verifies Clerk's session token with Clerk's public keys on every request. The backend does not need the secret key.
- **Isolation:** the workspace comes from the token, never from the request. All storage goes through `backend/xlai/store.py`, where every method takes a workspace. A test signs in two accounts and tries to reach one from the other on every route.
- **Deletion:** removing a file deletes its rows, its pages, the reports that use it and all conversations of the workspace, because conversations quote them. Replacing a file keeps the reports. Workspaces unused for 30 days become eligible for automatic deletion, or after 180 days if a database is connected.
- **Limits:** counted in Postgres, so they hold across server instances. The numbers are at the top of `backend/xlai/limits.py`.

- **Model:** GLM 5.4 through [Vercel AI Gateway](https://vercel.com/docs/ai-gateway), with GLM 5.3 for the second attempt. Both have open weights, and Vercel's [Token Pass](https://vercel.com/docs/ai-gateway/token-pass) pays for them at a fixed monthly price. Any other model of the gateway is one setting away. Every request asks for providers that [do not keep](https://vercel.com/docs/ai-gateway/security-and-compliance/zdr) the text and [do not train](https://vercel.com/docs/ai-gateway/security-and-compliance/disallow-prompt-training) on it. On Vercel no key is stored: the token that Vercel adds to each request is the key.

**Use invented or public data only.** This is a demo on development accounts. The [architecture page](docs/ARCHITECTURE.md#before-real-company-data) lists what has to come before real company data.

### Daily stock hunt

`/stocks` is a page for daily share prices from Indian exchanges (NSE and BSE). There are two ways to use it:

- **Shared:** set `STOCKS_WORKSPACE` to the ID of one workspace (shown at the end of “Your data”). Then everybody can ask about the daily prices in its connected databases at `/stocks`, without an account. Only tables with daily share prices are shared, never the files, other tables, definitions, conversations or the address. Everybody shares the saved answers, so a repeated question costs nothing until new prices arrive. That is seen by the newest day, its number of rows and the size of the table, because some hosts write to the database by themselves. After correcting older days, press “Sync now”. Each visitor may ask 100 questions a day, all together 200.
- **Your own:** sign in, connect the database that has them or add a file of the exchange, and open `/workspace/stocks`. Nobody else sees it.

How it works:

- **Which table:** it is recognised by its columns: symbol, date, high, low and close. With several, the one with the newest prices is used. Hourly prices, futures and options are left out.
- **Measures in code, not by the model:** `stock_signals` has one row for each share with up to 35 measures, such as the change of the day, RSI, averages of 20, 50 and 200 days, breakouts, volume against the usual, 52-week high and growth per year. `backend/xlai/market.py` calculates them in DuckDB, or inside your Postgres for a large table. Tests compare them with a calculation by hand.
- **Rules of the market:** the model gets them only when such a table is there: bonds and funds (ETFs, recognised by their ISIN or the list of the NSE) are not stocks, a 52-week high needs a year of prices, days are compared with the adjusted close if the table has one (such as `adj_close`), turnover is shown in crore, "today" is the newest trading day, and a split is named as a possible reason for a large fall.
- **Grows with the history:** the suggested questions are those that the prices can answer. A month allows breakouts and RSI, a year the 52-week high, three years the growth per year. What needs more history is refused, not guessed.
- **No needless questions:** "best stocks" or "recommend 10 shares" is answered with a ranking by past price change, over the period that was named or else the last 12 months, and the answer says so. Code decides this, because a rule in the prompt was not followed reliably.
- **No advice:** such a ranking says that it is past performance. What will rise, or whether to buy one certain share, is refused.

### Connect a Postgres database

Paste the address, or enter host, user and password one by one, then tick the tables. No copy of the rows is kept except a preview of 50 per table. What a question reads is deleted when it is answered.

- **What runs in your database:** queries that this program puts together itself, to list tables, read them and show them. SQL written by the model never reaches it. That SQL runs in DuckDB on the rows that were read, behind the same guard as for files.
- **Large tables:** up to 100,000 rows are read completely. From a larger table the model sees the columns, the range of its dates and a sample. Its query is then taken apart to find the columns, days and names it uses, and only those are read, up to 5 million rows or 200 MB (`backend/xlai/large.py`). Every value is checked against the type that the sample suggested. If one does not fit, the query is planned again.
- **Data transfer:** hosts count what leaves the database. In a test with 3.26 million rows, a question about one company read less than 0.1 MB, one month 1.7 MB, and a comparison of all companies over five years 93 MB. Neon's free plan includes 5 GB a month.
- **Sync now:** questions always read the tables live, so new rows count at once. The button renews what the page shows, such as row counts, previews and new columns, and says up to which day each table goes. Conversations stay.
- **Read-only:** every connection opens a read-only transaction. A login that could write gets a warning, and the page shows the commands that create one that can only read.
- **The login** is encrypted with AES-256-GCM. The key is in the server's settings, not in the database, and it opens a login only for the workspace that saved it. It is never shown again.
- **The connection** needs TLS and a public address. Private networks are refused. If a server cannot prove its name with a public certificate, an admin has to decide before the password is sent.
- **Imported CSV files:** text columns that hold only numbers or dates such as `01-Dec-2026` are read as numbers and dates, spaces around names and values are dropped, and a day stored as midnight in India stays that day.
- **Not possible yet:** questions that need more than 5 million rows at once, databases behind a firewall that allows only fixed addresses, and databases other than Postgres.

A server offers this once `CONNECTIONS_KEY` is set. Losing the key means that every database has to be connected again.

## What to know

**What the check does not prove.** It finds invented or miscopied figures. It cannot tell whether the query asked the right thing, so the query is always shown. In the latest eval run 7 of 135 answers were wrong or cited a wrong page, and only one of them carried a warning.

**How often it is right.** 45 questions over two invented companies, asked three times each: 98% right answers, and 95% when the cited pages must be right too. The same model with all files pasted into its prompt got 73%. The first run, with another model and before any changes that its failures led to, got 95% and 93%, and that model alone 43%. The [results](docs/EVALS.md) list every failure and what the numbers do not show.

**Known limits.** Document search matches words, not meaning. That is enough for a few short documents, and vector search has to prove itself on a larger set first. Queries written by the model run inside the server in a locked DuckDB, which is not a full sandbox, so they need one before real company data.

## Run locally

Needs [uv](https://docs.astral.sh/uv/) and Node 24. Copy `.env.example` to `.env.local`. It says how to reach a model.

Documents and conversations that survive a restart need Postgres. Without `DATABASE_URL`, only table questions work.

```bash
docker run -d --name xlai-pg -e POSTGRES_PASSWORD=dev -p 127.0.0.1:5544:5432 postgres:17-alpine
export DATABASE_URL=postgresql://postgres:dev@127.0.0.1:5544/postgres
cd backend && uv run python -m xlai.migrate
```

```bash
cd backend && uv run --env-file ../.env.local uvicorn main:app --port 8000
cd client && npm ci && npm run dev
```

Accounts also need `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` in `.env.local`, for both the backend and the client. Open the address Vite prints. Check a new key or model with `uv run --env-file ../.env.local python scripts/check_model.py` from `backend/`.

## Test

```bash
cd backend && uv run python -m unittest discover -s tests
cd client && npm test && npm run lint && npm run build
```

To see how many questions one server process can take, with a stand-in for the model:

```bash
cd backend && TEST_DATABASE_URL=postgresql://postgres:dev@127.0.0.1:5544/postgres uv run python -m scripts.load
```

No test calls a model provider. Set `TEST_DATABASE_URL` to include the Postgres tests, as CI does.

The evals do call the provider, 270 questions in a full run. They need a model and a local Postgres:

```bash
cd backend && uv run --env-file ../.env.local python -m evals.run --rounds 3 --alone --every 1.5
```

If the provider refuses calls halfway, the run stops and `--resume FILE` continues it.

## Earlier version

The original Flask app is kept at the tag [`archive/legacy-flask`](https://github.com/ffllyygod/xl.ai/tree/archive/legacy-flask).
