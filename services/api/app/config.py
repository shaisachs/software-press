import json
import os
from pathlib import Path
from typing import List

OPENCODE_CONFIG_PATH = os.getenv(
    "OPENCODE_CONFIG_PATH",
    str(Path(__file__).resolve().parents[1] / "opencode-config.json"),
)


def available_models() -> List[str]:
    try:
        with open(OPENCODE_CONFIG_PATH) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []

    models = []
    for provider, provider_cfg in data.get("provider", {}).items():
        for model in provider_cfg.get("models", {}):
            models.append(f"{provider}/{model}")
    return models


def model_is_available(model: str) -> bool:
    return model in available_models()
