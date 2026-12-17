"""Opt-in ClassEval-Pro CLI. Existing ClassEval entry points are unchanged."""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import inspect
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .config import artifact_dir, load_perturbator_config
from .dataset import load_classeval, normalize_task
from .func_rename import FUNC_RENAME_CLASSES, load_func_rename_operator
from .generation import SYSTEM_PROMPT, _client, extract_code
from .io_utils import read_json, read_jsonl, write_json, write_jsonl
from .metrics import unbiased_pass_at_k
from .perturb import LLM_PERTURBATORS, _operator_parameters, load_operator
from .pro_markdown import _LITERALS, perturb_markdown_task, purpose_spans
from .pro_rename import perturb_rename


def load_pro_config(path):
    path = Path(path).resolve()
    root = path.parent.parent
    load_dotenv(root / ".env")
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if config.get("dataset") != "classeval_pro":
        raise ValueError("This entry point requires dataset: classeval_pro")
    if not config["experiment"]["run_id"].startswith("pro_"):
        raise ValueError("Use a pro_ run_id to isolate Pro artifacts")
    for key, value in config["paths"].items():
        value = os.path.expandvars(str(value))
        if not value.startswith("${"):
            candidate = Path(value)
            value = str(candidate if candidate.is_absolute() else root / candidate)
        config["paths"][key] = value
    config["_repo_root"] = str(root)
    executable = config.setdefault("evaluation", {}).get("python_executable")
    if executable and ("/" in executable or "\\" in executable):
        candidate = Path(executable)
        config["evaluation"]["python_executable"] = str(
            candidate if candidate.is_absolute() else root / candidate
        )
    elif not executable:
        config["evaluation"]["python_executable"] = sys.executable
    return config


