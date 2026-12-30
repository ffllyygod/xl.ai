-- Databases that a workspace reads live. The address with its password is encrypted with a key that is not in this database.
CREATE TABLE connections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    name text NOT NULL,
    host text NOT NULL,
    secret bytea NOT NULL,
    verified boolean NOT NULL,
    can_write boolean NOT NULL,
    made_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX connections_name ON connections (workspace_id, lower(name));

-- The tables chosen from it. Of the rows only a short preview is kept, for the workspace page.
CREATE TABLE connected_tables (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    connection_id uuid NOT NULL REFERENCES connections ON DELETE CASCADE,
    workspace_id text NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    name text NOT NULL,
    schema_name text NOT NULL,
    table_name text NOT NULL,
    headers text[] NOT NULL,
    types text[] NOT NULL,
    row_count int NOT NULL,
    preview jsonb NOT NULL,
    read_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, name),
    UNIQUE (connection_id, schema_name, table_name)
);
