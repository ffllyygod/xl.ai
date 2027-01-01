# Architecture

One Vercel project with two services: a React client (Vite) and a FastAPI backend that owns `/api`. Neon Postgres holds everything that must survive a restart. Clerk handles login. The language model is Claude through Vercel AI Gateway. Environment variables can choose any other OpenAI-compatible provider.

```mermaid
flowchart LR
  browser[React client] -- question, session token --> api[FastAPI]
  api -- progress, rows, words --> browser
  api --> graph[LangGraph]
  graph -- column names, pages, result rows --> model[Language model]
  graph -- checked SELECT --> duck[(DuckDB, one per question)]
  graph -- searches, saved state --> pg[(Neon Postgres)]
  api -- verifies token --> clerk[Clerk public keys]
```

## One question

```mermaid
flowchart TD
  start((question)) --> plan
  start -- saved report --> search
  plan -- needs a document --> search[search pages]
  search --> plan
  search -- saved report --> run
  plan -- unclear --> clarify[ask the user and wait]
  clarify --> plan
  plan -- query --> run[check and run SQL]
  run -- failed, at most twice --> plan
  run --> answer[write the answer]
  plan -- pages are enough --> answer
  answer --> verify[check figures and citations]
  verify -- problem, once --> answer
  verify --> done((finish))
  plan -- not in the files --> reply[say what is missing]
```

The graph is in `backend/xlai/graph.py`. The model is called in two places only, `plan` and `answer`. All other steps are plain code.

## Why it is built this way

| Decision | Reason | Cost |
|---|---|---|
| The model writes SQL and never calculates | A sum over all rows must be exact and repeatable. [Measured](EVALS.md) against the same model without the app. | Questions that SQL cannot express are refused |
| Code checks the answer, not a second model | A lookup is cheap, repeatable and cannot be talked into agreeing | It finds invented figures, not a query that asked the wrong thing. So the query is always shown |
| Document values are copied into the query | One query joins contract prices to all invoices, and code can trace each copied value to its page | Works for prices, limits and rates, not for long passages |
| A new DuckDB for every question | It holds one workspace's tables only, so a query cannot reach other data | Tables load again each time, limited by the 4 MB per file |
| A customer's database is read into DuckDB for each question, not queried by the model | No SQL from the model or a stranger ever reaches a live system. Joins with files, the guard and the checks work the same for both | Rows travel for every question: whole tables up to 100,000 rows, and only the needed columns and days of larger ones. A comparison over 3 million rows took 12 to 20 seconds |
| Postgres for files, search, limits and paused questions | One system to back up and to delete from. A reply can reach any server instance | Search matches words, not meaning |
| Checked answers are saved and shown again | Many people ask the same questions. A repeat costs no model call and works while the provider is down | Only the first question of a conversation, and a private answer only inside its workspace. Any change to files, definitions, prompts or model starts over, and so does any write to a connected database server, even to another table |
| Every question leaves a record of times, tokens and outcome | Slow steps and failures are visible, in each answer and on [one page](https://xl-ai.vercel.app/system) | No question or answer is stored in it, so a bad answer cannot be looked up later |
| AI assistants connect through MCP, with a key for each | People already work in Claude and similar programs. They get the same guarded queries, checked answers and limits as the website | Read only. A key opens one workspace, lasts 90 days and is stored as a hash, so a lost key cannot be shown again |
| Measures of shares are calculated by code, not by SQL from the model | RSI or a crossing of averages takes long SQL that is easy to get subtly wrong. One tested query gives the same result in DuckDB and in Postgres | Only measures that are built in. A new one is a line of code and a test |
| Rules for one kind of data are sent only when such a table is there | Share prices need their own words and traps. Other questions stay short and unaffected | The kind is recognised by column names, so unusual names are missed |
| Vercel's request token is the key for the model | No key is stored, so none can leak or expire unnoticed | Outside Vercel a key or a pulled token is needed |
| Reports store the query, not the answer | Next month's run uses the same method | A changed contract price means planning again, which the check detects |

## Trust boundaries

- **Who is asking:** the workspace comes from the verified token. The browser never names it.
- **What the model wrote:** `guard.py` accepts one read-only `SELECT` over known tables and functions. DuckDB runs with file and network access off, and with limits on memory and time.
- **What a stranger wrote:** an assistant may send its own SQL. It passes the same check, then runs in a separate process with hard limits on memory and time. That process gets none of the server's settings, so it knows no secrets.
- **Which server we talk to:** an address given by a customer could point into our own network. The name is resolved once, private addresses are refused, and the connection uses exactly the address that was checked. Only the host, port, user, password and database name are taken from what was typed, and all of them except the port are required, so the driver cannot fill a gap from the server's own settings. Whatever answers there may be hostile, so the reading happens in a process of its own with a hard memory limit and none of the server's settings.
- **The customer's password:** encrypted for one workspace, with a key that is not in the database. It is never sent back, logged or shown to the model.
- **What files say:** text in files is data. The model has no tool that could change or send anything. One eval document contains an instruction to the assistant, to test that it is ignored.
- **What leaves the system:** column names, small category lists, up to 50 result rows and the pages found. Each answer shows the exact messages.

## Before real company data

- A data agreement for the model. Requests ask the gateway for providers that keep nothing and do not train, which is a promise of those providers, not a contract with your company.
- An operating system sandbox around DuckDB. Its settings reduce risk but are not a full sandbox.
- A production Clerk instance on an own domain.
- A fixed outgoing address, so that companies can allow xl.ai through their firewall, and a way to add their own certificate.
- A separate database for previews. Previews and production share one today.
