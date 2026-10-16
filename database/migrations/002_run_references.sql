CREATE TABLE run_references (
    run_id TEXT PRIMARY KEY REFERENCES runs(id), name TEXT NOT NULL,
    sha256 TEXT NOT NULL, size INTEGER NOT NULL, content BLOB NOT NULL
);
