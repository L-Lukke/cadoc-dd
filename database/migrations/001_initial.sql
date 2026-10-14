CREATE TABLE batches (id TEXT PRIMARY KEY, label TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE packages (
    hash TEXT PRIMARY KEY, package_id TEXT NOT NULL, version TEXT NOT NULL,
    status TEXT NOT NULL, snapshot TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(package_id, version)
);
CREATE TABLE files (
    id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
    kind TEXT NOT NULL CHECK(kind IN ('cadoc','auxiliary')), name TEXT NOT NULL,
    sha256 TEXT NOT NULL, size INTEGER NOT NULL, content BLOB NOT NULL
);
CREATE TABLE runs (
    id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
    file_id TEXT NOT NULL REFERENCES files(id), package_hash TEXT NOT NULL REFERENCES packages(hash),
    executed_at TEXT NOT NULL, conclusion TEXT NOT NULL, result_json TEXT NOT NULL,
    replay_of TEXT REFERENCES runs(id)
);
CREATE TABLE check_results (
    run_id TEXT NOT NULL REFERENCES runs(id), rule_id TEXT NOT NULL,
    dimension TEXT NOT NULL, severity TEXT NOT NULL, status TEXT NOT NULL,
    occurrences INTEGER NOT NULL, result_json TEXT NOT NULL,
    PRIMARY KEY(run_id, rule_id)
);
CREATE TABLE findings (
    run_id TEXT NOT NULL, rule_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
    evidence_json TEXT NOT NULL, PRIMARY KEY(run_id, rule_id, ordinal),
    FOREIGN KEY(run_id, rule_id) REFERENCES check_results(run_id, rule_id)
);
CREATE TABLE reports (
    run_id TEXT PRIMARY KEY REFERENCES runs(id), template_version TEXT NOT NULL,
    sha256 TEXT NOT NULL, content BLOB NOT NULL
);
CREATE TABLE drafts (
    id TEXT PRIMARY KEY, parent_hash TEXT NOT NULL REFERENCES packages(hash),
    revision INTEGER NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL,
    published_hash TEXT REFERENCES packages(hash)
);
CREATE TABLE reviews (
    package_hash TEXT PRIMARY KEY REFERENCES packages(hash), reviewer TEXT NOT NULL,
    reason TEXT NOT NULL, reviewed_at TEXT NOT NULL
);
CREATE TABLE audit_events (
    id INTEGER PRIMARY KEY, target TEXT NOT NULL, action TEXT NOT NULL,
    actor TEXT NOT NULL, occurred_at TEXT NOT NULL, details TEXT NOT NULL
);
CREATE INDEX runs_recent ON runs(executed_at DESC);
CREATE INDEX files_batch ON files(batch_id);
