"""One claim file: read every page -> check every quote -> run the rules -> save findings.

FR-1: a field, line item or finding only counts if its quote is on the page.
FR-3: nothing here writes claim_outcome. FR-4: the model reads; rules flag.
Logs carry ids, statuses and codes only, never document text.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading

from src.docreview import audit
from src.docreview.db import new_id, now
from src.docreview.policy.clause_index import ClauseIndex
from src.docreview.reader.page_reader import ReadFailed, ReadResult
from src.docreview.rules.engine import finding_text, run_rules
from src.docreview.rules.rules_health import RULE_VERSION
from src.docreview.schemas import ClaimFacts, ExtractedField, LineItem, QuoteStatus
from src.docreview.verify.quote_check import check_quote, is_shown, value_in_quote

log = logging.getLogger(__name__)

# ponytail: one claim at a time for one 6 GB GPU; a job queue if several adjusters upload at once
_GPU = threading.Lock()

AMOUNT_FIELDS = {"grand_total"}
CLINICAL_FIELDS = {"diagnosis_primary", "diagnosis_secondary", "procedure", "history_text", "treating_doctor"}


def create_claim_file(conn: sqlite3.Connection, policy_id: str, claim_ref: str | None,
                      docs: list[tuple[str, str, str | None, str]]) -> str:
    """docs: (filename, file_path, doc_type, variant). Status starts as queued."""
    claim_file_id = new_id()
    with conn:
        conn.execute("INSERT INTO claim_file (id, claim_ref, status, policy_id, created_at) "
                     "VALUES (?, ?, 'queued', ?, ?)", (claim_file_id, claim_ref, policy_id, now()))
        for filename, path, doc_type, variant in docs:
            doc_id = new_id()
            conn.execute("INSERT INTO document (id, claim_file_id, filename, file_path, doc_type, variant) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (doc_id, claim_file_id, filename, path, doc_type, variant))
            audit.write(conn, "system", "upload", "document", doc_id, claim_file_id)
    return claim_file_id


def process_claim_file(conn: sqlite3.Connection, claim_file_id: str, reader, clauses: ClauseIndex,
                       fuzzy_threshold: float = 0.90) -> None:
    """reader: anything with .read_file(path) -> list[ReadResult] and a .model name."""
    try:
        with _GPU:
            _status(conn, claim_file_id, "reading")
            _read_documents(conn, claim_file_id, reader, fuzzy_threshold)
            _status(conn, claim_file_id, "checking")
            _save_findings(conn, claim_file_id, clauses, reader.model, fuzzy_threshold)
            _status(conn, claim_file_id, "ready")
    except ReadFailed as e:
        _status(conn, claim_file_id, "failed", e.code)
    except Exception as e:  # type name only: messages can carry page text
        log.error("claim_file %s failed: %s", claim_file_id, type(e).__name__)
        _status(conn, claim_file_id, "failed", "internal_error")


def _status(conn: sqlite3.Connection, claim_file_id: str, status: str, error_code: str | None = None) -> None:
    with conn:
        conn.execute("UPDATE claim_file SET status = ?, error_code = ? WHERE id = ?", (status, error_code, claim_file_id))
    log.info("claim_file %s status %s%s", claim_file_id, status, f" ({error_code})" if error_code else "")


def _read_documents(conn, claim_file_id, reader, fuzzy_threshold) -> None:
    docs = conn.execute("SELECT id, file_path, doc_type FROM document WHERE claim_file_id = ? ORDER BY rowid",
                        (claim_file_id,)).fetchall()
    for doc in docs:
        results = reader.read_file(doc["file_path"])
        with conn:
            for number, result in enumerate(results, start=1):
                _save_page(conn, claim_file_id, doc["id"], number, result, fuzzy_threshold)
            if doc["doc_type"] is None and results:  # uploads: take the model's class of the first page
                conn.execute("UPDATE document SET doc_type = ? WHERE id = ?", (results[0].page.doc_class, doc["id"]))


def _save_page(conn, claim_file_id, document_id, number, result: ReadResult, fuzzy_threshold) -> None:
    page, page_id = result.page, new_id()
    conn.execute("INSERT INTO page (id, document_id, number, doc_class, class_confidence, transcript, seconds, model) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (page_id, document_id, number, page.doc_class, page.class_confidence, page.transcript,
                  result.seconds, result.model))
    for f in page.fields:
        value, status = _check_field(f, page.transcript, fuzzy_threshold)
        if value is None:
            continue  # the model listed a field it did not find
        conn.execute("INSERT INTO extracted_field (id, page_id, name, value, quote, quote_status, confidence) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (new_id(), page_id, f.name, value, f.quote, status, f.confidence))
    for it in page.line_items:
        conn.execute("INSERT INTO line_item (id, page_id, description, qty, rate, amount, description_quote, "
                     "amount_quote, quote_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (new_id(), page_id, it.description, it.qty, it.rate, it.amount, it.description_quote,
                      it.amount_quote, _check_line_item(it, page.transcript, fuzzy_threshold)))
    audit.write(conn, "reader", "read_page", "page", page_id, claim_file_id)


def _check_field(f: ExtractedField, transcript: str, fuzzy_threshold) -> tuple[str | None, QuoteStatus]:
    # An empty value with a good quote (seen live on grand_total): the printed quote is the value.
    value = f.value if (f.value or "").strip() else f.quote
    if not (value or "").strip():
        return None, "could_not_verify"
    status = check_quote(f.quote, transcript, fuzzy_threshold)
    if not value_in_quote(value, f.quote):  # "She is 34 years" from the quote "34 years"
        status = "could_not_verify"
    if f.name in AMOUNT_FIELDS:
        value = normalise_amount(value)
    return value, status


def _check_line_item(it: LineItem, transcript: str, fuzzy_threshold) -> QuoteStatus:
    statuses = {check_quote(it.description_quote, transcript, fuzzy_threshold),
                check_quote(it.amount_quote, transcript, fuzzy_threshold)}
    consistent = (value_in_quote(it.description, it.description_quote)
                  and value_in_quote(str(it.amount), it.amount_quote)
                  and abs(it.qty * it.rate - it.amount) < 0.5)
    if "could_not_verify" in statuses or not consistent:
        return "could_not_verify"
    return "verified_fuzzy" if "verified_fuzzy" in statuses else "verified"


def normalise_amount(s: str) -> str:
    """'Rs. 1,21,900.00' -> '121900.00'. Left as is if it holds no number."""
    m = re.search(r"\d[\d,]*(?:\.\d+)?", s)
    return f"{float(m[0].replace(',', '')):.2f}" if m else s


def claim_facts(conn: sqlite3.Connection, claim_file_id: str) -> ClaimFacts:
    """What the rules may use: only values whose quotes were found on the page (FR-1)."""
    pages = "SELECT p.id FROM page p JOIN document d ON d.id = p.document_id WHERE d.claim_file_id = ?"
    fields: dict[str, str | None] = {}
    rows = conn.execute(f"SELECT f.name, f.value, p.doc_class FROM extracted_field f JOIN page p ON p.id = f.page_id "
                        f"WHERE f.page_id IN ({pages}) AND f.quote_status != 'could_not_verify' ORDER BY f.rowid",
                        (claim_file_id,)).fetchall()
    # clinical facts come from the discharge summary; a bill line's shorter wording must not win
    rows.sort(key=lambda r: not (r["name"] in CLINICAL_FIELDS and r["doc_class"] == "discharge_summary"))
    for row in rows:
        fields.setdefault(row["name"], row["value"])  # otherwise the first page that has it wins
    items = [LineItem(**{k: row[k] for k in row.keys()}) for row in conn.execute(
        f"SELECT description, qty, rate, amount, description_quote, amount_quote FROM line_item "
        f"WHERE page_id IN ({pages}) AND quote_status != 'could_not_verify' ORDER BY rowid", (claim_file_id,))]
    doc_types = {row[0] for row in conn.execute(
        "SELECT DISTINCT p.doc_class FROM page p JOIN document d ON d.id = p.document_id WHERE d.claim_file_id = ?",
        (claim_file_id,))}
    return ClaimFacts(fields=fields, line_items=items, doc_types=doc_types)


def _save_findings(conn, claim_file_id, clauses: ClauseIndex, model: str, fuzzy_threshold) -> None:
    transcripts = "\n".join(row[0] or "" for row in conn.execute(
        "SELECT p.transcript FROM page p JOIN document d ON d.id = p.document_id WHERE d.claim_file_id = ?",
        (claim_file_id,)))
    with conn:
        for draft in run_rules(claim_facts(conn, claim_file_id), clauses):
            clause = clauses.get(draft.clause_id)
            if clause is None:
                continue  # no clause text to quote: no finding (FR-1)
            doc_status = check_quote(draft.doc_quote, transcripts, fuzzy_threshold) if draft.doc_quote else None
            finding_id = new_id()
            conn.execute(
                "INSERT INTO finding (id, claim_file_id, rule_id, clause_id, kind, text, clause_quote, "
                "clause_quote_verified, doc_quote, doc_quote_status, rule_version, model_version, shown) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (finding_id, claim_file_id, draft.rule_id, draft.clause_id, draft.kind, finding_text(draft),
                 clause.text, 1, draft.doc_quote, doc_status, RULE_VERSION, model,
                 int(is_shown(draft.kind, doc_status, clause_quote_verified=True))))
            audit.write(conn, "rules", "finding_created", "finding", finding_id, claim_file_id)
