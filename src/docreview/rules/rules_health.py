"""Health policy rules R1 to R5 (SPEC 7.2).

Deterministic: the same facts and clauses always give the same findings. The model
only reads; these rules flag, and the adjuster decides (FR-4). Numeric thresholds are
read from the clause text, so a different policy sheet still works.
"""

from __future__ import annotations

import re

from src.docreview.policy.clause_index import ClauseIndex
from src.docreview.rules.dates import parse_date, whole_months
from src.docreview.schemas import ClaimFacts, FindingDraft

RULE_VERSION = "r1"

# Clause C4.1. Parsing this list out of the clause sentence was too brittle (SPEC 7.1).
PROCEDURE_WORDS = ["cataract", "joint replacement", "hernia"]
# Clause C5.1. Its Annexure I is not in the data, so only the two named items.
NON_PAYABLE = ["attendant food", "toiletries"]
# Clause C7.1.
REQUIRED_DOCS = {"hospital_bill": "hospital bill", "discharge_summary": "discharge summary",
                 "policy_clauses": "policy copy"}

PRE_EXISTING = re.compile(r"known case(?: for \d+ years)?|(?:since|for) \d+ years", re.IGNORECASE)


def inr(amount: float) -> str:
    """Rs. with Indian digit grouping: 121900 -> 'Rs. 1,21,900'."""
    digits = str(round(amount))
    head, tail = digits[:-3], digits[-3:]
    while len(head) > 2:
        head, tail = head[:-2], head[-2:] + "," + tail
    return f"Rs. {head + ',' if head else ''}{tail}"


def _threshold(clauses: ClauseIndex, clause_id: str, pattern: str) -> int:
    clause = clauses.get(clause_id)
    m = re.search(pattern, clause.text) if clause else None
    if not m:  # a rule that silently stops running would hide issues
        raise ValueError(f"cannot read the threshold from clause {clause_id}")
    return int(m[1].replace(",", ""))


def _months_since_inception(facts: ClaimFacts) -> int | None:
    start = parse_date(facts.fields.get("policy_inception_date"))
    end = parse_date(facts.fields.get("admission_date"))
    # ponytail: unreadable dates mean R3/R4 cannot fire; surface "dates unreadable" to the adjuster if the live run shows it
    return whole_months(start, end) if start and end else None


def r1_room_rent(facts: ClaimFacts, clauses: ClauseIndex) -> list[FindingDraft]:
    limit = _threshold(clauses, "C3.2", r"Rs\.\s*([\d,]+)\s*per day")
    return [
        FindingDraft(rule_id="R1", clause_id="C3.2", kind="clause_issue",
                     reason=f"room rent of {inr(it.rate)} per day is above the {inr(limit)} per day limit",
                     doc_quote=it.description_quote)
        for it in facts.line_items
        if re.search(r"room rent", it.description, re.IGNORECASE) and it.rate > limit
    ]


def r2_non_payable(facts: ClaimFacts, clauses: ClauseIndex) -> list[FindingDraft]:
    found = []
    for it in facts.line_items:
        term = next((t for t in NON_PAYABLE if t in it.description.casefold()), None)
        if term:
            found.append(FindingDraft(rule_id="R2", clause_id="C5.1", kind="clause_issue",
                                      reason=f"the bill includes {term}, which the clause lists as not payable",
                                      doc_quote=it.description_quote))
    return found


def r3_procedure_waiting(facts: ClaimFacts, clauses: ClauseIndex) -> list[FindingDraft]:
    limit = _threshold(clauses, "C4.1", r"waiting period of (\d+) months")
    months = _months_since_inception(facts)
    if months is None or months >= limit:
        return []
    texts = [facts.fields.get("diagnosis_primary"), facts.fields.get("procedure")]
    texts += [it.description_quote for it in facts.line_items]
    for text in filter(None, texts):
        word = next((w for w in PROCEDURE_WORDS if re.search(rf"\b{w}\b", text, re.IGNORECASE)), None)
        if word:
            return [FindingDraft(rule_id="R3", clause_id="C4.1", kind="clause_issue",
                                 reason=f"{word} treatment {months} months after policy inception, "
                                        f"inside the {limit}-month waiting period",
                                 doc_quote=text)]
    return []


def r4_pre_existing_waiting(facts: ClaimFacts, clauses: ClauseIndex) -> list[FindingDraft]:
    limit = _threshold(clauses, "C3.1", r"waiting period of (\d+) months")
    months = _months_since_inception(facts)
    if months is None or months >= limit:
        return []
    for name in ("diagnosis_secondary", "history_text"):
        m = PRE_EXISTING.search(facts.fields.get(name) or "")
        if m:
            return [FindingDraft(rule_id="R4", clause_id="C3.1", kind="clause_issue",
                                 reason=f"the discharge summary records \"{m[0]}\" and the policy is {months} months "
                                        f"old, inside the {limit}-month pre-existing disease waiting period",
                                 doc_quote=m[0])]
    return []


def r5_missing_document(facts: ClaimFacts, clauses: ClauseIndex) -> list[FindingDraft]:
    return [
        FindingDraft(rule_id="R5", clause_id="C7.1", kind="missing_document",
                     reason=f"no {label} was found in the claim file", doc_quote=None)
        for doc_type, label in REQUIRED_DOCS.items() if doc_type not in facts.doc_types
    ]


RULES = [r1_room_rent, r2_non_payable, r3_procedure_waiting, r4_pre_existing_waiting, r5_missing_document]
