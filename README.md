# ClassEval-Perturbator

ClassEval-Perturbator evaluates the robustness of API-based class-level code
generation under NLPerturbator, the ten NL-Augmenter transformations, and the
six function-name transformations used by robustextended. Every
condition starts from the same original ClassEval task; transformations are
never chained, except for the upstream composite conditions C1/C2/C3.

## Demo pipeline

```text
ClassEval JSON
  -> protected natural-language perturbation
  -> API generation of a complete Python class
  -> ClassEval unittest execution
  -> functional and paired robustness metrics
```

The demo defaults to the first three tasks, greedy generation, one sample per
task, and all 37 registered conditions (18 NLPerturbator single
transformations, three upstream composites C1/C2/C3, and ten NL-Augmenter
transformations, plus six function-name transformations).

## Requirements

- Python 3.10 or 3.11 is recommended. Python 3.12+ may not be compatible with
  every NLPerturbator dependency.
- A local NLPerturbator checkout containing `perturbator/`.
- A local robustextended checkout containing `nlaugmenter/`.
- An OpenAI-compatible code-generation API.
- The LLM-based NLPerturbator transformations also require their own API
  credentials. They may share the same endpoint.

## Setup on Windows

```powershell
cd F:\data\code\lab\ClassEval-Perturbator
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install -e ".[dev,nlaugmenter]"

Copy-Item .env.example .env
# Edit .env before continuing.

.\scripts\bootstrap.ps1
```

If NLTK data or the spaCy model is missing:

```powershell
python -m nltk.downloader wordnet omw-1.4 averaged_perceptron_tagger
python -m spacy download en_core_web_sm
```

## Run each stage

```powershell
classeval-perturbator --config configs/demo.yaml prepare
classeval-perturbator --config configs/demo.yaml perturb --names all
classeval-perturbator --config configs/demo.yaml generate --condition all
classeval-perturbator --config configs/demo.yaml evaluate --condition all
classeval-perturbator --config configs/demo.yaml metrics
```

To run only dataset transformation (no code-generation API calls and no test
execution), use the PowerShell wrapper:

```powershell
# First 3 tasks, all perturbations
.\scripts\run_perturbations.ps1 -Mode demo -Names all

# All 100 tasks, all perturbations. The two R1-based transformations make
# paid API calls, so verify .env first.
.\scripts\run_perturbations.ps1 -Mode full -Names all

# A free deterministic smoke test
.\scripts\run_perturbations.ps1 -Mode demo -Names extra_space_among_words

# Run one migrated NL-Augmenter condition
.\scripts\run_perturbations.ps1 -Mode demo -Names recode_whitespace

# Run one migrated function-name condition
.\scripts\run_perturbations.ps1 -Mode demo -Names recode_func_rename_camel_case
```

The Robustness Extended transformations all use the `recode_` prefix. The
prefix is retained in perturbed-dataset filenames, generation/evaluation
filenames, and the `condition` and `perturbator` metadata fields. Original
NLPerturbator conditions keep their existing unprefixed names. Back translation
uses a separate `classeval-recode-bt` Conda environment pinned to Python 3.10,
PyTorch 1.12.1, and Transformers 4.21.1 so its decoding behavior matches
Robustness Extend. Run the configured full back-translation job with:

```powershell
.\scripts\run_back_translation_legacy.ps1
```

The two optional `RECODE_BT_*_MODEL` variables in `.env` may point at local
WMT19 snapshot directories. The other nine transformations remain available in
the normal project environment and do not eagerly load the translation models.

The six `recode_func_rename_*` conditions rename all safely transformable
non-dunder methods consistently across the class skeleton, internal calls,
metadata, and condition-specific tests. They do not rename class names,
parameters, or Python magic methods.

## Edit perturbation parameters

Inspect or safely modify `configs/perturbators.yaml` with:

```powershell
python scripts/edit_perturbation_config.py --list
python scripts/edit_perturbation_config.py --show synonym_substitution

python scripts/edit_perturbation_config.py `
  --set synonym_substitution.prob=0.30 `
  --set rephrasing_sentence.times=2

# Validate without writing
python scripts/edit_perturbation_config.py `
  --set char_deletion.prob=0.10 `
  --dry-run
```

Or run all stages:

```powershell
classeval-perturbator --config configs/demo.yaml run-demo
```

For click-to-run code generation in PyCharm, run:

```text
scripts/run_generation.py
```

It defaults to the first three tasks and the `original` plus
`synonym_substitution` conditions (six code-generation API calls). Change the
`MODE` and `CONDITIONS` constants at the top of the script for full runs.

After generation, click-run the matching evaluation script:

```text
scripts/run_evaluation.py
```

It executes the ClassEval tests for the configured conditions and then writes
paired functional/robustness metrics to `artifacts/<run_id>/metrics/summary.csv`.

To run all 100 tasks, change `experiment.task_limit` in `configs/demo.yaml`
from `3` to `null`. The original condition is generated once and reused as the
baseline for every perturbation.

## Artifacts

Each run is stored under `artifacts/<run_id>/`:

```text
datasets/original.jsonl
datasets/perturbed/<condition>.jsonl
generations/<condition>.json
evaluation/<condition>.json
metrics/summary.csv
```

Perturbed records retain `changed`, `valid`, validation errors, protected
identifiers, original skeleton, and perturbed skeleton. Invalid transformations
are not sent to the generation API.

Successful R1-based perturbation calls print one concise line without exposing
the API key, for example:

```text
[LLM API OK] perturbator=rephrasing_sentence model=deepseek-ai/DeepSeek-R1 chars=86 output='...'
```

## Metrics

The summary contains:

- `C-Pass@k`: complete-class functional correctness;
- `M-Pass@1`: method-test correctness for diagnosis;
- partial class success;
- absolute and relative C-Pass@1 drop;
- paired flip rate (`original pass -> perturbed fail`);
- robust pass rate (`original pass & perturbed pass`);
- improvement rate (`original fail -> perturbed pass`);
- perturbation coverage and validity counts.

With `n_samples: 1`, only Pass@1 is meaningful. Increase `n_samples` and add
`3`/`5` to `metrics.pass_at_k` for nucleus-sampling experiments.

## Security

The built-in evaluator uses a fresh temporary directory, Python isolated mode,
and a timeout, but this is **not a complete sandbox**. Model-generated code is
untrusted. For a formal experiment, run evaluation inside a locked-down Docker
container with networking disabled, a non-root user, CPU/memory/process limits,
and no writable host mounts except the artifact directory.

## Experimental validity

- The LLM receives only the class skeleton. Tests and `solution_code` are never
  included in the prompt.
- Class/method/parameter identifiers, signatures, imports, and examples are
  protected during perturbation.
- Report all-task metrics and changed-only metrics separately in the final
  study; unchanged tasks otherwise dilute perturbation effects.
- Pin the exact ClassEval and NLPerturbator commits in the run manifest before
  collecting paper results.

