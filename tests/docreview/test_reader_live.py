"""AT-11, live: needs Ollama and the model. Slow (minutes per page). Informational.

    $env:DOCREVIEW_LIVE = "1"; python -m pytest tests/docreview/test_reader_live.py -m live -v
"""

import os

import pytest

from src.docreview.reader.page_reader import PageReader
from src.docreview.reader.preprocess import page_images

pytestmark = [pytest.mark.live,
              pytest.mark.skipif(not os.environ.get("DOCREVIEW_LIVE"), reason="set DOCREVIEW_LIVE=1 to call Ollama")]

MODEL = os.environ.get("DOCREVIEW_MODEL", "qwen3-vl:4b-instruct")
PAGES = [(claim, doc, variant)
         for claim in ("claim_001_arjun_mehta", "claim_002_priya_nair", "claim_003_rohan_iyer")
         for doc in ("bill", "discharge_summary")
         for variant in ("clean", "messy")]
EXPECTED_CLASS = {"bill": "hospital_bill", "discharge_summary": "discharge_summary"}


@pytest.fixture(scope="module")
def reader():
    return PageReader(model=MODEL)


@pytest.mark.parametrize("claim, doc, variant", PAGES)
def test_reader_returns_a_valid_page(reader, claims_dir, claim, doc, variant):
    [image] = page_images(claims_dir / claim / f"{doc}_{variant}.png")
    result = reader.read(image)  # raises ReadFailed if the output never validates
    assert result.page.doc_class == EXPECTED_CLASS[doc]
    assert result.page.transcript.strip()
    assert result.page.fields
