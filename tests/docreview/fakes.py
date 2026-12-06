"""Test doubles: a reader that returns gold pages from the answer key, and a dev-load helper."""

from pathlib import Path

from src.docreview.reader.page_reader import ReadResult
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


def dev_load(client, folder, variant="clean"):
    r = client.post("/v1/claim-files/dev-load", json={"folder": folder, "variant": variant})
    assert r.status_code == 202, r.text
    return client.get(f"/v1/claim-files/{r.json()['id']}").json()  # TestClient runs the background task first
