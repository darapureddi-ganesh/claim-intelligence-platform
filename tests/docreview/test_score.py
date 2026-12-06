"""The scorer itself: gold pages must score perfectly, and a planted mistake must show up."""

from scoring.score import same, score_claim, summarise, to_markdown
from src.docreview.policy import clause_index
from tests.docreview.test_api_flow import FakeReader


def run(answer_key, claims_dir, **reader_kw):
    clauses = clause_index.from_key(answer_key)
    reader = FakeReader(answer_key, **reader_kw)
    return [score_claim(reader, c, claims_dir, "clean", clauses) for c in answer_key["claims"]]


def test_same():
    assert same("34", 34) and same("34 years", 34) and same("121900.00", 121900)
    assert same(" Arjun  Mehta ", "Arjun Mehta") and same("Deluxe.", "deluxe")
    assert not same("120900", 121900) and not same(None, "x") and not same("Arjun Mehra", "Arjun Mehta")


def test_gold_pages_score_perfectly(answer_key, claims_dir):
    s = summarise(run(answer_key, claims_dir))
    assert s["claims_ready"] == 3
    assert s["field_accuracy"] == 1.0 and s["fields_verified_but_wrong"] == 0
    assert (s["line_items_correct"], s["line_items_usable"], s["line_items_key"]) == (20, 20, 20)
    assert (s["flag_recall"], s["flag_precision"], s["claim3_false_alarms"]) == (1.0, 1.0, 0)


def test_a_planted_mistake_is_counted(answer_key, claims_dir):
    # a quote that is on the page with a value that is wrong: the transcript layer cannot catch this
    results = run(answer_key, claims_dir, tamper={"hospital_name": ("Sunrise Hospital", "Sunrise")})
    s = summarise(results)
    assert s["field_accuracy"] < 1.0
    assert s["per_field_correct"]["hospital_name"] == 0


def test_markdown_reports_the_bars(answer_key, claims_dir):
    results = run(answer_key, claims_dir)
    md = to_markdown("gold", {"clean": summarise(results)}, results, None)
    assert "field accuracy >= 90%: pass" in md and "CLM-2026-0002" in md
