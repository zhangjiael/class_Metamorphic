from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from .config import artifact_dir
from .descriptions import write_description_manifest
from .io_utils import read_json, write_jsonl


def load_classeval(config: dict[str, Any]) -> list[dict[str, Any]]:
    path = Path(config["paths"]["class_eval_data"])
    if not path.exists():
        raise FileNotFoundError(
            f"ClassEval dataset not found: {path}. Run scripts/bootstrap.ps1 first."
        )
    tasks = read_json(path)
    limit = config["experiment"].get("task_limit")
    return tasks[: int(limit)] if limit else tasks


def normalize_task(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "task_id": item["task_id"],
        "condition": "original",
        "perturbator": "original",
        "seed": None,
        "applicable": True,
        "changed": False,
        "valid": True,
        "validation_errors": [],
        "validation_warnings": [],
        "class_name": item["class_name"],
        "skeleton": item["skeleton"],
        "original_skeleton": item["skeleton"],
        "import_statement": copy.deepcopy(item.get("import_statement", [])),
        "test": item["test"],
        "test_classes": copy.deepcopy(item.get("test_classes", [])),
        "methods_info": copy.deepcopy(item.get("methods_info", [])),
    }


def prepare_dataset(config: dict[str, Any]) -> Path:
    tasks = load_classeval(config)
    output = artifact_dir(config) / "datasets" / "original.jsonl"
    write_jsonl(output, (normalize_task(task) for task in tasks))
    write_description_manifest(config, tasks)
    return output

