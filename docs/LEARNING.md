# xl.ai engineering journal

## Foundation and scope correction

Restored the Vite entry, removed duplicate React auth ownership and added startup checks. The initial production build succeeded. Full lint reported 92 errors and 17 warnings. The startup checks inspect source structure and cannot prove browser behavior.

I turned a sample calculation into an application requirement without confirming the product direction. Removed that implementation, its fixture and tests. The product must handle user-defined data and questions across domains.

**Interview question — How do you design a general analyst?** Keep parsing, schema discovery, execution and answer generation separate. A table operation should accept validated column references. A document answer should point to source passages. The model proposes an operation and explains verified results. It must disclose missing evidence.

**Exercise.** Try unrelated tables with different headers and a text document. Check that no step assumes a fixed schema. Explain why a five-row preview cannot support a claim about the entire dataset.

## Initial local hosting (superseded below)

The built React app is at http://127.0.0.1:5173/ and the separate inspection page at http://127.0.0.1:5173/local. The temporary user service is xl-ai-local. Stop with `systemctl --user stop xl-ai-local`. To run again with client/dist present, use `python3 -B -m backend.local` from the repository root. To rebuild, run `npm ci --ignore-scripts` and `npm run build` from client with adequate free space.

The loopback server serves static assets and inspects UTF-8 CSV, TSV, TXT and Markdown in memory up to 2 MiB. It has no database, authentication, chat or model. The original Flask backend requires separate configuration. Four preview tests and three client checks passed. Verified HTTP responses for the HTML, JavaScript, health endpoint and a CSV preview. No browser interaction test ran.

## xl.ai · Local accounts and file questions

Open http://127.0.0.1:5173/ for the current React app. The existing xl-ai-local user service runs the Python loopback backend. After a reboot, run `python3 -m backend.local` from the repository with client/dist built. Use the exact loopback address because POSTs check Origin. The older cloud client remains at /legacy and requires a different backend.

**How does it work?** Home.jsx holds the selected file in browser memory. Asking a question sends its contents to the loopback server. The API checks an HttpOnly session cookie before processing a question. SQLite stores account and session records under ~/.local/share/xl-ai/accounts.sqlite3. Passwords use salted scrypt. This local setup does not verify email addresses or provide account recovery.

**Which answers are generated?** Explicit calculations use Decimal over the full table. Search returns up to five matching rows or lines. No model is running. The optional Ollama adapter uses XLAI_OLLAMA_MODEL and a local service on port 11434 for other questions on inputs up to 4,000 characters. That integration has not been verified against a live model.

**Why Canvas?** Terrain.jsx caches three projected point layers and redraws them during pointer motion. This avoids downloading an external scene. Reduced motion disables pointer effects. The main bundle remains large and route splitting is still needed.

**Evidence.** Chromium verified signup, duplicate rejection, login, session refresh, logout, sample average 21 and custom CSV sum 42. Reviewed 1440 and 390 px layouts. Eleven Python tests and three source checks passed. Changed client modules passed lint. Full legacy lint debt remains.

**Before hosting** add account recovery, email verification, TLS, abuse controls, resource budgets, tenant isolation checks and managed storage. The Python development HTTP server is loopback-only.

## Clean base

The legacy Flask app was tagged `archive/legacy-flask`, checked on GitHub, then removed from main. It relied on the retired Assistants API and ran model-written Python inside the server process. The client went from 111 source files to the 7 the page really uses, and lint now passes for the whole client. The product is named xl.ai throughout. The local account database moved to ~/.local/share/xl-ai, so accounts from the earlier local edition need to be created again.

**Interview question: why delete working-looking code?** It could not run without a service that no longer exists, and nobody could tell which code was live. A verified tag keeps it recoverable without that cost.

## Documents and checked answers

**How does a combined question work?** Search returns contract pages. The model copies the rates into a `VALUES` list and joins it to the invoices, so the comparison still runs in SQL over every row. `verify.py` compares each copied number with the pages before the query may run.

**Why check with code and not with a second model?** A lookup is cheap, repeatable and cannot be talked into agreeing. In live tests it caught a total the model had added up itself. The number happened to be right, but no query had computed it, so the graph asked for a query that does.

**What did it miss?** Once the model applied a 5% tolerance from the policy that nobody had asked about, and listed 5 of 7 invoices. Every figure shown was real, so the check passed. A prompt rule fixed that case. Only evals can measure how often such cases happen.

**Why LangGraph here?** `interrupt()` stores the paused run in Postgres. The reply may reach another server instance and still continue. A test resumes with a separate graph and connection pool to prove it.

**Interview question: how do you stop wrong citations?** Do not ask the model which source it used. The query contains the values, so code traces each one to its page and offers only those pages for citing.

## Accounts and isolation

**How does the server know whose data to use?** Clerk signs a short-lived token. The server checks the signature, issuer, expiry and site, then takes the workspace from the token. The browser never says which workspace it wants, so there is nothing to tamper with.

**Why check the site when the signature is valid?** One Clerk instance can serve several sites. Without the check, a token issued for another site would work here. The allowed list comes from server settings, not from a request header, because a caller can write headers.

**Why does removing one file delete every conversation?** LangGraph saves its state after each turn, including the rows and pages behind an answer. A deleted file would live on in there. A test uploads a unique word, asks about it, removes the file and searches every table for that word.

**Interview question: why are limits in Postgres and not in memory?** Vercel runs several server instances. Each would count from zero and allow the full amount. One `INSERT ... ON CONFLICT DO UPDATE` counts for all of them without a race.

## Definitions and reports

**Why does a report skip the model for planning?** The same question can lead to a slightly different query on another day. A report that is compared month by month must not change its method, so the checked query is stored. The model only describes the new rows.

**What if a contract price changes after the report was saved?** The stored query contains the old price. On each run the pages are searched again and every copied value must be on one of them. The old price is not, so the query is rejected and planned again. No extra code was needed: the check that stops invented values also notices outdated ones.

**Why were sheets read four times?** The Excel library scans a sheet once to measure it and again to read it, and finding formulas without results needed a second pass over both. Now a pattern search in the raw XML finds the formulas. A workbook with 430,000 cells went from 15.6 to 6.6 seconds on a laptop.

**Interview question: a lost network and a bug looked the same. Why?** The client treated every `TypeError` as a lost connection, because that is what `fetch` throws. A `TypeError` from its own code got the same message. Now only errors raised by the network calls are marked as lost.

## Evals

**Why test the model without the app?** A score of 95% says little alone. The first model with every file pasted into its prompt got 43%, and 11 of 51 on table questions. The newer and better one got 71%, and 26 of 51. The difference is what the app adds: the database calculates, not the model. It gets smaller as models get better, which is a reason to measure again with each one.

**How do you grade without a second model?** Fixed rules. A figure must be exact or correctly rounded, a list must name exactly the right records, and an unclear question must be asked back. Expected values come from plain Python, not from the app's own SQL engine, so both cannot share a mistake.

**Did that find anything?** Yes, a real bug. DuckDB rounded a price of 1.25 to 1.3 when a query joined columns with different numbers of decimals. The answer check cannot notice that, because the rounded figure is in the rows it compares with. The separate calculation in the eval tests showed it.

**Interview question: what do you do when the eval shows failures?** Publish the first result, fix the cause and measure again. Do not loosen the grader, and do not drop the question. Ten answers were wrong and none carried a warning, which is the most useful line in the report.
