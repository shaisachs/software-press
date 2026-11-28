#!/usr/bin/env bash
# Regenerate the committed OpenAPI specification from the FastAPI application.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

exec python3 "$ROOT/scripts/generate-openapi.py"
