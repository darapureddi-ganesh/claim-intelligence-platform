"""API v1 (SPEC 6). Only POST /outcome sets an outcome (FR-3). Errors never echo document text."""

from __future__ import annotations

import io
import json
import re
import sqlite3
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from src.docreview import audit, db, pipeline
from src.docreview.config import Settings
from src.docreview.policy import clause_index
from src.docreview.reader.preprocess import page_images

router = APIRouter()

MAX_FILES, MAX_BYTES = 10, 20 * 1024 * 1024
MAGIC = {".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",), ".pdf": (b"%PDF",)}


def fail(status: int, code: str, message: str):
    raise HTTPException(status, detail={"code": code, "message": message})


def settings(request: Request) -> Settings:
    return request.app.state.settings


def conn(s: Settings = Depends(settings)):
    c = db.connect(s.db_path)
    try:
        yield c
    finally:
        c.close()


def _process(request: Request, claim_file_id: str) -> None:
    """Background task: its own connection, because the request's is closed by then."""
    s: Settings = request.app.state.settings
    clauses = clause_index.from_key(json.loads(Path(s.clauses_path).read_text(encoding="utf-8")))
    c = db.connect(s.db_path)
    try:
        pipeline.process_claim_file(c, claim_file_id, request.app.state.reader, clauses, s.fuzzy_threshold)
    finally:
        c.close()


@router.post("/v1/claim-files", status_code=202)
async def upload(request: Request, background: BackgroundTasks, files: list[UploadFile] = File(...),
                 policy_id: str = Form(..., min_length=1, max_length=100), claim_ref: str | None = Form(None),
                 s: Settings = Depends(settings), c: sqlite3.Connection = Depends(conn)):
    if not 1 <= len(files) <= MAX_FILES:
        fail(422, "bad_files", f"send 1 to {MAX_FILES} files")
    blobs = []
    for f in files:
        ext = Path(f.filename or "").suffix.lower()
        data = await f.read(MAX_BYTES + 1)
        if ext not in MAGIC or not data.startswith(MAGIC[ext]):
            fail(415, "unsupported_file", "files must be PNG, JPEG or PDF")
        if len(data) > MAX_BYTES:
            fail(413, "file_too_large", "each file must be 20 MB or less")
        blobs.append((re.sub(r"[^A-Za-z0-9._-]", "_", Path(f.filename).name), data))
    folder = Path(s.data_dir) / db.new_id()
    folder.mkdir(parents=True)
    docs = []
    for i, (name, data) in enumerate(blobs, start=1):
        path = folder / f"{i}_{name}"
        path.write_bytes(data)
        docs.append((name, str(path), None, "unknown"))
    claim_file_id = pipeline.create_claim_file(c, policy_id, claim_ref, docs)
    background.add_task(_process, request, claim_file_id)
    return {"id": claim_file_id, "status": "queued"}


@router.get("/v1/claim-files/dev-folders")
def dev_folders(s: Settings = Depends(settings)):
    """Synthetic claim folders the screen can load (dev only)."""
    if not s.dev:
        fail(404, "not_found", "dev-load is off; set DOCREVIEW_DEV=1")
    root = Path(s.synthetic_dir)
    return sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


class DevLoad(BaseModel):
    folder: str
    variant: Literal["clean", "messy"] = "clean"


DEV_FILES = [("hospital_bill", "bill_{v}.png"), ("discharge_summary", "discharge_summary_{v}.png"),
             ("policy_clauses", "policy_clauses_clean.png")]


@router.post("/v1/claim-files/dev-load", status_code=202)
def dev_load(body: DevLoad, request: Request, background: BackgroundTasks,
             s: Settings = Depends(settings), c: sqlite3.Connection = Depends(conn)):
    if not s.dev:
        fail(404, "not_found", "dev-load is off; set DOCREVIEW_DEV=1")
    root = Path(s.synthetic_dir).resolve()
    folder = (Path(s.synthetic_dir) / Path(body.folder).name).resolve()
    if folder.parent != root or not folder.is_dir():
        fail(404, "not_found", "no such synthetic claim folder")
    docs = [(name.format(v=body.variant), str(folder / name.format(v=body.variant)), doc_type, body.variant)
            for doc_type, name in DEV_FILES if (folder / name.format(v=body.variant)).exists()]
    claim_file_id = pipeline.create_claim_file(c, "demo-policy", folder.name, docs)
    background.add_task(_process, request, claim_file_id)
    return {"id": claim_file_id, "status": "queued"}


def _claim_row(c: sqlite3.Connection, claim_file_id: str) -> sqlite3.Row:
    row = c.execute("SELECT * FROM claim_file WHERE id = ?", (claim_file_id,)).fetchone()
    if row is None:
        fail(404, "not_found", "no such claim file")
    return row


