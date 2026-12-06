"""Runs the rules and words the findings (FR-2: 'possible issue, see clause X', never an outcome)."""

from __future__ import annotations

from src.docreview.policy.clause_index import ClauseIndex
from src.docreview.rules.rules_health import RULES
from src.docreview.schemas import ClaimFacts, FindingDraft

# Covers fraudulent, deducted, deductible too (substring match).
BANNED_WORDS = ("approved", "rejected", "denied", "fraud", "deduct")


def run_rules(facts: ClaimFacts, clauses: ClauseIndex) -> list[FindingDraft]:
    return [draft for rule in RULES for draft in rule(facts, clauses)]


def finding_text(draft: FindingDraft) -> str:
    text = f"possible issue, see clause {draft.clause_id}: {draft.reason}"
    if any(word in text.casefold() for word in BANNED_WORDS):
        raise ValueError(f"finding from {draft.rule_id} uses outcome wording")
    return text