def tasks(config):
    experiment = config["experiment"]
    selected_ids = experiment.get("priority_task_ids")
    if selected_ids:
        if len(selected_ids) != len(set(selected_ids)):
            raise ValueError("Duplicate priority task_id")
        full_config = {**config, "experiment": {**experiment, "task_limit": None}}
        all_rows = load_classeval(full_config)
        by_id = {row["task_id"]: row for row in all_rows}
        if len(by_id) != len(all_rows):
            raise ValueError("Duplicate task_id")
        missing = [task_id for task_id in selected_ids if task_id not in by_id]
        if missing:
            raise ValueError(f"Unknown priority task_ids: {missing}")
        rows = [by_id[task_id] for task_id in selected_ids]
        rows += [row for row in all_rows if row["task_id"] not in set(selected_ids)]
        limit = experiment.get("task_limit")
        if limit:
            rows = rows[: int(limit)]
    else:
        rows = load_classeval(config)
    ids = [x["task_id"] for x in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate task_id")
    for row in rows:
        for field in ("skeleton", "class_name", "test", "solution_code"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError(f"{row['task_id']}: missing {field}")
        if not row.get("test_classes"):
            raise ValueError(f"{row['task_id']}: no test classes")
    return rows


def prepare(config):
    rows = tasks(config)
    run = artifact_dir(config)
    write_jsonl(run / "datasets/original.jsonl", (normalize_task(x) for x in rows))
    audit = [
        {"task_id": x["task_id"], "segments": [asdict(s) for s in purpose_spans(x["skeleton"])]}
        for x in rows
    ]
    write_json(run / "description.json", audit)
    data_path = Path(config["paths"]["class_eval_data"])
    source_path = data_path.with_name("source.json")
    digest = hashlib.sha256(data_path.read_bytes()).hexdigest()
    source = read_json(source_path) if source_path.exists() else None
    if source and source.get("sha256") != digest:
        raise ValueError("Dataset hash does not match source.json")
    write_json(
        run / "manifest.json",
        {
            "dataset": "classeval_pro",
            "sha256": digest,
            "source": source,
            "task_count": len(rows),
            "config": config,
            "conditions": load_perturbator_config(config),
            "recognized_tasks": sum(bool(x["segments"]) for x in audit),
            "unrecognized_tasks": [x["task_id"] for x in audit if not x["segments"]],
            "method_metrics": "unsupported: no verified method-to-test mapping",
        },
    )
    return run / "manifest.json"


def whitespace(text, seed=0):
    """Deterministic local smoke condition; not an upstream NLPerturbator clone."""
    import re

    protected = [(m.start(), m.end()) for m in _LITERALS.finditer(text)]
    for match in re.finditer(r"(?<=\w) (?=\w)", text):
        if not any(start <= match.start() < end for start, end in protected):
            return text[: match.start()] + "  " + text[match.end() :]
    return text


def select(config, value, original=False):
    definitions = load_perturbator_config(config)
    names = (
        (["original"] if original else []) + list(definitions)
        if value == "all"
        else value.split(",")
    )
    allowed = set(definitions) | ({"original"} if original else set())
    if set(names) - allowed:
        raise ValueError(f"Unknown conditions: {set(names) - allowed}")
    return names


def print_llm_attempt(record):
    if record["status"] != "success":
        print(f"[扰动进度] {record['condition']} {record['task_id']} 片段={record['span_index']} 尝试={record['attempt']} {record['status']}: {record.get('reason', '')}", flush=True)


def perturb(config, names):
    definitions = load_perturbator_config(config)
    selected = select(config, names)
    if any(
        definitions[n].get("family") == "func_rename"
        and n not in {*FUNC_RENAME_CLASSES, "recode_func_rename_camel_case"}
        for n in selected
    ):
        raise ValueError("Method renaming is not supported by the Markdown adapter")
    rows = tasks(config)
    scopes = tuple(config.get("perturbation", {}).get("scopes", ["class", "method"]))
    if not scopes or set(scopes) - {"class", "method"}:
        raise ValueError("scopes must contain class and/or method")
    outputs = []
    for name in selected:
        print(f"[扰动进度] {name} 任务数={len(rows)}", flush=True)
        definition = definitions[name] or {}
        if definition.get("family") == "func_rename":
            op = load_func_rename_operator(config, name)
            converted = [
                perturb_rename(
                    config,
                    x,
                    name,
                    op,
                    _operator_parameters(definition),
                    int(definition.get("max_attempts", 20)),
                )
                for x in rows
            ]
        else:
            request_logger = None
            operator = (
                whitespace
                if name == "pro_whitespace_smoke"
                else load_operator(config, name, definition)
            )
            if name in LLM_PERTURBATORS:
                # Reuse the configured upstream chat client with a Pro-specific prompt.
                if name != "rephrasing_sentence":
                    operator = inspect.getmodule(operator).chat
                request_logger = print_llm_attempt
            converted = []
            for position, x in enumerate(rows, 1):
                row = perturb_markdown_task(
                    x,
                    name,
                    operator,
                    _operator_parameters(definition),
                    seed=int(config["experiment"].get("seed", 42)),
                    attempts=int(
                        1 if name == "rephrasing_sentence" else definition.get("max_attempts", 3 if name in LLM_PERTURBATORS else 1)
                    ),
                    scopes=scopes,
                    protected_terms=tuple(definition.get("protected_terms", [])),
                    request_logger=request_logger,
                    native_rephrasing=name == "rephrasing_sentence",
                    raw_classeval_rephrasing=(name == "rephrasing_sentence" and bool(config.get("perturbation", {}).get("raw_classeval_rephrasing", False))),
                    show_timing=False,
                )
                converted.append(row)
                print(f"[扰动进度] {name} {position}/{len(rows)} {x['task_id']} changed={row['changed']} valid={row['valid']}", flush=True)
                for change in row.get("metadata", {}).get("changes", []):
                    print(f"  扰动前：{change['text']}\n  扰动后：{change['replacement']}", flush=True)
        path = artifact_dir(config) / f"datasets/perturbed/{name}.jsonl"
        write_jsonl(path, converted)
        outputs.append(str(path))
    return outputs


def dataset_rows(config, name):
    suffix = "original.jsonl" if name == "original" else f"perturbed/{name}.jsonl"
    rows = read_jsonl(artifact_dir(config) / "datasets" / suffix)
    expected = [r["task_id"] for r in tasks(config)]
    by_id = {r["task_id"]: r for r in rows}
    if len(by_id) != len(rows) or any(task_id not in by_id for task_id in expected):
        raise ValueError(f"{name}: dataset does not contain the selected tasks exactly once")
    return [by_id[task_id] for task_id in expected]


def generate(config, condition):
    client = _client(config)
    settings = config["generation"]
    model = os.getenv(settings["model_env"])
    if not model:
        raise ValueError(f"Missing {settings['model_env']}")
    for name in select(config, condition, original=True):
        output = []
        for row in dataset_rows(config, name):
            predictions = []
            if row["valid"] and row.get("applicable", True):
                for _ in range(int(settings.get("n_samples", 1))):
                    response = client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {
                                "role": "user",
                                "content": f"Implement the complete Python class from this Markdown specification:\n\n{row['skeleton']}",
                            },
                        ],
                        temperature=float(settings.get("temperature", 0)),
                        max_tokens=int(settings.get("max_tokens", 16384)),
                    )
                    predictions.append(extract_code(response.choices[0].message.content or ""))
            output.append({"task_id": row["task_id"], "condition": name, "predict": predictions})
            print(f"Generated {name} {row['task_id']}: {len(predictions)} samples")
        write_json(artifact_dir(config) / f"generations/{name}.json", output)


