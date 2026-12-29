# XL.ai renovation handoff

**Use main as the provisional starting point.** It contains the only inspectable full stack and passed two isolated checks. No evidence establishes which historical branch had the most working features. Keep the originals intact until a clean checkout can reproduce one complete user journey.

## What survived

Local HEAD and the sole branch advertised by origin match at `30ff12fd39c838eb9c1bbd7bfdb3ba7c30be5927`. No remote tags appeared. Of 168 tracked files, only `backend/utils/conversation_history.py` and `client/components.json` are empty.

All 263 files in the four XL.ai copies under `../project/` are empty, including Git metadata. The last column shows matching paths out of all files outside .git. Names indicate possible scope only.

| Folder | Empty files including Git | Clues | Shared paths |
|---|---:|---|---:|
| xl.ai | 18 | Prophet, XGB, data transforms | 3/13 |
| xl.ai_integration | 74 | Client, backend, connectors directory | 42/53 |
| xl.ai_prod | 85 | Full stack and sample spreadsheets | 53/64 |
| xl.ai_assistants | 86 | Assistant manager and database connector | 58/65 |

If backups surface, inspect assistants first for overlap and prod for a runnable deployment. Compare each with the same fixtures below. Path overlap cannot establish ancestry or functionality.

**Keep the checked-out client.** The ZIP integrity check passed. Comparing files under `src/`, the archive has 95 files and the checkout 111. Of 94 shared paths, 57 match byte-for-byte and 37 differ. Only `App_.jsx` is exclusive to the archive. The 17 checkout-only files include dashboard views and authentication components. The archive is a UI snapshot with no independent server.

`client/src.zip` SHA-256 `60c2bdbbe101a3728874d245327b0cf4519d85dfbf97d0ea364ca43274ea7270`

## How the product fits together

The intended workflow is to bring data into a visual workspace, ask questions in plain language and inspect the analysis. The recovered app centers on chat sessions. I found no React Flow implementation in the client. Treat a node canvas and general document ingestion as requirements to confirm.

1. **Bring in data.** React/Vite routes in `client/src/App.jsx` cover home, session chat and dashboards. MainContent posts to `/api/upload-files`. Nginx strips `/api/` before Flask receives it. The four upload handlers in `backend/app.py` accept CSV, XLSX and XLS. PDF appears as report output.
2. **Ask a question.** `client/src/hooks/useSocket.js` emits `send_message_with_session`. Flask-SocketIO dispatches session work to EnhancedStreamingAnalyzer in `backend/handlers/enhanced_analyzer.py`. Start there when tracing classification, assistant calls and reports. A similarly named module also exists at the backend root.
3. **Query a database.** DatabaseConnectionModal calls the connection API. The analyzer's _query_database delegates SQL to `backend/utils/database_connector.py`, which uses pandas and lists SQLite, PostgreSQL, MySQL and SQL Server drivers.
4. **Inspect results.** Client components cover data grids, charts, code and reports. Flask exposes history, dashboard visualization operations and PDF generation. These paths were traced in source only.

## Evidence and limits

- Python 3.12 compiled all 35 Python files. Invalid escape warnings appeared in both utils.py and utils(original).py.
- A temporary SQLite database with one sales table passed connection and schema checks. The connector returned **42** for `SELECT SUM(amount) FROM sales` on 12 and 30. An empty import placeholder replaced unavailable psycopg2 for this test only. No PostgreSQL or model calls ran.
- Separately, standardize_dataframe_response in `backend/utils/dataframe_utils.py` preserved both amounts in its JSON preview.
- Client build and lint could not start because Vite and ESLint were missing. The package defines no test or typecheck scripts. Even after dependency setup, Vite's default `client/index.html` is absent. The root ignore rule excludes HTML and main.jsx expects a root element.
- Upload, authentication, LLM answers, live SQL generation, streaming, persistence and export remain unverified. `client/bugs.txt` also records a processing indicator stuck after refresh.

## First renovation milestone

1. In a future working copy, restore the Vite entry and add a narrow ignore exception. Reproduce the locked client install, build and lint. Establish a reproducible backend environment and verify API and socket routing.
2. Use a CSV and a SQLite table with the same two sales amounts. Ask for total sales, require 42 from each, inspect generated SQL and verify the chart values. Refresh the session, reopen a saved dashboard and export a PDF. Test unsupported files, interrupted requests and isolation between two users.
3. Before connecting real data, enforce read-only database access, query limits and isolation for generated code. The connector passes SQL straight to pandas. Keep test credentials and fixtures separate from production.
4. Preserve the passing workflows as regression tests before upgrading dependencies. If the canvas is still central, prototype a source → question → result graph using the same tested operations.
