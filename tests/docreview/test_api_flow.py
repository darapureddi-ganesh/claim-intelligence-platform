"""API flow with a FakeReader that returns gold pages from the answer key, no Ollama.
AT-06 (FR-3), AT-07 (audit rows), AT-08 (no document text in logs), AT-09 (full flow)."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.docreview.config import Settings
from src.docreview.main import create_app
from src.docreview.reader.page_reader import ReadResult
from src.docreview.rules.engine import BANNED_WORDS
from src.docreview.schemas import ExtractedField, LineItem, PageRead

DOCS = {"discharge_summary": "discharge_summary", "bill": "hospital_bill", "policy": "policy_clauses"}


class FakeReader:
    """Gold PageRead per file, built from the answer key: the transcript holds every quote."""
    model = "gold"

    def __init__(self, key: dict, tamper: dict | None = None, default: str = "claim_003_rohan_iyer"):
        self.by_folder = {c["documents"]["hospital_bill"]["clean"].split("/")[0]: c for c in key["claims"]}
        self.tamper = tamper or {}  # field name -> (value, quote) to simulate model mistakes
        self.default = default  # uploads are stored under a random folder

    def read_file(self, path):
        path = Path(path)
        claim = next((c for folder, c in self.by_folder.items() if folder in str(path)), self.by_folder[self.default])
        doc_type = next(t for word, t in DOCS.items() if word in path.name)
        fields = [ExtractedField(name=n, value=str(f["value"]), quote=str(f["quote"]), confidence="high")
                  for n, f in claim["fields"].items() if f["document"] == doc_type]
        for f in fields:
            if f.name in self.tamper:
                f.value, f.quote = self.tamper[f.name]
        items = [LineItem(**it) for it in claim["bill_line_items"]] if doc_type == "hospital_bill" else []
        transcript = "\n".join([str(f["quote"]) for f in claim["fields"].values() if f["document"] == doc_type]
                               + [f"{it.description_quote} {it.amount_quote}" for it in items])
        page = PageRead(doc_class=doc_type, class_confidence=0.99, transcript=transcript, fields=fields,
                        line_items=items)
        return [ReadResult(page=page, seconds=0.01, model=self.model)]


@pytest.fixture
def make_client(tmp_path, claims_dir, answer_key):
    def make(**reader_kw):
        s = Settings(db_path=str(tmp_path / "t.sqlite3"), data_dir=str(tmp_path / "data"),
                     synthetic_dir=str(claims_dir), clauses_path=str(claims_dir / "answer_key.json"), dev=True)
        return TestClient(create_app(s, reader=FakeReader(answer_key, **reader_kw)))
    return make


@pytest.fixture
def client(make_client):
    return make_client()


def dev_load(client, folder, variant="clean"):
    r = client.post("/v1/claim-files/dev-load", json={"folder": folder, "variant": variant})
    assert r.status_code == 202, r.text
    return client.get(f"/v1/claim-files/{r.json()['id']}").json()  # TestClient runs the background task first


# AT-09
@pytest.mark.parametrize("folder, expected", [
    ("claim_001_arjun_mehta", {"C3.2", "C5.1"}),
    ("claim_002_priya_nair", {"C4.1", "C3.1"}),
    ("claim_003_rohan_iyer", set()),
])
def test_full_flow(client, folder, expected):
    cf = dev_load(client, folder)
    assert cf["status"] == "ready", cf["error_code"]
    assert {f["clause_id"] for f in cf["findings"]} == expected
    assert cf["could_not_verify"] == []
    assert len(cf["documents"]) == 3 and all(d["pages"] for d in cf["documents"])
    assert all(f["quote_status"] == "verified" for f in cf["fields"])
    assert cf["outcome"] is None
    for f in cf["findings"]:
        r = client.post(f"/v1/findings/{f['id']}/decision", json={"adjuster_name": "Asha", "action": "accept"})
        assert r.status_code == 200
    report = client.get(f"/v1/claim-files/{cf['id']}/report?format=md").text
    assert all(f"see clause {c}" in report for c in expected)
    assert not any(w in report.casefold() for w in BANNED_WORDS)  # AT-05, report half
    assert client.get(f"/v1/claim-files/{cf['id']}/report?format=json").json()["findings"][0:1] == \
        client.get(f"/v1/claim-files/{cf['id']}").json()["findings"][0:1]


# AT-06
def test_no_outcome_until_the_adjuster_sets_one(client):
    cf = dev_load(client, "claim_001_arjun_mehta")
    for action, extra in (("accept", {}), ("reject", {}), ("edit", {"edited_text": "room rent looks fine"})):
        client.post(f"/v1/findings/{cf['findings'][0]['id']}/decision",
                    json={"adjuster_name": "Asha", "action": action, **extra})
    assert client.get(f"/v1/claim-files/{cf['id']}").json()["outcome"] is None
    r = client.post(f"/v1/claim-files/{cf['id']}/outcome",
                    json={"adjuster_name": "Asha", "outcome_note": "Settle after room rent proportion check."})
    assert r.status_code == 200
    assert client.get(f"/v1/claim-files/{cf['id']}").json()["outcome"]["adjuster_name"] == "Asha"
    again = client.post(f"/v1/claim-files/{cf['id']}/outcome", json={"adjuster_name": "B", "outcome_note": "x"})
    assert again.status_code == 409


def test_decision_validation(client):
    cf = dev_load(client, "claim_001_arjun_mehta")
    fid = cf["findings"][0]["id"]
    assert client.post(f"/v1/findings/{fid}/decision", json={"adjuster_name": "A", "action": "approve"}).status_code == 422
    r = client.post(f"/v1/findings/{fid}/decision", json={"adjuster_name": "A", "action": "edit"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "edit_needs_text"
    assert client.post("/v1/findings/nope/decision", json={"adjuster_name": "A", "action": "accept"}).status_code == 404


# AT-07
def test_upload_decision_export_each_write_an_audit_row(client):
    cf = dev_load(client, "claim_001_arjun_mehta")
    client.post(f"/v1/findings/{cf['findings'][0]['id']}/decision", json={"adjuster_name": "Asha", "action": "accept"})
    client.get(f"/v1/claim-files/{cf['id']}/report")
    client.post(f"/v1/claim-files/{cf['id']}/outcome", json={"adjuster_name": "Asha", "outcome_note": "noted"})
    actions = [r["action"] for r in client.get(f"/v1/audit?claim_file_id={cf['id']}").json()]
    assert actions.count("upload") == 3 and actions.count("read_page") == 3
    assert actions.count("finding_created") == 2
    assert {"decision", "export", "outcome"} <= set(actions)


# AT-08
def test_no_document_text_in_logs(client, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    cf = dev_load(client, "claim_001_arjun_mehta")
    client.post(f"/v1/findings/{cf['findings'][0]['id']}/decision", json={"adjuster_name": "Asha", "action": "accept"})
    client.get(f"/v1/claim-files/{cf['id']}/report")
    out = capsys.readouterr()
    logged = caplog.text + out.out + out.err
    assert "status ready" in logged  # logging was captured
    for secret in ("Arjun Mehta", "UH-26-104382", "Acute appendicitis", "Attendant food"):
        assert secret not in logged


def test_value_not_in_quote_is_not_used(make_client):
    # seen live: a value with words the quote does not have
    client = make_client(tamper={"admission_date": ("09-02-2025 approx", "09-02-2026")})
    cf = dev_load(client, "claim_002_priya_nair")
    adm = next(f for f in cf["fields"] if f["name"] == "admission_date")
    assert adm["quote_status"] == "could_not_verify"
    # without a usable admission date the waiting-period rules cannot fire
    assert {f["clause_id"] for f in cf["findings"]} == set()


def test_empty_amount_value_is_read_from_its_quote(make_client):
    client = make_client(tamper={"grand_total": ("", "Rs. 1,21,900.00")})
    cf = dev_load(client, "claim_001_arjun_mehta")
    total = next(f for f in cf["fields"] if f["name"] == "grand_total")
    assert (total["value"], total["quote_status"]) == ("121900.00", "verified")


def test_missing_discharge_summary_gives_c71(client, claims_dir):
    (claims_dir / "claim_001_arjun_mehta" / "discharge_summary_messy.png").unlink()
    cf = dev_load(client, "claim_001_arjun_mehta", variant="messy")
    assert {f["clause_id"] for f in cf["findings"]} == {"C3.2", "C5.1", "C7.1"}


def test_upload(client, claims_dir):
    folder = claims_dir / "claim_003_rohan_iyer"
    files = [("files", (n, (folder / n).read_bytes(), "image/png"))
             for n in ("bill_clean.png", "discharge_summary_clean.png", "policy_clauses_clean.png")]
    r = client.post("/v1/claim-files", files=files, data={"policy_id": "POL-SG-66041287"})
    assert r.status_code == 202
    cf = client.get(f"/v1/claim-files/{r.json()['id']}").json()
    assert cf["status"] == "ready" and cf["findings"] == []
    assert {d["doc_type"] for d in cf["documents"]} == {"hospital_bill", "discharge_summary", "policy_clauses"}
    image = client.get(f"/v1/pages/{cf['documents'][0]['pages'][0]['id']}/image")
    assert image.status_code == 200 and image.content.startswith(b"\x89PNG")


def test_upload_refuses_other_files(client):
    r = client.post("/v1/claim-files", files=[("files", ("x.png", b"MZ\x90\x00 not a png", "image/png"))],
                    data={"policy_id": "p"})
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_file"


def test_dev_load_stays_inside_the_synthetic_folder(client):
    for folder in ("../..", "C:/Windows", "no_such_claim"):
        r = client.post("/v1/claim-files/dev-load", json={"folder": folder})
        assert r.status_code == 404, folder


def test_errors_do_not_echo_input(client):
    r = client.post("/v1/findings/x/decision", json={"adjuster_name": "", "action": "Arjun Mehta"})
    assert r.status_code == 422 and "Arjun" not in r.text
    assert client.get("/nope").json()["error"]["code"] == "http_error"


def test_failed_read_marks_the_claim_failed(make_client, answer_key):
    from src.docreview.reader.page_reader import ReadFailed

    client = make_client()
    client.app.state.reader.read_file = lambda path: (_ for _ in ()).throw(ReadFailed("out_of_memory"))
    cf = dev_load(client, "claim_001_arjun_mehta")
    assert (cf["status"], cf["error_code"]) == ("failed", "out_of_memory")
