from pathlib import Path

import pytest

from classeval_perturbator.nlaugmenter_adapter import load_nlaugmenter_operator
from classeval_perturbator.perturb import _operator_parameters, load_operator


def test_operator_parameters_preserve_existing_configs():
    assert _operator_parameters({"prob": 0.15}) == {"prob": 0.15}


def test_operator_parameters_remove_only_adapter_metadata():
    definition = {
        "family": "nlaugmenter",
        "class_name": "ChangeCharCase",
        "max_attempts": 1,
        "prob": 0.35,
        "protected_terms": ["class"],
        "protect_quoted_literals": True,
    }
    assert _operator_parameters(definition) == {"prob": 0.35}


def test_existing_operator_loader_path_is_unchanged(monkeypatch, tmp_path):
    package = tmp_path / "perturbator"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "example.py").write_text(
        "def perturbate(text, **kwargs):\n    return text + ' changed'\n",
        encoding="utf-8",
    )
    config = {"paths": {"nlperturbator_root": str(tmp_path)}}
    monkeypatch.syspath_prepend(str(tmp_path))

    operator = load_operator(config, "example", {"prob": 0.1})

    assert operator("text") == "text changed"


def test_nlaugmenter_operator_uses_seed_and_first_output(monkeypatch, tmp_path):
    package = tmp_path / "nlaugmenter"
    transformation = package / "transformations" / "change_char_case"
    transformation.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (transformation / "__init__.py").write_text("", encoding="utf-8")
    (transformation / "transformation.py").write_text(
        "instances = 0\n"
        "class ChangeCharCase:\n"
        "    def __init__(self, seed=0, prob=0):\n"
        "        global instances\n"
        "        instances += 1\n"
        "        self.instance = instances\n"
        "        self.seed = seed\n"
        "        self.prob = prob\n"
        "    def generate(self, text):\n"
        "        return [f'{text}:{self.seed}:{self.prob}:{self.instance}', 'ignored']\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(__import__("sys").modules, "nlaugmenter", raising=False)
    monkeypatch.delitem(
        __import__("sys").modules,
        "nlaugmenter.transformations.change_char_case.transformation",
        raising=False,
    )
    config = {"paths": {"nlaugmenter_root": str(tmp_path)}}

    operator = load_nlaugmenter_operator(config, "ChangeCharCase")

    assert operator("hello", seed=7, prob=0.35) == "hello:7:0.35:1"
    assert operator("again", seed=9, prob=0.35) == "again:9:0.35:1"


def test_nlaugmenter_root_is_checked_lazily():
    config = {"paths": {"nlaugmenter_root": "${NLAUGMENTER_ROOT}"}}
    with pytest.raises(RuntimeError, match="NLAUGMENTER_ROOT"):
        load_nlaugmenter_operator(config, "WhitespacePerturbation")


def test_unknown_nlaugmenter_class_is_rejected(tmp_path: Path):
    config = {"paths": {"nlaugmenter_root": str(tmp_path)}}
    with pytest.raises(ValueError, match="Unsupported"):
        load_nlaugmenter_operator(config, "UnknownTransformation")


def test_back_translation_uses_robustextended_generate(monkeypatch, tmp_path: Path):
    package = tmp_path / "nlaugmenter"
    transformation = package / "transformations" / "back_translation"
    transformation.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (transformation / "__init__.py").write_text("", encoding="utf-8")
    (transformation / "transformation.py").write_text(
        "class BackTranslation:\n"
        "    def __init__(self, seed=0, **kwargs):\n"
        "        self.seed = seed\n"
        "    def generate(self, text):\n"
        "        return [f'robustextended:{text}:{self.seed}']\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(__import__("sys").modules, "nlaugmenter", raising=False)
    monkeypatch.delitem(
        __import__("sys").modules,
        "nlaugmenter.transformations.back_translation.transformation",
        raising=False,
    )
    config = {"paths": {"nlaugmenter_root": str(tmp_path)}}

    operator = load_nlaugmenter_operator(config, "BackTranslation")

    assert operator("hello", seed=7) == "robustextended:hello:7"
