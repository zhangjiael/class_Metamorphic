# Build Note — ClassEval function rename migration

| Rung | Feature | Acceptance check (ONE command) | Tier | Status |
|------|---------|-------------------------------|------|--------|
| F0 | Function-rename spine: task → renamed dataset row | `.venv\Scripts\python.exe -m pytest tests/test_func_rename.py -q -k camel` | MUST | ✅ |
| F1 | Six deterministic rename recipes and collision validation | `.venv\Scripts\python.exe -m pytest tests/test_func_rename.py -q` | MUST | ✅ |
| F2 | Config/pipeline integration and condition-specific evaluation | `.venv\Scripts\python.exe -m pytest tests/test_func_rename_integration.py -q` | MUST | ✅ |
| F3 | Full regression and lint suite | `.venv\Scripts\python.exe -m pytest -q && .venv\Scripts\python.exe -m ruff check src tests` | MUST | ✅ |

## Run record

Base state has no Git commit, so rung commits are unavailable and no repository will be initialized.

- F0: acceptance exited 0; 3 tests passed. Artifact is an in-memory normalized row with `method_rename_map`, renamed skeleton, tests, and metadata.
- F1: acceptance exited 0; 7 tests passed. Five NL-Augmenter-backed recipes and CamelCase share deterministic identifier/collision validation.
- F2: acceptance exited 0; 3 tests passed. Existing conditions retain the original task map; only `family: func_rename` evaluates renamed tests.
- F3: acceptance exited 0; 40 tests passed and Ruff reported no findings. Six full 100-task perturbation artifacts were generated and audited with zero invalid identifiers, collisions, dunder renames, missing renamed declarations, or test syntax errors.
- Reference-solution smoke: 94/94 tasks whose optional dependencies are installed passed their renamed tests. Six tasks could not start because this environment lacks pandas, openpyxl, gensim, Pillow, or PyPDF2; all six failed at import before test execution.
- Sweep round 1 found seven undeclared semantic choices and three stale rows. The ledger now declares the retained choices; structured-reference rewriting, malformed/no-target skeleton fallback, mixed-case preservation, and artifact schema compatibility were corrected and regression-tested.
- Sweep round 2 found two remaining semantic receiver/callback gaps and one metadata-interface declaration gap. All were added to the ledger and fixed. The balanced-effort two-round sweep budget is exhausted; the post-round-2 fixes were verified by the executor with 42 tests, Ruff, regenerated artifacts, targeted ClassEval_8/33/36 checks, and the 94-task runnable reference-solution smoke.

## Deferred

- Cross-language function renaming is outside this Python ClassEval migration.
- Mixed function-name plus docstring perturbations are separate experimental conditions.

## Blockers

None.

