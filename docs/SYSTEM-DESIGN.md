# System design

How xl.ai answers a question, what limits it today, and what changes as it grows. [ARCHITECTURE.md](ARCHITECTURE.md) lists the
decisions with their costs. [EVALS.md](EVALS.md) shows how often it is right.

## What it has to do

| Need | Target |
|---|---|
| Answer questions that join tables with documents | Every figure and page can be opened and checked |
| Never present a figure that is in no source without a warning | Checked by code after every answer |
| Keep each company's data apart | One workspace per organization, enforced in the storage layer |
| Feel quick | First progress at once, first words within seconds |
| Survive a slow or absent model | Fall back in steps, never hang |

Not a goal today: files above 4 MB, scanned documents, questions over more than 5 million rows, writing data back.

## The parts

```mermaid
flowchart LR
    B[Browser<br>React] -->|question, events back| A
    M[AI assistant<br>MCP] -->|tool calls| A
    subgraph V[Vercel]
        A[FastAPI<br>limits, login, streaming] --> G[LangGraph<br>plan, search, query, write, check]
        G --> D[DuckDB<br>in memory, one per question]
    end
    A -->|public keys| C[Clerk<br>login]
    A --> P[(Postgres on Neon<br>files, passages, conversations,<br>limits, saved answers, records)]
    G --> P
    X[(Customer's Postgres<br>read-only)] -->|chosen tables, live| A
    G -->|column names, up to 50 rows,<br>matching passages| L[GLM through<br>Vercel AI Gateway]
```

The server keeps nothing between requests that it cannot rebuild. Any instance can answer any question, and a conversation can move
between instances, because its state is in Postgres.

## One question, step by step

1. **Limits.** Counters in Postgres hold across all instances. A visitor has a limit, and so has everyone together.
2. **Saved answer.** A question asked before is answered from the checked answer, without the model, as long as nothing it depends on has changed. For a
   connected Postgres one small query for the list of finished transactions shows whether anything was written since.
3. **Load.** Only the sources chosen for this question are used. Tables from a connected database are read now, in one read-only transaction.
   Everything goes into a new in-memory DuckDB, which is then locked: no files, no network, no settings.
4. **Plan (model).** It sees column names and document names, and picks one action: search, query, ask back, or decline.
5. **Search.** Postgres full-text search returns up to 10 passages per round, at most two rounds.
6. **Query.** The SQL is parsed, checked against a list of allowed functions and tables, and rebuilt from the parsed form. A value that
   the model copied from a document must really be there. A failed query goes back at most twice.
