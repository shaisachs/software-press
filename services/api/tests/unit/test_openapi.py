import json
from pathlib import Path

from app import main


def test_openapi_spec_is_up_to_date():
    spec_path = Path(__file__).resolve().parents[2] / "openapi.json"

    assert spec_path.is_file(), "openapi.json is missing"
    committed = json.loads(spec_path.read_text())
    generated = main.app.openapi()

    assert committed == generated, (
        "openapi.json is out of date; run scripts/generate-openapi.py"
    )
