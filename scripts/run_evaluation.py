"""Click-to-run functional evaluation and robustness metrics.

PyCharm configuration:
  Script path: this file
  Interpreter: <repo>/.venv/Scripts/python.exe
  Working directory: repository root (optional)

Security note: generated Python is untrusted. For formal experiments, run this
script inside the repository's restricted Docker environment.
"""

from __future__ import annotations

import csv
from pathlib import Path

from classeval_perturbator.config import artifact_dir, load_config
from classeval_perturbator.evaluation import evaluate
from classeval_perturbator.metrics import calculate_metrics

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Reuse the existing original evaluation and evaluate only the new condition.
MODE = "full"
CONDITIONS = "recode_func_rename_synonym_substitution"


def main() -> None:
    config_path = PROJECT_ROOT / "configs" / f"{MODE}.yaml"
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    config = load_config(config_path)
    run_dir = artifact_dir(config)
    condition_names = [name.strip() for name in CONDITIONS.split(",") if name.strip()]

    baseline_evaluation = run_dir / "evaluation" / "original.json"
    if "original" not in condition_names and not baseline_evaluation.exists():
        raise FileNotFoundError(
            f"Original baseline evaluation not found: {baseline_evaluation}. "
            "Evaluate original once before perturbation-only conditions."
        )

    missing = [
        name
        for name in condition_names
        if not (run_dir / "generations" / f"{name}.json").exists()
    ]
    if missing:
        raise FileNotFoundError(
            "Generate these conditions before evaluation: " + ", ".join(missing)
        )

    print("=" * 72)
    print("ClassEval functional evaluation")
    print(f"Mode       : {MODE}")
    print(f"Conditions : {CONDITIONS}")
    print(f"Input      : {run_dir / 'generations'}")
    print(f"Test output: {run_dir / 'evaluation'}")
    print("=" * 72)

    evaluation_files = evaluate(config, CONDITIONS)
    metrics_file = calculate_metrics(config)

    print("\nEvaluation completed:")
    for path in evaluation_files:
        print(f"  {path}")

    print(f"\nMetrics: {metrics_file}\n")
    with metrics_file.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        print(
            f"[METRIC] condition={row['condition']} "
            f"C-Pass@1={float(row['c_pass_at_1']):.4f} "
            f"M-Pass@1={float(row['m_pass_at_1']):.4f} "
            f"FlipRate={float(row['flip_rate']):.4f}"
        )


if __name__ == "__main__":
    main()

