"""AT-07 (storage part): audit_log is append-only. The "every upload, decision and
export writes a row" part needs the API and is tested with it in step 6."""

import sqlite3

import pytest

from src.docreview import audit, db


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def test_write_adds_a_row(conn):
    with conn:
        audit.write(conn, "system", "upload", "claim_file", "cf-1")
    row = conn.execute("SELECT actor, action, entity, entity_id, at FROM audit_log").fetchone()
    assert tuple(row)[:4] == ("system", "upload", "claim_file", "cf-1")
    assert row["at"].endswith("+00:00")


def test_update_and_delete_are_refused(conn):
    with conn:
        audit.write(conn, "system", "upload", "claim_file", "cf-1")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("UPDATE audit_log SET actor = 'someone'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("DELETE FROM audit_log")
    assert conn.execute("SELECT actor FROM audit_log").fetchone()[0] == "system"


def test_unknown_action_is_refused(conn):
    with pytest.raises(sqlite3.IntegrityError):
        audit.write(conn, "system", "approve", "claim_file", "cf-1")


def test_finding_text_must_use_fr2_wording(conn):
    with conn:
        conn.execute("INSERT INTO claim_file VALUES ('cf-1', NULL, 'ready', 'demo-policy', NULL, ?)", (db.now(),))
    row = ("f-1", "cf-1", "R1", "C3.2", "clause_issue", "{}", "clause text", 1, None, None, "r1", "gold", 1)
    sql = "INSERT INTO finding VALUES (" + ",".join("?" * len(row)) + ")"
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, row[:5] + ("claim rejected under C3.2",) + row[6:])
    conn.execute(sql, row[:5] + ("possible issue, see clause C3.2: room rent above limit",) + row[6:])
