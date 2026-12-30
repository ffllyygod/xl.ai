-- Who made a key, so that an admin can tell which ones to remove when somebody leaves.
ALTER TABLE api_keys ADD COLUMN made_by text;
