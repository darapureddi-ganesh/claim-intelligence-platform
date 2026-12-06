"""AT-04: quote check (FR-1)."""

import time

from src.docreview.verify.quote_check import check_quote, is_shown, normalise

PAGE = """SUNRISE MULTISPECIALITY HOSPITAL
Bill No: SMH/26/004417     UHID: UH-26-104382
Room Rent - Single AC Room      3     Rs. 6,500.00     Rs. 19,500.00
Attendant food charges          3     Rs. 450.00       Rs. 1,350.00
Grand Total                                            Rs. 1,21,900.00"""


def test_exact():
    assert check_quote("Bill No: SMH/26/004417", PAGE) == "verified"


def test_whitespace_and_case_variant():
    assert check_quote("room  rent - single ac\nroom", PAGE) == "verified"


def test_currency_variants():
    for q in ("₹ 1,21,900.00", "₹1,21,900.00", "INR 1,21,900.00", "Rs.1,21,900.00", "rs 1,21,900.00"):
        assert check_quote(q, PAGE) == "verified", q


def test_currency_rule_leaves_words_alone():
    assert normalise("Mrs. Priya, 8 years") == "mrs. priya, 8 years"


def test_made_up_quote():
    assert check_quote("Room Rent - Deluxe Suite", PAGE) == "could_not_verify"
    assert check_quote("Rs. 7,500.00", PAGE) == "could_not_verify"


def test_fuzzy_never_forgives_a_digit():
    # one wrong digit is still 0.91 similar; it must not pass as fuzzy
    assert check_quote("Rs. 6,500.00 Rs. 19,600.00", PAGE) == "could_not_verify"
    assert check_quote("Rs. 6,5OO.00", PAGE) == "could_not_verify"  # O for 0: dropped, not trusted


def test_empty_quote():
    assert check_quote("", PAGE) == "could_not_verify"
    assert check_quote(None, PAGE) == "could_not_verify"


def test_fuzzy_for_a_messy_scan():
    # OCR-style slip: one letter wrong in a long line
    assert check_quote("Attendamt food charges", PAGE) == "verified_fuzzy"
    assert check_quote("Attendamt food charges", PAGE, fuzzy_threshold=None) == "could_not_verify"
    # a digit where a letter belongs counts as a digit change: dropped (safe side)
    assert check_quote("Attendant f0od charges", PAGE) == "could_not_verify"


def test_finding_with_made_up_quote_is_not_shown():
    status = check_quote("Room Rent - Deluxe Suite", PAGE)
    assert is_shown("clause_issue", status, clause_quote_verified=True) is False


def test_shown_rules():
    assert is_shown("clause_issue", "verified", True)
    assert is_shown("clause_issue", "verified_fuzzy", True)
    assert not is_shown("clause_issue", "verified", False)  # clause quote failed
    assert is_shown("missing_document", None, True)
    assert not is_shown("missing_document", None, False)


def test_fuzzy_speed_on_a_long_quote():
    page = (PAGE + "\n") * 15  # roughly a full discharge summary
    quote = "Known case of type 2 diabetes mellitus for 8 years, on oral hypoglycaemic agents." * 2
    t = time.perf_counter()
    assert check_quote(quote, page) == "could_not_verify"
    assert time.perf_counter() - t < 2.0
