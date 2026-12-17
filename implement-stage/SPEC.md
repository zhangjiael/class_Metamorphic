# SPEC — ClassEval function rename migration

## Target

Migrate the six Robustness Extend `func_rename` recipes into the ClassEval class-level perturbation, generation, and evaluation pipeline without changing existing perturbation behavior.

## Inputs

- Normalized ClassEval tasks (`skeleton`, `methods_info`, `test`).
- Existing local NL-Augmenter operators.
- Experiment seed and perturbator configuration.

## Outputs

- Six `recode_func_rename_*` JSONL datasets under the existing perturbed dataset directory.
- Each row keeps the current schema and adds `method_rename_map`.
- Existing generation and metrics artifacts remain unchanged in shape.

## Success command

`\.venv\Scripts\python.exe -m pytest -q && \.venv\Scripts\python.exe -m ruff check src tests`

## Base commit

`none (repository has no commits)`

## Scope cuts

- Python ClassEval only.
- No class-name or parameter-name perturbation.
- No method-renaming combinations with docstring perturbations in one condition.

