import json
from pathlib import Path

import pytest


TESTDATA = Path(__file__).resolve().parent.parent / "testdata"


@pytest.fixture(scope="session")
def testdata() -> Path:
    return TESTDATA


@pytest.fixture(scope="session")
def expected() -> dict:
    return json.loads((TESTDATA / "expected_results.json").read_text(encoding="utf-8"))
