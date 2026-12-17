from __future__ import annotations

import csv
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from .config import artifact_dir, load_perturbator_config
from .io_utils import read_json


def unbiased_pass_at_k(n: int, c: int, k: int) -> float:
    if n < k:
        raise ValueError(f"pass@{k} requires at least {k} samples, got {n}")
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def _summarize(records: list[dict[str, Any]], ks: list[int]) -> dict[str, float]:
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_task[record["task_id"]].append(record)

    result: dict[str, float] = {}
    for k in ks:
        values = []
        for samples in by_task.values():
            n = len(samples)
            if n >= k:
                values.append(unbiased_pass_at_k(n, sum(x["class_pass"] for x in samples), k))
        result[f"c_pass_at_{k}"] = sum(values) / len(values) if values else 0.0

    first = [min(samples, key=lambda x: x["sample_index"]) for samples in by_task.values()]
    method_passed = sum(item["method_passed"] for item in first)
    method_total = sum(item["method_total"] for item in first)
    result["m_pass_at_1"] = method_passed / method_total if method_total else 0.0
    result["partial_class_success"] = (
        sum(item["partial_class_pass"] for item in first) / len(first) if first else 0.0
    )
    result["changed_tasks"] = float(sum(item.get("changed", False) for item in first))
    result["valid_tasks"] = float(sum(item.get("valid", True) for item in first))
    result["task_count"] = float(len(first))
    return result


def calculate_metrics(config: dict[str, Any]) -> Path:
    run_dir = artifact_dir(config)
    requested = ["original", *load_perturbator_config(config).keys()]
    conditions = [
        name for name in requested if (run_dir / "evaluation" / f"{name}.json").exists()
    ]
    if "original" not in conditions:
        raise FileNotFoundError("Original evaluation result is required before calculating metrics")
    ks = [int(k) for k in config.get("metrics", {}).get("pass_at_k", [1])]
    records_by_condition = {
        name: read_json(run_dir / "evaluation" / f"{name}.json") for name in conditions
    }
    summaries = {name: _summarize(records, ks) for name, records in records_by_condition.items()}

    original_first = {
        record["task_id"]: record
        for record in records_by_condition["original"]
        if record["sample_index"] == 0
    }
    baseline = summaries["original"].get("c_pass_at_1", 0.0)
    rows: list[dict[str, Any]] = []
    for name in conditions:
        summary = summaries[name]
        current = summary.get("c_pass_at_1", 0.0)
        row: dict[str, Any] = {"condition": name, **summary}
        if name == "original":
            row.update(
                {
                    "absolute_drop": 0.0,
                    "relative_drop": 0.0,
                    "flip_rate": 0.0,
                    "robust_pass_rate": baseline,
                    "improvement_rate": 0.0,
                }
            )
        else:
            perturbed_first = {
                record["task_id"]: record
                for record in records_by_condition[name]
                if record["sample_index"] == 0
            }
            paired = [
                (original_first[task_id], perturbed_first[task_id])
                for task_id in original_first.keys() & perturbed_first.keys()
            ]
            original_passed = sum(original["class_pass"] for original, _ in paired)
            flips = sum(
                original["class_pass"] and not perturbed["class_pass"]
                for original, perturbed in paired
            )
            row.update(
                {
                    "absolute_drop": baseline - current,
                    "relative_drop": (baseline - current) / baseline if baseline else 0.0,
                    "flip_rate": flips / original_passed if original_passed else 0.0,
                    "robust_pass_rate": sum(
                        original["class_pass"] and perturbed["class_pass"]
                        for original, perturbed in paired
                    )
                    / len(paired)
                    if paired
                    else 0.0,
                    "improvement_rate": sum(
                        not original["class_pass"] and perturbed["class_pass"]
                        for original, perturbed in paired
                    )
                    / len(paired)
                    if paired
                    else 0.0,
                }
            )
        row["perturbation_coverage"] = (
            summary["changed_tasks"] / summary["task_count"] if summary["task_count"] else 0.0
        )
        rows.append(row)

    output = run_dir / "metrics" / "summary.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0])
    with output.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return output

