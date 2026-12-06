"""Page reader plumbing with Ollama faked out. The live read is test_reader_live.py."""

import json

import pytest
from PIL import Image

from src.docreview.reader import ollama_client, page_reader
from src.docreview.reader.ollama_client import OllamaError
from src.docreview.reader.page_reader import PageReader, ReadFailed
from src.docreview.reader.preprocess import page_images

PASS1 = {"doc_class": "hospital_bill", "class_confidence": 0.97,
         "transcript": "Bill No: BILL/2026/09182 {not a template}\nRoom rent (Deluxe) - per day 4 Rs. 6,500.00"}
PASS2 = {"fields": [{"name": "bill_number", "value": "BILL/2026/09182", "quote": "BILL/2026/09182", "confidence": "high"}],
         "line_items": [{"description": "Room rent (Deluxe) - per day", "qty": 4, "rate": 6500, "amount": 26000,
                         "description_quote": "Room rent (Deluxe) - per day", "amount_quote": "Rs. 26,000.00"}]}


def fake_chat(replies, calls):
    def chat(**kw):
        calls.append(kw)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)
    return chat


@pytest.fixture
def page():
    return Image.new("RGB", (100, 140), "white")


def test_two_passes_make_one_page_read(monkeypatch, page):
    calls = []
    monkeypatch.setattr(ollama_client, "chat", fake_chat([PASS1, PASS2], calls))
    result = PageReader(model="m").read(page)
    assert result.page.doc_class == "hospital_bill"
    assert result.page.fields[0].name == "bill_number"
    assert result.page.line_items[0].rate == 6500
    assert result.model == "m"
    # pass 2 gets the transcript verbatim, braces included
    assert PASS1["transcript"] in calls[1]["user"]
    assert calls[0]["schema"]["properties"]["doc_class"]["enum"][0] == "hospital_bill"


def test_bad_output_twice_fails_the_page(monkeypatch, page):
    monkeypatch.setattr(ollama_client, "chat", fake_chat(["not json", {"doc_class": "invoice"}], []))
    with pytest.raises(ReadFailed) as e:
        PageReader(model="m").read(page)
    assert e.value.code == "invalid_output"


def test_unknown_field_name_is_invalid(monkeypatch, page):
    bad = {"fields": [{"name": "claim_decision", "value": "approved", "quote": "x", "confidence": "high"}]}
    monkeypatch.setattr(ollama_client, "chat", fake_chat([PASS1, bad, bad], []))
    with pytest.raises(ReadFailed):
        PageReader(model="m").read(page)


def test_out_of_memory_switches_to_fallback_for_the_run(monkeypatch, page):
    calls = []
    replies = [OllamaError("out_of_memory"), PASS1, PASS2, PASS1, PASS2]
    monkeypatch.setattr(ollama_client, "chat", fake_chat(replies, calls))
    reader = PageReader(model="big", fallback_model="small")
    assert reader.read(page).model == "small"
    assert reader.read(page).model == "small"
    assert [c["model"] for c in calls] == ["big", "small", "small", "small", "small"]


def test_ollama_down_fails_with_a_code(monkeypatch, page):
    monkeypatch.setattr(ollama_client, "chat", fake_chat([OllamaError("ollama_unreachable")], []))
    with pytest.raises(ReadFailed) as e:
        PageReader(model="m").read(page)
    assert e.value.code == "ollama_unreachable"


def test_page_images_cap_the_longest_side(claims_dir):
    [im] = page_images(claims_dir / "claim_001_arjun_mehta" / "bill_clean.png", max_side=1280)
    assert max(im.size) == 1280 and im.mode == "RGB"


def test_pdf_gives_one_image_per_page(claims_dir):
    images = page_images(claims_dir / "claim_001_arjun_mehta" / "claim_001_clean.pdf", max_side=1280)
    assert len(images) == 3
    assert all(max(im.size) <= 1280 for im in images)
