"""Retry only invalid declarative-to-interrogative records.

Run this script before ``scripts/run_generation.py`` when the strict paired
dataset check reports invalid ``declarative_to_interrogative`` tasks. Existing
valid records are preserved; only invalid task IDs invoke the perturbation API.
"""

from __future__ import annotations

from pathlib import Path

from classeval_perturbator.config import artifact_dir, load_config, load_perturbator_config
from classeval_perturbator.dataset import load_classeval
from classeval_perturbator.io_utils import read_jsonl, write_jsonl
from classeval_perturbator.perturb import load_operator, perturb_task

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "configs" / "full.yaml"
PERTURBATOR = "declarative_to_interrogative"
RETRY_ATTEMPTS = 3


def main() -> None:
    config = load_config(CONFIG_PATH)
    path = artifact_dir(config) / "datasets" / "perturbed" / f"{PERTURBATOR}.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"Perturbed dataset not found: {path}")

    rows = read_jsonl(path)
    invalid_ids = {row["task_id"] for row in rows if not row.get("valid", True)}
    if not invalid_ids:
        print(f"[RETRY] all {len(rows)} {PERTURBATOR} records are already valid")
        return

    print(f"[RETRY] invalid tasks: {', '.join(sorted(invalid_ids))}")
    tasks = {task["task_id"]: task for task in load_classeval(config)}
    definitions = load_perturbator_config(config)
    operator = load_operator(config, PERTURBATOR)
    base_seed = int(config["experiment"].get("seed", 42))
    protect_examples = bool(config["perturbation"].get("protect_examples", True))

    replacements = {}
    for task_id in sorted(invalid_ids):
        replacements[task_id] = perturb_task(
            tasks[task_id],
            PERTURBATOR,
            operator,
            definitions[PERTURBATOR] or {},
            base_seed,
            protect_examples,
            RETRY_ATTEMPTS,
        )
        row = replacements[task_id]
        print(
            f"[RETRY RESULT] task={task_id} valid={row['valid']} "
            f"changed={row['changed']} errors={len(row['validation_errors'])}"
        )

    updated = [replacements.get(row["task_id"], row) for row in rows]
    write_jsonl(path, updated)
    remaining = [row["task_id"] for row in updated if not row.get("valid", True)]
    if remaining:
        raise RuntimeError("Still invalid after retry: " + ", ".join(remaining))
    print(f"[RETRY OK] all {len(updated)} {PERTURBATOR} records are valid: {path}")


if __name__ == "__main__":
    main()
