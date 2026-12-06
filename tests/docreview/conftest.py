import json
import subprocess
import sys
from pathlib import Path

import pytest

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
