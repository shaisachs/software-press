import json
import os
from pathlib import Path
from typing import List

DEFAULT_CONFIG_PATHS = (
    Path(__file__).resolve().parents[1] / "opencode-config.json",
    Path(__file__).resolve().parents[2] / "agent" / "opencode-config.json",
)


def _default_config_path() -> str:
    for path in DEFAULT_CONFIG_PATHS:
        if path.is_file():
            return str(path)
    return str(DEFAULT_CONFIG_PATHS[0])


OPENCODE_CONFIG_PATH = os.getenv("OPENCODE_CONFIG_PATH", _default_config_path())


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
