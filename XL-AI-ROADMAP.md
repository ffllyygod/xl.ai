# Insipredict · General-purpose AI data analyst

A user brings their own data, asks a question in ordinary language and can inspect the evidence behind the answer. No required business sector, column names, currency or reporting interval. Ask before choosing a customer segment, prioritizing a file family or adding a specialized workflow.

## Delivery order

1. **Local startup.** Reproduce the React build and show which services are available. Keep local preview separate from production authentication. Never silently send user files to a model provider.
2. **Source inspection.** Confirm format priorities with the user. Detect schema, types, missing data and parsing errors for tables. Preserve page or section references for documents. Test unrelated schemas and malformed files.
3. **Grounded Q&A.** Let a model choose from typed operations. Run calculations against complete data, retrieve text with citations and ask for clarification when evidence is insufficient. Verify totals and page references on held-out examples.
4. **Reusable workspace.** Connect multiple sources, inspect queries, edit mappings, save and replay analyses. Checkpoint long tasks only when they need recovery. Test changing schemas and cancellation.
5. **SaaS release gates.** Enforce tenant isolation, upload limits, retention, deletion, read-only database permissions, secret management, quotas and recovery. Verify with two independent accounts before hosting real data.

Measure time to first correct answer, citation accuracy, failed uploads, repeat use and cost per question. Record observed metrics before claiming impact. Keep legacy build debt visible in [the journal](docs/LEARNING.md).
