"""Rules on gold fields from the answer key, no model: AT-01, AT-02, AT-03, AT-05."""

import pytest

from src.docreview.policy import clause_index
from src.docreview.rules.engine import BANNED_WORDS, finding_text, run_rules
from src.docreview.rules.rules_health import inr
from src.docreview.schemas import ClaimFacts, FindingDraft, LineItem

ALL_DOCS = {"hospital_bill", "discharge_summary", "policy_clauses"}


def gold_facts(claim: dict, drop: str | None = None) -> ClaimFacts:
    """Correct values from the key. drop removes a document and every field read from it."""
    return ClaimFacts(
        fields={n: str(f["value"]) for n, f in claim["fields"].items() if f["document"] != drop},
        line_items=[] if drop == "hospital_bill" else [LineItem(**it) for it in claim["bill_line_items"]],
        doc_types=ALL_DOCS - {drop},
    )


@pytest.fixture(scope="module")
def clauses(answer_key):
    return clause_index.from_key(answer_key)


@pytest.fixture(scope="module")
def claims(answer_key):
    return {c["claim_id"]: c for c in answer_key["claims"]}


def ids(findings):
    return {f.clause_id for f in findings}


# AT-01
@pytest.mark.parametrize("claim_id, expected", [
    ("CLM-2026-0001", {"C3.2", "C5.1"}),
    ("CLM-2026-0002", {"C4.1", "C3.1"}),
    ("CLM-2026-0003", set()),  # the false-positive control
])
def test_rules_on_gold_fields(claims, clauses, claim_id, expected):
    findings = run_rules(gold_facts(claims[claim_id]), clauses)
    assert ids(findings) == expected
    assert expected == {f["clause_id"] for f in claims[claim_id]["expected_flags"]}
    assert len(findings) == len(expected)  # one finding per planted issue, no duplicates


def test_findings_quote_the_planted_evidence(claims, clauses):
    by_clause = {f.clause_id: f.doc_quote for c in ("CLM-2026-0001", "CLM-2026-0002")
                 for f in run_rules(gold_facts(claims[c]), clauses)}
    assert by_clause["C3.2"] == "Room rent (Deluxe) - per day"
    assert by_clause["C5.1"] == "Attendant food charges"
    assert by_clause["C3.1"] == "known case for 8 years"
    assert by_clause["C4.1"] == "Senile cataract, right eye"


# AT-02
def test_medicines_and_consumables_is_not_non_payable(claims, clauses):
    items = [LineItem(**it) for it in claims["CLM-2026-0001"]["bill_line_items"]]
    assert any(it.description == "Medicines and consumables" for it in items)
    c5 = [f for f in run_rules(gold_facts(claims["CLM-2026-0001"]), clauses) if f.clause_id == "C5.1"]
    assert [f.doc_quote for f in c5] == ["Attendant food charges"]


# AT-03
def test_missing_discharge_summary_adds_c71_only(claims, clauses):
    full = run_rules(gold_facts(claims["CLM-2026-0001"]), clauses)
    dropped = run_rules(gold_facts(claims["CLM-2026-0001"], drop="discharge_summary"), clauses)
    extra = [f for f in dropped if f not in full]
    assert [(f.clause_id, f.kind, f.doc_quote) for f in extra] == [("C7.1", "missing_document", None)]
    assert [f for f in dropped if f in full] == full


# AT-05
def test_wording_and_banned_words(claims, clauses):
    texts = []
    for claim in claims.values():
        for drop in (None, "hospital_bill", "discharge_summary", "policy_clauses"):
            texts += [finding_text(f) for f in run_rules(gold_facts(claim, drop), clauses)]
    assert len(texts) > 4
    for t in texts:
        assert t.startswith("possible issue, see clause C")
        assert not any(w in t.casefold() for w in BANNED_WORDS), t


def test_outcome_wording_is_refused():
    draft = FindingDraft(rule_id="R1", clause_id="C3.2", kind="clause_issue",
                         reason="claim rejected for room rent", doc_quote=None)
    with pytest.raises(ValueError):
        finding_text(draft)


def test_thresholds_come_from_the_clause_text(claims, clauses):
    looser = dict(clauses)
    looser["C3.2"] = clauses["C3.2"].model_copy(
        update={"text": clauses["C3.2"].text.replace("Rs. 5,000 per day", "Rs. 7,000 per day")})
    looser["C4.1"] = clauses["C4.1"].model_copy(
        update={"text": clauses["C4.1"].text.replace("24 months", "12 months")})
    assert "C3.2" not in ids(run_rules(gold_facts(claims["CLM-2026-0001"]), looser))
    assert "C4.1" not in ids(run_rules(gold_facts(claims["CLM-2026-0002"]), looser))  # 12 months is not < 12


def test_unreadable_threshold_raises(claims, clauses):
    broken = {k: v for k, v in clauses.items() if k != "C3.2"}
    with pytest.raises(ValueError, match="C3.2"):
        run_rules(gold_facts(claims["CLM-2026-0001"]), broken)


def test_same_input_same_output(claims, clauses):
    facts = gold_facts(claims["CLM-2026-0002"])
    assert run_rules(facts, clauses) == run_rules(facts, clauses)


def test_inr():
    assert [inr(x) for x in (500, 6500, 121900, 1234567)] == ["Rs. 500", "Rs. 6,500", "Rs. 1,21,900", "Rs. 12,34,567"]