def _findings(c: sqlite3.Connection, claim_file_id: str) -> list[dict]:
    out = []
    for f in c.execute("SELECT * FROM finding WHERE claim_file_id = ? ORDER BY rowid", (claim_file_id,)):
        decisions = [dict(d) for d in c.execute(
            "SELECT adjuster_name, action, edited_text, decided_at FROM review_decision WHERE finding_id = ? "
            "ORDER BY rowid", (f["id"],))]
        out.append({**{k: f[k] for k in ("id", "rule_id", "clause_id", "kind", "text", "clause_quote", "doc_quote",
                                          "doc_quote_status", "rule_version", "model_version")},
                    "shown": bool(f["shown"]), "decisions": decisions})
    return out


def _unverified(c: sqlite3.Connection, claim_file_id: str) -> dict:
    """Fields and bill lines the rules could not use. A possible issue may be missing because of them."""
    page_ids = "SELECT p.id FROM page p JOIN document d ON d.id = p.document_id WHERE d.claim_file_id = ?"
    def count(table: str) -> int:
        return c.execute(f"SELECT COUNT(*) FROM {table} WHERE quote_status = 'could_not_verify' "
                         f"AND page_id IN ({page_ids})", (claim_file_id,)).fetchone()[0]
    return {"fields": count("extracted_field"), "line_items": count("line_item")}


UNVERIFIED_WARNING = ("{fields} field(s) and {line_items} bill line(s) could not be verified against the page, "
                      "so the rules did not use them. A possible issue may be missing: check the original pages.")


def _outcome(c: sqlite3.Connection, claim_file_id: str) -> dict | None:
    row = c.execute("SELECT adjuster_name, outcome_note, decided_at FROM claim_outcome WHERE claim_file_id = ?",
                    (claim_file_id,)).fetchone()
    return dict(row) if row else None


@router.get("/v1/claim-files/{claim_file_id}")
def get_claim_file(claim_file_id: str, c: sqlite3.Connection = Depends(conn)):
    cf = _claim_row(c, claim_file_id)
    documents = []
    for d in c.execute("SELECT id, filename, doc_type FROM document WHERE claim_file_id = ? ORDER BY rowid",
                       (claim_file_id,)):
        pages = [dict(p) for p in c.execute(
            "SELECT id, number, doc_class FROM page WHERE document_id = ? ORDER BY number", (d["id"],))]
        documents.append({**dict(d), "pages": pages})
    page_ids = "SELECT p.id FROM page p JOIN document d ON d.id = p.document_id WHERE d.claim_file_id = ?"
    fields = [dict(r) for r in c.execute(
        f"SELECT page_id, name, value, quote, quote_status, confidence FROM extracted_field "
        f"WHERE page_id IN ({page_ids}) ORDER BY rowid", (claim_file_id,))]
    items = [dict(r) for r in c.execute(
        f"SELECT page_id, description, qty, rate, amount, description_quote, amount_quote, quote_status "
        f"FROM line_item WHERE page_id IN ({page_ids}) ORDER BY rowid", (claim_file_id,))]
    findings = _findings(c, claim_file_id)
    return {"id": cf["id"], "status": cf["status"], "error_code": cf["error_code"], "claim_ref": cf["claim_ref"],
            "policy_id": cf["policy_id"], "documents": documents, "fields": fields, "line_items": items,
            "findings": [f for f in findings if f["shown"]],
            "could_not_verify": [f for f in findings if not f["shown"]],
            "unverified": _unverified(c, claim_file_id), "outcome": _outcome(c, claim_file_id)}


@router.get("/v1/pages/{page_id}/image")
def page_image(page_id: str, c: sqlite3.Connection = Depends(conn), s: Settings = Depends(settings)):
    row = c.execute("SELECT p.number, d.file_path FROM page p JOIN document d ON d.id = p.document_id "
                    "WHERE p.id = ?", (page_id,)).fetchone()
    if row is None:
        fail(404, "not_found", "no such page")
    buf = io.BytesIO()
    page_images(row["file_path"], s.max_image_side)[row["number"] - 1].save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


class DecisionIn(BaseModel):
    adjuster_name: str = Field(min_length=1, max_length=100)
    action: Literal["accept", "edit", "reject"]
    edited_text: str | None = Field(None, max_length=2000)


