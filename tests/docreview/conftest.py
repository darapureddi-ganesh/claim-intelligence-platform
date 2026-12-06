import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.docreview.config import Settings
from src.docreview.main import create_app
from tests.docreview.fakes import FakeReader

GENERATOR = Path(__file__).resolve().parents[2] / "scripts" / "make_claims.py"


def pytest_configure(config):
    config.addinivalue_line("markers", "live: calls Ollama; runs only with DOCREVIEW_LIVE=1")


@pytest.fixture(scope="session")
def claims_dir(tmp_path_factory) -> Path:
    """Fresh synthetic claims from scripts/make_claims.py, once per test run."""
    out = tmp_path_factory.mktemp("synthetic_claims")
    subprocess.run([sys.executable, str(GENERATOR), "--out", str(out)], check=True, capture_output=True)
    return out


@pytest.fixture(scope="session")
def answer_key(claims_dir) -> dict:
    return json.loads((claims_dir / "answer_key.json").read_text(encoding="utf-8"))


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
