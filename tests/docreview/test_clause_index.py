"""Step 3: clause ids survive the PolicyLens splitter, so findings can cite C3.2."""

import pytest

from src.docreview.policy import clause_index
from src.policylens.nlp.extractor import PolicyClauseExtractor

PRELUDE = "Swasthya Shield Gold\nPolicy No: POL-SG-88123456   Policy Inception Date: 10-04-2024\n\n"


def test_from_key(answer_key):
    index = clause_index.from_key(answer_key)
    assert list(index) == ["C1.1", "C2.1", "C3.1", "C3.2", "C4.1", "C5.1", "C6.1", "C7.1"]
    assert "Rs. 5,000 per day" in index["C3.2"].text


def test_text_round_trip_keeps_ids_titles_and_text(answer_key):
    key_index = clause_index.from_key(answer_key)
    parsed = clause_index.from_text(PRELUDE + clause_index.to_text(key_index))
    assert parsed == key_index  # prelude dropped, every clause back verbatim


def test_base_splitter_cannot_cite_these_clauses(answer_key):
    # why the subclass exists: the PolicyLens splitter alone never yields "C3.2"
    text = clause_index.to_text(clause_index.from_key(answer_key))
    refs = {c.clause_ref for c in PolicyClauseExtractor().extract(text, "p")}
    assert "C3.2" not in refs


def test_wrapped_lines_still_parse():
    # the printed sheet wraps long clauses; OCR text will look like this
    text = "C3.2 - Room rent limit\nRoom rent is covered up to\nRs. 5,000 per day.\n\nC5.1 - Non-payable items\nToiletries are not payable."
    index = clause_index.from_text(text)
    assert list(index) == ["C3.2", "C5.1"]
    assert index["C3.2"].text == "Room rent is covered up to\nRs. 5,000 per day."


def test_no_clause_headings_gives_empty_index():
    assert clause_index.from_text("Section 1 General\nSome text.\n\nSection 2 More") == {}


def test_duplicate_clause_id_is_refused():
    with pytest.raises(ValueError, match="C3.2"):
        clause_index.from_text("C3.2 - A\nx\n\nC3.2 - B\ny")
