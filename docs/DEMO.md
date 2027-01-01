# Demo script

About five minutes on <https://xl-ai.vercel.app>. No login is needed for steps 1 to 5. All data is invented.

**The story:** a manufacturer gets invoices from six suppliers. Prices are agreed in contracts, which are PDFs. Nobody compares the two, because that means opening every contract.

1. **Open the demo and ask "Which invoices were billed above the contract rate?"**
   The price is in a PDF and the charge is in a table. The answer names 7 invoices. Click a page number to see the contract page.
2. **Open the Result tab and show the query.**
   The model wrote the query, and the database calculated. Contract prices in the query were compared with the pages before it ran.
3. **Ask "How much did we overpay in total?"**
   EUR 2,825.18. The follow-up needs no explanation of what "overpay" refers to.
4. **Ask "Which supplier is the best?"**
   It should ask what you mean, since cheapest and most punctual are different suppliers. Reply "lowest total spend".
5. **Ask "How many employees do we have?"**
   It says that the files do not contain this. Then open "Sent to the model" to show exactly what left the system.
6. **Sign in and upload a workbook with one sheet per month.** Use an invented one.
   Ask for a total over the year, save the answer as a report, upload a changed file under the same name and run the report again.

7. **Connect a Postgres database under "Your data".** Use one with invented data and a login that can only read.
   Tick two tables, ask a question, change a row in the database and ask again. The answer follows. Then choose a single table under "Answer from" and show that the others are not used.

## Questions people ask

- **How often is it right?** See the [measured results](EVALS.md), including what went wrong.
- **Can it be wrong without a warning?** Yes. The check finds invented figures, not a query that misread the question. That is why the query is shown.
- **Can we use our real data?** Not yet. This runs on development accounts. The [architecture page](ARCHITECTURE.md) lists what a pilot needs.
- **Can it change our database?** No. It runs a few fixed queries in a read-only transaction. SQL written by the model never reaches your database.
- **Which model is it?** Claude Haiku 5.5, and Claude Sonnet 5.6 if the first attempt fails, through Vercel AI Gateway. Both are settings, so they can be replaced.

If the model provider is slow, ask again. The demo allows 6 questions a minute per visitor.
