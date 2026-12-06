"""Quote check, FR-1 (SPEC 7.4). Plain code, no model.

A quote is only trusted if it can be found in the page text. The page text is the
model's own transcript unless independent OCR is configured, so a model can invent
both; the scoring script measures how often that happens.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from src.docreview.schemas import FindingKind, QuoteStatus

_CURRENCY = re.compile(r"₹|\b(?:rs|inr)\b\.?")
_SPACE = re.compile(r"\s+")
_DIGITS = re.compile(r"\D")
_AMOUNT = re.compile(r"(?:rs )?\d[\d,]*(?:\.\d+)?")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def normalise(s: str) -> str:
    """NFKC, casefold, every currency mark to 'rs', whitespace collapsed. Digits and commas kept."""
    s = unicodedata.normalize("NFKC", s).casefold()
    s = _CURRENCY.sub("rs ", s)
    return _SPACE.sub(" ", s).strip()


def check_quote(quote: str | None, text: str, fuzzy_threshold: float | None = 0.90) -> QuoteStatus:
    """verified: normalised substring. verified_fuzzy: some same-length window of the text
    scores >= fuzzy_threshold. Pass fuzzy_threshold=None for exact only (clause quotes)."""
    q, t = normalise(quote or ""), normalise(text)
    if not q:
        return "could_not_verify"
    if q in t:
        return "verified"
    if fuzzy_threshold is None or len(t) < len(q):
        return "could_not_verify"
    digits = _DIGITS.sub("", q)
    sm = SequenceMatcher(autojunk=False)
    sm.set_seq2(q)  # seq2 is cached, so only the window changes
    # ponytail: slides one char at a time (~0.2 s for a 160-char quote on a full page); anchor on matching blocks if it gets slow
    for i in range(len(t) - len(q) + 1):
        w = t[i:i + len(q)]
        sm.set_seq1(w)
        if sm.real_quick_ratio() >= fuzzy_threshold and sm.quick_ratio() >= fuzzy_threshold \
                and sm.ratio() >= fuzzy_threshold and _DIGITS.sub("", w) == digits:
            # fuzzy forgives letters and punctuation, never digits: Rs. 7,500 must not pass for Rs. 6,500
            return "verified_fuzzy"
    return "could_not_verify"


def value_in_quote(value: str | None, quote: str | None) -> bool:
    """The value must come from its quote: 'She is 34 years' is not supported by '34 years'.
    A bare amount is compared as a number: '121900' is in 'Rs. 1,21,900.00'."""
    v, q = normalise(str(value or "")), normalise(quote or "")
    if not v or not q:
        return False
    if v in q:
        return True
    if _AMOUNT.fullmatch(v):
        return _number(v) in {_number(n) for n in _NUMBER.findall(q)}
    return False


def _number(s: str) -> float:
    return float(s.removeprefix("rs ").replace(",", ""))


def is_shown(kind: FindingKind, doc_quote_status: QuoteStatus | None, clause_quote_verified: bool) -> bool:
    """FR-1: show a finding only if its clause quote is verified and its document quote
    is verified or fuzzy-verified. A missing-document finding has no document quote."""
    if not clause_quote_verified:
        return False
    return kind == "missing_document" or doc_quote_status in ("verified", "verified_fuzzy")
