"""Pydantic models and enums (SPEC section 5)."""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel, Field

DocType = Literal["hospital_bill", "discharge_summary", "policy_clauses", "other"]
DOC_TYPES = list(get_args(DocType))

QuoteStatus = Literal["verified", "verified_fuzzy", "could_not_verify"]
Confidence = Literal["high", "medium", "low"]
FindingKind = Literal["clause_issue", "missing_document"]

# The 15 answer-key fields, plus two the rules need (R3, R4).
FieldName = Literal[
    "patient_name", "age", "gender", "uhid", "policy_number", "policy_inception_date",
    "hospital_name", "admission_date", "discharge_date", "treating_doctor",
    "diagnosis_primary", "procedure", "bill_number", "grand_total", "room_type",
    "diagnosis_secondary", "history_text",
]
FIELD_NAMES = list(get_args(FieldName))


class LineItem(BaseModel):
    description: str
    qty: int
    rate: float
    amount: float
    description_quote: str
    amount_quote: str


class ExtractedField(BaseModel):
    name: FieldName
    value: str | None
    quote: str | None
    confidence: Confidence


class PageRead(BaseModel):
    """What the model returns for one page, validated. Model output is data only."""
    doc_class: DocType
    class_confidence: float = Field(ge=0, le=1)
    transcript: str
    fields: list[ExtractedField]
    line_items: list[LineItem] = []


class Clause(BaseModel):
    id: str
    title: str
    text: str


class ClaimFacts(BaseModel):
    """What the rules see for one claim file: gold values in tests, extracted values live."""
    fields: dict[str, str | None]
    line_items: list[LineItem] = []
    doc_types: set[DocType]


class FindingDraft(BaseModel):
    rule_id: str
    clause_id: str
    kind: FindingKind
    reason: str
    doc_quote: str | None
