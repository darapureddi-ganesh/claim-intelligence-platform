"""SQLite schema and connection (SPEC section 4).

Nothing writes claim_outcome except the adjuster endpoint (FR-3).
Transcripts and values are stored unencrypted: a known prototype gap vs the TRD.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import uuid

DDL = """
CREATE TABLE IF NOT EXISTS claim_file (
  id TEXT PRIMARY KEY,
  claim_ref TEXT,
  status TEXT NOT NULL CHECK (status IN ('queued','reading','checking','ready','failed')),
  policy_id TEXT NOT NULL,
  error_code TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS document (
  id TEXT PRIMARY KEY,
  claim_file_id TEXT NOT NULL REFERENCES claim_file(id),
  filename TEXT NOT NULL,
  file_path TEXT NOT NULL,
  doc_type TEXT CHECK (doc_type IN ('hospital_bill','discharge_summary','policy_clauses','other')),
  variant TEXT CHECK (variant IN ('clean','messy','unknown'))
);
CREATE TABLE IF NOT EXISTS page (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES document(id),
  number INTEGER NOT NULL,
  doc_class TEXT,
  class_confidence REAL,
  transcript TEXT,
  seconds REAL,
  model TEXT
);
CREATE TABLE IF NOT EXISTS line_item (
  id TEXT PRIMARY KEY,
  page_id TEXT NOT NULL REFERENCES page(id),
  description TEXT NOT NULL,
  qty INTEGER,
  rate REAL,
  amount REAL,
  description_quote TEXT,
  amount_quote TEXT,
  quote_status TEXT NOT NULL CHECK (quote_status IN ('verified','verified_fuzzy','could_not_verify'))
);
CREATE TABLE IF NOT EXISTS extracted_field (
  id TEXT PRIMARY KEY,
  page_id TEXT NOT NULL REFERENCES page(id),
  name TEXT NOT NULL,
  value TEXT,
  quote TEXT,
  quote_status TEXT NOT NULL CHECK (quote_status IN ('verified','verified_fuzzy','could_not_verify')),
  confidence TEXT NOT NULL CHECK (confidence IN ('high','medium','low'))
);
CREATE TABLE IF NOT EXISTS finding (
  id TEXT PRIMARY KEY,
  claim_file_id TEXT NOT NULL REFERENCES claim_file(id),
  rule_id TEXT NOT NULL,
  clause_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('clause_issue','missing_document')),
  text TEXT NOT NULL CHECK (text LIKE 'possible issue, see clause %'),
  clause_quote TEXT NOT NULL,
  clause_quote_verified INTEGER NOT NULL,
  doc_quote TEXT,
  doc_quote_status TEXT CHECK (doc_quote_status IN ('verified','verified_fuzzy','could_not_verify')),
  rule_version TEXT NOT NULL,
  model_version TEXT NOT NULL,
  shown INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS review_decision (
  id TEXT PRIMARY KEY,
  finding_id TEXT NOT NULL REFERENCES finding(id),
  adjuster_name TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('accept','edit','reject')),
  edited_text TEXT,
  decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS claim_outcome (
  claim_file_id TEXT PRIMARY KEY REFERENCES claim_file(id),
  adjuster_name TEXT NOT NULL,
  outcome_note TEXT NOT NULL,
  decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN
    ('upload','view','read_page','finding_created','decision','export','outcome')),
  entity TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  claim_file_id TEXT
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
  BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
  BEGIN SELECT RAISE(ABORT, 'append-only'); END;
"""


def connect(path: str = "docreview.sqlite3") -> sqlite3.Connection:
    # one connection per request or job, never shared; FastAPI may open it on one thread and use it on another
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(DDL)
    return conn


def new_id() -> str:
    return str(uuid.uuid4())


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