def run_pro_test_class(config, task, code, test_class):
    """Run one named unittest class in a fresh process, as the official evaluator does."""
    tree = ast.parse(task["test"])
    lines = task["test"].splitlines(keepends=True)
    for node in reversed(tree.body):
        if isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'":
            del lines[node.lineno - 1 : node.end_lineno]
    runner = """
import unittest, json, sys
suite = unittest.defaultTestLoader.loadTestsFromTestCase(TEST_CLASS)
result = unittest.TextTestRunner(verbosity=1).run(suite)
print("__PRO_RESULT__" + json.dumps({"testsRun": result.testsRun, "errors": len(result.errors), "failures": len(result.failures), "skipped": len(result.skipped)}))
""".replace("TEST_CLASS", test_class)
    with tempfile.TemporaryDirectory(prefix="pro_eval_") as directory:
        path = Path(directory) / "candidate.py"
        path.write_text(code + "\n" + "".join(lines) + runner, encoding="utf-8")
        try:
            completed = subprocess.run(
                [config["evaluation"].get("python_executable", sys.executable), "-I", str(path)],
                cwd=directory,
                capture_output=True,
                timeout=float(config["evaluation"].get("timeout_seconds", 20)),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"testsRun": 0, "errors": 0, "failures": 0, "skipped": 0, "status": "timeout"}
    output = completed.stdout.decode("utf-8", errors="replace")
    marker = next(
        (
            line[len("__PRO_RESULT__") :]
            for line in output.splitlines()
            if line.startswith("__PRO_RESULT__")
        ),
        None,
    )
    if marker is None:
        return {
            "testsRun": 0,
            "errors": 0,
            "failures": 0,
            "skipped": 0,
            "status": "execution_error",
            "detail": completed.stderr.decode("utf-8", errors="replace")[-4000:],
        }
    result = json.loads(marker)
    result["status"] = "completed"
    return result


def test_answer(result):
    n, errors, failures = result["testsRun"], result["errors"], result["failures"]
    if n == 0 or errors == n:
        return "error"
    if errors + failures == 0:
        return "success"
    if errors + failures < n:
        return "partial_success"
    return "fail"


