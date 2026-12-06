"""Append-only audit writer. Ids, actions and times only, never document text.

Append-only is enforced by triggers in db.DDL, not here.
"""

from __future__ import annotations

import sqlite3
from typing import Literal

from src.docreview.db import now

Action = Literal["upload", "view", "read_page", "finding_created", "decision", "export", "outcome"]


def write(conn: sqlite3.Connection, actor: str, action: Action, entity: str, entity_id: str,
          claim_file_id: str | None = None) -> None:
    """Insert one row. The caller commits, so the row lands in the same transaction as the change."""
    conn.execute(
        "INSERT INTO audit_log (at, actor, action, entity, entity_id, claim_file_id) VALUES (?, ?, ?, ?, ?, ?)",
        (now(), actor, action, entity, entity_id, claim_file_id),
    )