@router.post("/v1/findings/{finding_id}/decision")
def decide(finding_id: str, body: DecisionIn, c: sqlite3.Connection = Depends(conn)):
    """Records the adjuster's view of one finding. It never sets the claim outcome (FR-3)."""
    if body.action == "edit" and not (body.edited_text or "").strip():
        fail(422, "edit_needs_text", "an edit needs edited_text")
    f = c.execute("SELECT claim_file_id FROM finding WHERE id = ?", (finding_id,)).fetchone()
    if f is None:
        fail(404, "not_found", "no such finding")
    row = {"id": db.new_id(), "finding_id": finding_id, "adjuster_name": body.adjuster_name, "action": body.action,
           "edited_text": body.edited_text if body.action == "edit" else None, "decided_at": db.now()}
    with c:
        c.execute("INSERT INTO review_decision (id, finding_id, adjuster_name, action, edited_text, decided_at) "
                  "VALUES (:id, :finding_id, :adjuster_name, :action, :edited_text, :decided_at)", row)
        audit.write(c, f"adjuster:{body.adjuster_name}", "decision", "finding", finding_id, f["claim_file_id"])
    return row


class OutcomeIn(BaseModel):
    adjuster_name: str = Field(min_length=1, max_length=100)
    outcome_note: str = Field(min_length=1, max_length=4000)


@router.post("/v1/claim-files/{claim_file_id}/outcome")
def set_outcome(claim_file_id: str, body: OutcomeIn, c: sqlite3.Connection = Depends(conn)):
    """The only code path that writes claim_outcome (FR-3): the adjuster's own words."""
    cf = _claim_row(c, claim_file_id)
    if cf["status"] != "ready":
        fail(409, "not_ready", "the claim file is not ready for an outcome")
    if _outcome(c, claim_file_id):
        fail(409, "outcome_exists", "an outcome is already recorded")
    with c:
        c.execute("INSERT INTO claim_outcome VALUES (?, ?, ?, ?)",
                  (claim_file_id, body.adjuster_name, body.outcome_note, db.now()))
        audit.write(c, f"adjuster:{body.adjuster_name}", "outcome", "claim_file", claim_file_id, claim_file_id)
    return _outcome(c, claim_file_id)


@router.get("/v1/claim-files/{claim_file_id}/report")
def report(claim_file_id: str, format: Literal["md", "json"] = "md", c: sqlite3.Connection = Depends(conn)):
    cf = _claim_row(c, claim_file_id)
    findings = _findings(c, claim_file_id)
    outcome = _outcome(c, claim_file_id)
    unverified = _unverified(c, claim_file_id)
    with c:
        audit.write(c, "system", "export", "claim_file", claim_file_id, claim_file_id)
    if format == "json":
        return {"claim_file_id": claim_file_id, "claim_ref": cf["claim_ref"], "status": cf["status"],
                "findings": [f for f in findings if f["shown"]],
                "could_not_verify": [f for f in findings if not f["shown"]], "unverified": unverified,
                "outcome": outcome}
    lines = [f"# Review report: {cf['claim_ref'] or claim_file_id}", "",
             "Findings are possible issues for the adjuster to review. They are not a decision on the claim.", ""]
    if unverified["fields"] or unverified["line_items"]:
        lines += ["**" + UNVERIFIED_WARNING.format(**unverified) + "**", ""]
    for f in findings:
        lines += [f"## {f['clause_id']} ({f['rule_id']}){'' if f['shown'] else ' - could not verify'}",
                  f"- {f['text']}", f"- Clause: \"{f['clause_quote']}\""]
        if f["doc_quote"]:
            lines.append(f"- Document: \"{f['doc_quote']}\" ({f['doc_quote_status']})")
        for d in f["decisions"]:
            lines.append(f"- Adjuster {d['adjuster_name']}: {d['action']}"
                         + (f", edited to: \"{d['edited_text']}\"" if d["edited_text"] else "") + f" ({d['decided_at']})")
        lines.append("")
    if not findings:
        lines += ["No possible issues found by the rules.", ""]
    lines.append(f"Outcome recorded by adjuster {outcome['adjuster_name']} ({outcome['decided_at']}): "
                 f"\"{outcome['outcome_note']}\"" if outcome else "No outcome recorded yet.")
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/markdown")


@router.get("/v1/audit")
def audit_rows(claim_file_id: str | None = None, c: sqlite3.Connection = Depends(conn)):
    sql = "SELECT id, at, actor, action, entity, entity_id, claim_file_id FROM audit_log"
    rows = c.execute(sql + " WHERE claim_file_id = ? ORDER BY id", (claim_file_id,)) if claim_file_id \
        else c.execute(sql + " ORDER BY id")
    return [dict(r) for r in rows]


@router.get("/v1/metrics/accuracy")
def accuracy(c: sqlite3.Connection = Depends(conn)):
    out: dict[str, dict[str, int]] = {}
    for r in c.execute("SELECT f.rule_id, d.action, COUNT(*) FROM review_decision d "
                       "JOIN finding f ON f.id = d.finding_id GROUP BY f.rule_id, d.action"):
        out.setdefault(r[0], {"accept": 0, "edit": 0, "reject": 0})[r[1]] = r[2]
    return out


@router.get("/health")
def health():
    return {"status": "ok"}