def evaluate(config, condition, reference=False):
    run = artifact_dir(config)
    names = ["reference"] if reference else select(config, condition, original=True)
    for name in names:
        rows = tasks(config) if reference else dataset_rows(config, name)
        task_map = {x["task_id"]: x for x in rows}
        generated = (
            [{"task_id": x["task_id"], "predict": [x["solution_code"]]} for x in rows]
            if reference
            else read_json(run / f"generations/{name}.json")
        )
        if len({g["task_id"] for g in generated}) != len(generated):
            raise ValueError("Duplicate generation task_id")
        generated = [g for g in generated if g["task_id"] in task_map]
        if {g["task_id"] for g in generated} != set(task_map) or len(generated) != len(rows):
            raise ValueError("Generation records do not match dataset")
        records = []
        for g in generated:
            row = task_map[g["task_id"]]
            if not row.get("valid", True) or not row.get("applicable", True):
                continue
            if not g["predict"]:
                raise ValueError(f"No samples for valid task {g['task_id']}")
            for index, code in enumerate(g["predict"]):
                results = {c: run_pro_test_class(config, row, code, c) for c in row["test_classes"]}
                outcomes = {c: test_answer(r) for c, r in results.items()}
                class_status = (
                    "class_success"
                    if all(v == "success" for v in outcomes.values())
                    else "class_partial_success"
                    if all(v in {"success", "partial_success"} for v in outcomes.values())
                    else "class_fail"
                )
                records.append(
                    {
                        "task_id": g["task_id"],
                        "sample_index": index,
                        "class_pass": class_status == "class_success",
                        "class_status": class_status,
                        "test_class_status": outcomes,
                        "test_class_results": results,
                    }
                )
            print(f"Evaluated {name} {g['task_id']}: {records[-1]['class_pass']}")
        path = run / f"evaluation/{name}.json"
        write_json(path, records)
        if reference and not all(r["class_pass"] for r in records):
            raise RuntimeError(f"Reference failures: inspect {path}")


def summarize_pairs(original, perturbed, ids, ks):
    def grouped(records):
        result = {}
        for record in records:
            result.setdefault(record["task_id"], []).append(record)
        return result

    a, b = grouped(original), grouped(perturbed)
    paired_ids = sorted(set(ids) & a.keys() & b.keys())
    result = {"paired_tasks": len(paired_ids)}
    for k in ks:
        left, right = [], []
        for task_id in paired_ids:
            x, y = a[task_id], b[task_id]
            if min(len(x), len(y)) < k:
                raise ValueError(f"Insufficient samples for pass@{k}: {task_id}")
            left.append(unbiased_pass_at_k(len(x), sum(r["class_pass"] for r in x), k))
            right.append(unbiased_pass_at_k(len(y), sum(r["class_pass"] for r in y), k))
        baseline = sum(left) / len(left) if left else None
        current = sum(right) / len(right) if right else None
        result.update(
            {
                f"original_c_pass_at_{k}": baseline,
                f"c_pass_at_{k}": current,
                f"absolute_drop_at_{k}": baseline - current if left else None,
            }
        )
    first = [
        (
            min(a[i], key=lambda r: r["sample_index"])["class_pass"],
            min(b[i], key=lambda r: r["sample_index"])["class_pass"],
        )
        for i in paired_ids
    ]
    passed = sum(x for x, _ in first)
    result["flip_rate"] = sum(x and not y for x, y in first) / passed if passed else None
    result["robust_pass_rate"] = sum(x and y for x, y in first) / len(first) if first else None
    result["improvement_rate"] = sum(not x and y for x, y in first) / len(first) if first else None
    return result


