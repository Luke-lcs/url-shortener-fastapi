CREATE TABLE IF NOT EXISTS links (
    code        text COLLATE "C" PRIMARY KEY CHECK (code ~ '^[A-Za-z0-9_-]{4,32}$'),
    target_url  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz,
    disabled_at timestamptz
);
