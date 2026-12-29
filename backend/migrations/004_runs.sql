-- How each question went: times, tokens and outcome. Never the question, the answer or anything from a file.
CREATE TABLE runs (
    id uuid PRIMARY KEY,
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL,
    mode text NOT NULL,
    saved boolean NOT NULL,
    warned boolean NOT NULL,
    seconds real NOT NULL,
    first_word real,
    input_tokens int,
    output_tokens int,
    refused int NOT NULL,
    spans jsonb NOT NULL,
    calls jsonb NOT NULL
);
CREATE INDEX runs_recent ON runs (workspace_id, at);

-- Checked answers of the open demo, so that a question asked before does not need the model again.
CREATE TABLE answers (
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    key text NOT NULL,
    events jsonb NOT NULL,
    trace jsonb NOT NULL,
    made_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, key)
);
