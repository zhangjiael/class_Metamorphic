from __future__ import annotations

import ast
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .config import artifact_dir, load_perturbator_config
from .dataset import load_classeval
from .io_utils import read_json, read_jsonl, write_json


def _conditions(config: dict[str, Any], condition: str) -> list[str]:
    if condition == "all":
        return ["original", *load_perturbator_config(config).keys()]
    return [part.strip() for part in condition.split(",") if part.strip()]


def _test_source(task: dict[str, Any], code: str, test_class: str) -> str:
    imports = "\n".join(task.get("import_statement", []))
    return f"""{imports}
{code}

{task['test']}

if __name__ == '__main__':
    import sys
    import unittest
    suite = unittest.defaultTestLoader.loadTestsFromTestCase({test_class})
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
"""


def _run_test_class(
    config: dict[str, Any], task: dict[str, Any], code: str, test_class: str
) -> dict[str, Any]:
    source = _test_source(task, code, test_class)
    try:
        ast.parse(source)
    except SyntaxError as exc:
        return {"passed": False, "status": "syntax_error", "detail": str(exc)}

    with tempfile.TemporaryDirectory(prefix="classeval_perturbator_") as directory:
        path = Path(directory) / "candidate_test.py"
        path.write_text(source, encoding="utf-8")
        try:
            completed = subprocess.run(
                [config["evaluation"].get("python_executable", "python"), "-I", str(path)],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=float(config["evaluation"].get("timeout_seconds", 10)),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"passed": False, "status": "timeout", "detail": "test timed out"}
    detail = (completed.stdout + "\n" + completed.stderr)[-4000:]
    if completed.returncode == 0:
        return {"passed": True, "status": "passed", "detail": detail}
    status = "assertion_failure" if "FAIL:" in detail else "runtime_error"
    return {"passed": False, "status": status, "detail": detail}


def evaluate(config: dict[str, Any], condition: str = "all") -> list[Path]:
    run_dir = artifact_dir(config)
    definitions = load_perturbator_config(config)
    original_task_map = {task["task_id"]: task for task in load_classeval(config)}
    outputs: list[Path] = []
    for name in _conditions(config, condition):
        definition = definitions.get(name, {})
        if definition.get("family") == "func_rename":
            dataset_path = run_dir / "datasets" / "perturbed" / f"{name}.jsonl"
            task_map = {task["task_id"]: task for task in read_jsonl(dataset_path)}
        else:
            # Preserve the existing evaluation path for original, NLPerturbator,
            # and NL-Augmenter conditions byte-for-byte.
            task_map = original_task_map
        generations = read_json(run_dir / "generations" / f"{name}.json")
        records: list[dict[str, Any]] = []
        for generated in generations:
            task = task_map[generated["task_id"]]
            method_classes = {
                method.get("test_class")
                for method in task.get("methods_info", [])
                if method.get("test_class")
            }
            predictions = generated.get("predict", [])
            if not predictions:
                predictions = [""]
            for sample_index, code in enumerate(predictions):
                class_results = {
                    test_class: _run_test_class(config, task, code, test_class)
                    for test_class in task.get("test_classes", [])
                }
                class_pass = bool(class_results) and all(
                    result["passed"] for result in class_results.values()
                )
                method_results = [
                    result
                    for test_class, result in class_results.items()
                    if test_class in method_classes
                ]
                records.append(
                    {
                        "task_id": task["task_id"],
                        "condition": name,
                        "sample_index": sample_index,
                        "changed": generated.get("changed", False),
                        "valid": generated.get("valid", True),
                        "class_pass": class_pass,
                        "partial_class_pass": any(
                            result["passed"] for result in class_results.values()
                        ),
                        "method_passed": sum(result["passed"] for result in method_results),
                        "method_total": len(method_results),
                        "test_class_results": class_results,
                    }
                )
                print(
                    f"[TEST OK] condition={name} task={task['task_id']} "
                    f"sample={sample_index + 1} class_pass={class_pass} "
                    f"methods={sum(result['passed'] for result in method_results)}/"
                    f"{len(method_results)}"
                )
        output = run_dir / "evaluation" / f"{name}.json"
        write_json(output, records)
        outputs.append(output)
    return outputs

