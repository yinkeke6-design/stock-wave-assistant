CREATE TABLE IF NOT EXISTS lifecycle_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL CHECK (length(code) = 6),
  as_of TEXT NOT NULL CHECK (length(as_of) = 10),
  stage TEXT NOT NULL,
  overall_status TEXT NOT NULL,
  transition_json TEXT,
  recorded_at TEXT NOT NULL,
  UNIQUE (code, as_of, stage)
);

CREATE INDEX IF NOT EXISTS lifecycle_history_latest
  ON lifecycle_history (code, as_of DESC, id DESC);
