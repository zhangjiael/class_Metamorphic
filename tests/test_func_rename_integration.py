import json
from pathlib import Path

import yaml

from classeval_perturbator import evaluation
from classeval_perturbator.io_utils import write_jsonl

FUNC_RENAME_CONDITIONS = {
    "recode_func_rename_camel_case",
    "recode_func_rename_keyboard_typo",
    "recode_func_rename_swap_characters",
    "recode_func_rename_change_char_case",
    "recode_func_rename_inflectional_variation",
    "recode_func_rename_synonym_substitution",
}


def test_config_registers_six_function_rename_conditions():
    path = Path(__file__).parents[1] / "configs" / "perturbators.yaml"
    definitions = yaml.safe_load(path.read_text(encoding="utf-8"))["perturbators"]

    actual = {
        name for name, definition in definitions.items() if definition.get("family") == "func_rename"
    }

    assert actual == FUNC_RENAME_CONDITIONS


def test_evaluation_uses_renamed_test_only_for_function_rename(
    monkeypatch, tmp_path
):
    condition = "recode_func_rename_camel_case"
    run_dir = tmp_path / "run"
    dataset = run_dir / "datasets" / "perturbed" / f"{condition}.jsonl"
    generation = run_dir / "generations" / f"{condition}.json"
    renamed_task = {
        "task_id": "task",
        "test": "RENAMED_TEST",
        "test_classes": ["RenamedTest"],
        "methods_info": [{"test_class": "RenamedTest"}],
    }
    write_jsonl(dataset, [renamed_task])
    generation.parent.mkdir(parents=True)
    generation.write_text(
        json.dumps(
            [
                {
                    "task_id": "task",
                    "condition": condition,
                    "changed": True,
                    "valid": True,
                    "predict": ["class Example: pass"],
                }
            ]
        ),
        encoding="utf-8",
    )
    config = {"evaluation": {}, "paths": {}, "experiment": {}}
    monkeypatch.setattr(evaluation, "artifact_dir", lambda config: run_dir)
    monkeypatch.setattr(
        evaluation,
        "load_perturbator_config",
        lambda config: {condition: {"family": "func_rename"}},
    )
    monkeypatch.setattr(
        evaluation,
        "load_classeval",
        lambda config: [{"task_id": "task", "test": "ORIGINAL_TEST"}],
    )
    seen = []
    monkeypatch.setattr(
        evaluation,
        "_run_test_class",
        lambda config, task, code, test_class: (
            seen.append(task["test"]) or {"passed": True, "status": "passed", "detail": ""}
        ),
    )

    evaluation.evaluate(config, condition)

    output = json.loads((run_dir / "evaluation" / f"{condition}.json").read_text())
    assert output[0]["task_id"] == "task"
    assert seen == ["RENAMED_TEST"]


def test_legacy_evaluation_keeps_original_task_map(monkeypatch, tmp_path):
    condition = "recode_whitespace"
    run_dir = tmp_path / "run"
    generation = run_dir / "generations" / f"{condition}.json"
    generation.parent.mkdir(parents=True)
    generation.write_text(
        json.dumps(
            [
                {
                    "task_id": "task",
                    "condition": condition,
                    "changed": True,
                    "valid": True,
                    "predict": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    original = {
        "task_id": "task",
        "test": "ORIGINAL_TEST",
        "test_classes": [],
        "methods_info": [],
    }
    config = {"evaluation": {}, "paths": {}, "experiment": {}}
    monkeypatch.setattr(evaluation, "artifact_dir", lambda config: run_dir)
    monkeypatch.setattr(
        evaluation,
        "load_perturbator_config",
        lambda config: {condition: {"family": "nlaugmenter"}},
    )
    monkeypatch.setattr(evaluation, "load_classeval", lambda config: [original])

    evaluation.evaluate(config, condition)

    output = json.loads((run_dir / "evaluation" / f"{condition}.json").read_text())
    assert output[0]["task_id"] == "task"