def metrics(config):
    """One row per condition, following official test-class Pass@k semantics."""
    run = artifact_dir(config)
    output = []
    baseline_path = run / "evaluation/original.json"
    baseline_records = read_json(baseline_path) if baseline_path.exists() else []
    for name in select(config, "all", original=True):
        path = run / f"evaluation/{name}.json"
        if not path.exists():
            continue
        rows = dataset_rows(config, name)
        records = read_json(path)
        selected_ids = {row["task_id"] for row in rows}
        records = [record for record in records if record["task_id"] in selected_ids]
        if any("class_status" not in r or "test_class_status" not in r for r in records):
            raise ValueError(
                f"{path} uses the old evaluator; rerun evaluation before calculating official metrics"
            )
        eligible = [r for r in rows if r.get("valid", True) and r.get("applicable", True)]
        by_task = {}
        for record in records:
            by_task.setdefault(record["task_id"], []).append(record)
        if set(by_task) != {r["task_id"] for r in eligible}:
            print(f"[汇总跳过] {name}: 现有评估记录未覆盖当前选定的 {len(eligible)} 条有效任务", flush=True)
            continue
        counts = {len(samples) for samples in by_task.values()}
        if len(counts) > 1:
            raise ValueError(f"{name}: unequal sample counts")
        sample_count = next(iter(counts), 0)
        summary = {
            "condition": name,
            "data_count": len(rows),
            "evaluated_count": len(eligible),
            "perturbation_success_count": sum(
                bool(r.get("changed")) and r.get("valid", True) for r in rows
            ),
            "invalid_count": sum(not r.get("valid", True) for r in rows),
            "partial_perturbation_count": sum(
                bool(r.get("metadata", {}).get("partial")) for r in rows
            ),
            # Counts refer to metadata observations, not a guarantee of semantic equivalence.
            "protected_change_observed_count": sum(
                "protected_changed" in r.get("metadata", {}) for r in rows
            ),
            "protected_unchanged_count": sum(
                r.get("metadata", {}).get("protected_changed") is False for r in rows
            ),
            "samples_per_task": sample_count,
        }
        for k in (1, 3, 5):
            class_success, class_partial, fun_success, fun_partial = [], [], [], []
            if sample_count >= k:
                for task_rows in by_task.values():
                    statuses = [r["class_status"] for r in task_rows]
                    class_success.append(
                        unbiased_pass_at_k(sample_count, statuses.count("class_success"), k)
                    )
                    class_partial.append(
                        unbiased_pass_at_k(
                            sample_count,
                            sum(x in {"class_success", "class_partial_success"} for x in statuses),
                            k,
                        )
                    )
                    classes = set(task_rows[0]["test_class_status"])
                    if any(set(r["test_class_status"]) != classes for r in task_rows):
                        raise ValueError("Inconsistent test-class lists between samples")
                    for test_class in classes:
                        answers = [r["test_class_status"][test_class] for r in task_rows]
                        fun_success.append(
                            unbiased_pass_at_k(sample_count, answers.count("success"), k)
                        )
                        fun_partial.append(
                            unbiased_pass_at_k(
                                sample_count,
                                sum(x in {"success", "partial_success"} for x in answers),
                                k,
                            )
                        )
            for label, values in (
                ("class_success", class_success),
                ("class_partial_success", class_partial),
                ("fun_success", fun_success),
                ("fun_partial_success", fun_partial),
            ):
                summary[f"{label}_pass_at_{k}"] = sum(values) / len(values) if values else None
                if label == "class_success" and k == 1:
                    pairs = summarize_pairs(baseline_records, records, by_task.keys(), [1])
                    baseline = pairs["original_c_pass_at_1"]
                    drop = pairs["absolute_drop_at_1"]
                    summary["paired_task_count"] = pairs["paired_tasks"]
                    summary["paired_original_class_success_pass_at_1"] = baseline
                    summary["absolute_drop"] = drop
                    summary["relative_drop"] = drop / baseline if baseline is not None and baseline != 0 else None
        # Equal sample counts are required above, so official average Pass@1
        # across samples is identical to the combinatorial Pass@1 here.
        for label in (
            "class_success",
            "class_partial_success",
            "fun_success",
            "fun_partial_success",
        ):
            summary[f"{label}_avg_pass_at_1"] = summary[f"{label}_pass_at_1"]
        output.append(summary)
    if not output:
        raise FileNotFoundError("No evaluation results found")
    path = run / "metrics/summary.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/classeval_pro.yaml")
    parser.add_argument("--limit", type=int, help="Override task count; 0 means all")
    parser.add_argument(
        "command",
        choices=["prepare", "perturb", "generate", "evaluate", "validate-reference", "metrics"],
    )
    parser.add_argument("--names", default="all")
    parser.add_argument("--condition", default="all")
    args = parser.parse_args()
    config = load_pro_config(args.config)
    if args.limit is not None:
        if args.limit < 0:
            parser.error("limit must be nonnegative")
        config["experiment"]["task_limit"] = args.limit
        config["experiment"]["run_id"] += f"_limit{args.limit}"
    if args.command == "prepare":
        print(prepare(config))
    elif args.command == "perturb":
        print(perturb(config, args.names))
    elif args.command == "generate":
        generate(config, args.condition)
    elif args.command == "evaluate":
        evaluate(config, args.condition)
    elif args.command == "validate-reference":
        evaluate(config, "original", reference=True)
    else:
        print(metrics(config))


if __name__ == "__main__":
    main()
