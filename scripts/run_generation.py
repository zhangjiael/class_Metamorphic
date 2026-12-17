"""Click-to-run API generation for ClassEval-Perturbator.

PyCharm configuration:
  Script path: this file
  Interpreter: <repo>/.venv/Scripts/python.exe
  Working directory: repository root (optional; this script resolves it itself)
"""

from __future__ import annotations

from pathlib import Path

from classeval_perturbator.config import (
    artifact_dir,
    load_config,
    load_perturbator_config,
)
from classeval_perturbator.generation import generate
from classeval_perturbator.io_utils import read_jsonl

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Edit only these two values when switching experiments.
# ---------------------------------------------------------------------------

# Full ClassEval: all 100 tasks.
MODE = "full"

# Reuse the existing 100-task original baseline. Generate only the new
# perturbation condition so the baseline remains identical across experiments.
CONDITIONS = "recode_func_rename_synonym_substitution"

# Do not silently produce an unequal paired dataset when transformed rows are invalid.
REQUIRE_ALL_TASKS_VALID = True


def main() -> None:
    config_path = PROJECT_ROOT / "configs" / f"{MODE}.yaml"
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    config = load_config(config_path)
    run_dir = artifact_dir(config)
    generation_dir = run_dir / "generations"
    baseline_path = generation_dir / "original.json"
    if "original" not in CONDITIONS.split(",") and not baseline_path.exists():
        raise FileNotFoundError(
            f"Original baseline generation not found: {baseline_path}. "
            "Generate original once before perturbation-only conditions."
        )
    task_count = config["experiment"].get("task_limit") or 100
    condition_count = (
        1 + len(load_perturbator_config(config))
        if CONDITIONS == "all"
        else len(CONDITIONS.split(","))
    )
    maximum_calls = task_count * condition_count * int(
        config["generation"].get("n_samples", 1)
    )

    if REQUIRE_ALL_TASKS_VALID:
        invalid_by_condition: dict[str, list[str]] = {}
        for condition in CONDITIONS.split(","):
            condition = condition.strip()
            dataset_path = (
                run_dir / "datasets" / "original.jsonl"
                if condition == "original"
                else run_dir / "datasets" / "perturbed" / f"{condition}.jsonl"
            )
            if not dataset_path.exists():
                raise FileNotFoundError(f"Dataset not found: {dataset_path}")
            invalid = [row["task_id"] for row in read_jsonl(dataset_path) if not row["valid"]]
            if invalid:
                invalid_by_condition[condition] = invalid
        if invalid_by_condition:
            details = "; ".join(
                f"{condition}: {', '.join(task_ids)}"
                for condition, task_ids in invalid_by_condition.items()
            )
            raise RuntimeError(
                "Cannot generate the selected paired condition because invalid "
                f"perturbations remain ({details}). Retry or repair them first."
            )

    print("=" * 72)
    print("ClassEval code generation")
    print(f"Mode       : {MODE}")
    print(f"Conditions : {CONDITIONS}")
    print(f"Tasks      : {task_count}")
    print(f"Max calls  : {maximum_calls}")
    print(f"Output     : {generation_dir}")
    print("=" * 72)

    outputs = generate(config, CONDITIONS)

    print("\nGeneration completed:")
    for output in outputs:
        print(f"  {output}")


if __name__ == "__main__":
    main()

