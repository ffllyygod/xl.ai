# Insipredict engineering journal

## Foundation and scope correction

Restored the Vite entry, removed duplicate React auth ownership and added startup checks. The initial production build succeeded. Full lint reported 92 errors and 17 warnings. The startup checks inspect source structure and cannot prove browser behavior.

I turned a sample calculation into an application requirement without confirming the product direction. Removed that implementation, its fixture and tests. The product must handle user-defined data and questions across domains.

**Interview question — How do you design a general analyst?** Keep parsing, schema discovery, execution and answer generation separate. A table operation should accept validated column references. A document answer should point to source passages. The model proposes an operation and explains verified results. It must disclose missing evidence.

**Exercise.** Try unrelated tables with different headers and a text document. Check that no step assumes a fixed schema. Explain why a five-row preview cannot support a claim about the entire dataset.

## Initial local hosting (superseded below)

The built React app is at http://127.0.0.1:5173/ and the separate inspection page at http://127.0.0.1:5173/local. The temporary user service is xl-ai-local. Stop with `systemctl --user stop xl-ai-local`. To run again with client/dist present, use `python3 -B -m backend.local` from the repository root. To rebuild, run `npm ci --ignore-scripts` and `npm run build` from client with adequate free space.

The loopback server serves static assets and inspects UTF-8 CSV, TSV, TXT and Markdown in memory up to 2 MiB. It has no database, authentication, chat or model. The original Flask backend requires separate configuration. Four preview tests and three client checks passed. Verified HTTP responses for the HTML, JavaScript, health endpoint and a CSV preview. No browser interaction test ran.

## Insipredict · Local accounts and file questions

Open http://127.0.0.1:5173/ for the current React app. The existing xl-ai-local user service runs the Python loopback backend. After a reboot, run `python3 -m backend.local` from the repository with client/dist built. Use the exact loopback address because POSTs check Origin. The older cloud client remains at /legacy and requires a different backend.

**How does it work?** Home.jsx holds the selected file in browser memory. Asking a question sends its contents to the loopback server. The API checks an HttpOnly session cookie before processing a question. SQLite stores account and session records under ~/.local/share/insipredict/accounts.sqlite3. Passwords use salted scrypt. This local setup does not verify email addresses or provide account recovery.

**Which answers are generated?** Explicit calculations use Decimal over the full table. Search returns up to five matching rows or lines. No model is running. The optional Ollama adapter uses INSIPREDICT_OLLAMA_MODEL and a local service on port 11434 for other questions on inputs up to 4,000 characters. That integration has not been verified against a live model.

**Why Canvas?** Terrain.jsx caches three projected point layers and redraws them during pointer motion. This avoids downloading an external scene. Reduced motion disables pointer effects. The main bundle remains large and route splitting is still needed.

**Evidence.** Chromium verified signup, duplicate rejection, login, session refresh, logout, sample average 21 and custom CSV sum 42. Reviewed 1440 and 390 px layouts. Eleven Python tests and three source checks passed. Changed client modules passed lint. Full legacy lint debt remains.

**Before hosting** add account recovery, email verification, TLS, abuse controls, resource budgets, tenant isolation checks and managed storage. The Python development HTTP server is loopback-only.