7. **Write (model).** It describes the result from at most 50 rows and the passages used.
8. **Check.** Code looks up every figure and page number. One that is missing sends the answer back once. After that it carries a warning.
9. **Record.** Times, tokens and outcome are stored without the question or the answer. [Live numbers](https://xl-ai.vercel.app/system)

Every step is sent to the browser as it happens, as server-sent events over a normal response.

## What one server can take

Measured with [`backend/scripts/load.py`](../backend/scripts/load.py): the real app over HTTP, with real Postgres, DuckDB and checks. The
model is a stand-in that waits 4 seconds per question. One process on a laptop with 8 cores, database on the same computer.

Demo tables (132 invoices):

| Questions at the same time | Finished | Half within | 95% within | Added by the server | Processor per question | Memory at most |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 4.2 s | 4.2 s | 0.15 s | 164 ms | 180 MB |
| 10 | 10 | 4.4 s | 4.4 s | 0.38 s | 113 ms | 270 MB |
| 25 | 25 | 4.6 s | 4.7 s | 0.63 s | 99 ms | 399 MB |
| 50 | 50 | 5.2 s | 5.6 s | 1.25 s | 109 ms | 607 MB |
| 100 | 100 | 6.1 s | 6.9 s | 2.15 s | 106 ms | 1012 MB |

20,000 invoices:

| Questions at the same time | Finished | Half within | 95% within | Added by the server | Processor per question | Memory at most |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 4.2 s | 4.2 s | 0.23 s | 218 ms | 200 MB |
| 10 | 10 | 5.5 s | 5.6 s | 1.50 s | 279 ms | 323 MB |
| 25 | 25 | 6.6 s | 6.9 s | 2.55 s | 232 ms | 489 MB |

What this says:

- A question is mostly waiting. The server needs about 0.1 s of processor time, the model needs seconds. One process can therefore hold
  many questions at once.
- Each open question holds about 8 MB, including a DuckDB of its own, so an engine is never shared between companies.
- Larger tables cost processor time on every question, because they are loaded each time.
- This is one burst per size, not a long run, and Neon is further away than a local database. Read the numbers as the shape of the
  limits, not as a promise for production.

## What runs out first

| Order | Limit | Today | Why it is first or not |
|---|---|---|---|
| 1 | Money for the model | 12 questions a minute and 600 a day for everyone, 200 of them for the demo | A question needs 2 to 6 calls and each one costs. The limits keep a stranger from spending it all |
| 2 | Database connections | 6 per instance | Reads are short, but many instances add up |
| 3 | Memory for tables | 12 MB of files per workspace, about 120 MB for tables read from databases, 300 MB for all questions of an instance together | Tables are loaded for every question |
| 4 | Processor | About 0.1 s per question | Only matters after the first three are solved |

So the first money goes to the model, not to more servers.

## How it grows

**Stage 1: one pilot company, tens of people.** The code stays as it is.
- A signed data agreement for the model. Requests already ask for no retention and no training. The address, key and model are settings.
- Clerk production keys, a separate database for previews, alerts on failures and on the slowest 5% from the run records.

**Stage 2: tens of companies, hundreds of questions a minute.**
- Higher limits at the gateway. It already moves a call to another provider of the same model, and each call has its own deadline and a second attempt with another model.
- Limits per company by plan, counted in Redis, because Postgres then handles a write for every limit of every question.
- The measures of a share table calculated once after each trading day instead of for each question. They are the same for everybody until the next day.
- Table files as Parquet in object storage, kept on the instance's disk by version. That removes loading CSV on every question.
- A smaller model for planning simple questions, only if the evaluation shows no loss.

**Stage 3: large files, thousands of companies.**
- Uploads go straight to object storage. A queue reads them in the background, because a large PDF does not fit in one request.
- Search by meaning next to search by words, for thousands of documents. For the 7 demo documents, words are enough. It has to win
  on a set of questions with known pages before it goes in.
- Large tables stay in the company's own database or warehouse. Today the columns and days that a query needs are copied for each question, up to 5 million rows. Beyond that the checked query itself has to run there. The SQL check stays, the dialect and the connection change.
- Every query runs in a sandbox of its own. SQL sent through MCP already gets a separate process with hard limits. Queries written by the model still
  run inside the server, in the locked engine.
- Database split by workspace. Every table already leads back to a workspace, and no query crosses two.

## What it costs

    cost per question = calls × (tokens read × price in + tokens written × price out)
                      + 0.1 s processor + a few small database writes

The model dominates. Three things keep it small: whole files are never sent, large schemas are cut to the columns that may matter, and
checked answers are used again. A fourth is the prompt cache of the provider: what is the same as in an earlier request costs much less. So the
rules come first, then the tables, and the question last, and a large table is described with the same sample every time. The gateway reports the
price of every call, so each answer shows what it really cost. With a [Token Pass](https://vercel.com/docs/ai-gateway/token-pass) that is only a
part of the list price, so the list price is shown next to it. Once the monthly allowance is used up, calls cost the list price. The average price and number of tokens are on the [live page](https://xl-ai.vercel.app/system).

## When something fails

| What fails | What happens | What the person sees |
|---|---|---|
| Model says nothing | Deadline per call, one more attempt, then stop | The rows without a summary, or an honest message |
| Provider refuses calls | Saved answers and simple exact totals still work | An answer, or examples that still work |
| Query is wrong | Error goes back to the model, at most twice | "I could not work this out" |
| Figure is in no source | Written again once | The answer with a warning |
| Instruction hidden in a file | The model can only read, its output is checked, no tool has side effects | At worst a wrong text with a warning |
| A connected database is down or slow | Stops within 30 seconds | What is wrong with which database. Questions about other sources still work |
| Postgres is down | The demo still answers questions about tables | No documents, no private workspace |
| Instance stops | State is in Postgres, saved when the question ends | The question has to be asked again |
| New version changes an answer | Saved answers belong to one version of code, files and model | Nothing |

## Choices I would defend

- **Generated SQL, not generated arithmetic.** A model that adds up 132 invoices is sometimes wrong and always confident. A database is not.
- **A fixed graph, not a free agent.** Five steps with counted loops give a known worst case for time and cost, and each step can be tested.
- **Checking in code, not with a second model.** It is free, takes milliseconds and gives the same verdict every time. It cannot judge
  whether the right question was answered. The evaluation measures that part.
- **One Postgres for everything.** Files, search, conversations, limits and records in one place mean that deleting a file really deletes it,
  in one transaction. The price is moving limits and files out later, in stage 2.
- **Streaming over a normal response, not WebSockets.** Answers only flow one way, and nothing has to stay connected between questions.
