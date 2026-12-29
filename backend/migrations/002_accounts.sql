ALTER TABLE workspaces ADD COLUMN used_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE sources ADD COLUMN size int NOT NULL DEFAULT 0;

-- One row per CSV file or Excel sheet. The rows are kept as CSV text, because DuckDB does the arithmetic.
CREATE TABLE tables (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE,
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    name text NOT NULL,
    label text NOT NULL,
    headers text[] NOT NULL,
    types text[] NOT NULL,
    row_count int NOT NULL,
    preview jsonb NOT NULL,
    csv text NOT NULL,
    UNIQUE (workspace_id, name)
);
CREATE INDEX tables_source ON tables (source_id);
CREATE INDEX threads_workspace ON threads (workspace_id);

-- Counters for limits. Each row restarts when its window has ended.
CREATE TABLE usage (
    key text PRIMARY KEY,
    count int NOT NULL,
    ends_at timestamptz NOT NULL
);
