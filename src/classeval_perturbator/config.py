from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return os.path.expandvars(value)
    if isinstance(value, list):
        return [_expand(item) for item in value]
    if isinstance(value, dict):
        return {key: _expand(item) for key, item in value.items()}
    return value


def load_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path).resolve()
    repo_root = config_path.parent.parent
    load_dotenv(repo_root / ".env")

    with config_path.open(encoding="utf-8") as handle:
        config = _expand(yaml.safe_load(handle))

    config["_repo_root"] = str(repo_root)
    paths = config.setdefault("paths", {})
    for key in ("class_eval_data", "perturbators_config", "artifacts_dir"):
        value = paths.get(key)
        if value and not Path(value).is_absolute():
            paths[key] = str((repo_root / value).resolve())

    upstream = paths.get("nlperturbator_root")
    if not upstream or upstream.startswith("${"):
        raise RuntimeError(
            "NLPERTURBATOR_ROOT is not configured. Copy .env.example to .env "
            "and point it to the directory containing perturbator/."
        )
    paths["nlperturbator_root"] = str(Path(upstream).resolve())
    nlaugmenter_root = paths.get("nlaugmenter_root")
    if nlaugmenter_root and not str(nlaugmenter_root).startswith("${"):
        paths["nlaugmenter_root"] = str(Path(nlaugmenter_root).resolve())
    return config


def load_perturbator_config(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    path = Path(config["paths"]["perturbators_config"])
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)["perturbators"]


def artifact_dir(config: dict[str, Any]) -> Path:
    run_id = config["experiment"]["run_id"]
    return Path(config["paths"]["artifacts_dir"]) / run_id

