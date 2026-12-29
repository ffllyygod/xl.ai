-- What a company means by its own words, such as "revenue is net of refunds".
CREATE TABLE definitions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    term text NOT NULL,
    meaning text NOT NULL
);
CREATE UNIQUE INDEX definitions_term ON definitions (workspace_id, lower(term));

-- A saved question with the query that answered it. Rows and answers are never kept here.
CREATE TABLE reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    title text NOT NULL,
    question text NOT NULL,
    sql text NOT NULL,
    searches text[] NOT NULL,
    definitions jsonb NOT NULL,
    files text[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    ran_at timestamptz
);
CREATE INDEX reports_workspace ON reports (workspace_id);
