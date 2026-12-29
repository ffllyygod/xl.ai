CREATE TABLE workspaces (
    id text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    name text NOT NULL,
    content bytea NOT NULL,
    pages text[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, name)
);

CREATE TABLE passages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE,
    source_name text NOT NULL,
    page int NOT NULL,
    text text NOT NULL,
    search tsvector NOT NULL GENERATED ALWAYS AS (
        to_tsvector('english', translate(source_name, '-_.', '   ') || ' ' || text)
    ) STORED
);
CREATE INDEX passages_search ON passages USING gin (search);
CREATE INDEX passages_source ON passages (source_id);

CREATE TABLE threads (
    id uuid PRIMARY KEY,
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    used_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX threads_used ON threads (used_at);
