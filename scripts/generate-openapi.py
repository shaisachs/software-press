#!/usr/bin/env python3
"""Generate the committed OpenAPI specification from the FastAPI app."""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "services" / "api"
OUTPUT = API_DIR / "openapi.json"

os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

sys.path.insert(0, str(API_DIR))

from app import main  # noqa: E402


def main_entry() -> None:
    spec = main.app.openapi()
    OUTPUT.write_text(json.dumps(spec, indent=2) + "\n")
    print(f"Wrote {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main_entry()
