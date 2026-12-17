from pathlib import Path

import yaml

from classeval_perturbator.perturb import _numeric_literals, _quoted_literals, perturb_text


def test_quoted_literals_ignore_apostrophes_in_words():
    text = 'Return the user\'s value from "/api" or \'fallback\'.'

    assert _quoted_literals(text) == ['"/api"', "'fallback'"]


def test_numeric_literals_only_extract_standalone_constants():
    text = "Accept 0 or 1, clamp to 255, use 6.25, but preserve F1 and value2."

    assert _numeric_literals(text) == ["0", "1", "255", "6.25"]


def test_perturb_text_retries_when_numeric_constant_changes():
    results = iter(["Clamp the value to 525.", "Clamp this value to 255."])
    original = '\"\"\"\nClamp the value to 255.\n\"\"\"'

    changed, warnings = perturb_text(
        original,
        [],
        lambda text: next(results),
        {},
        seed=42,
        protect_examples=True,
        max_attempts=2,
        protect_code_contract=True,
    )

    assert changed == '\"\"\"\nClamp this value to 255.\n\"\"\"'
    assert warnings == []


def test_perturb_text_retries_when_quoted_literal_changes():
    results = iter(['Call " /api ".', 'Invoke "/api".'])
    original = '\"\"\"\nCall "/api".\n\"\"\"'

    changed, warnings = perturb_text(
        original,
        [],
        lambda text: next(results),
        {},
        seed=42,
        protect_examples=True,
        max_attempts=2,
        protect_quoted_literals=True,
    )

    assert changed == '\"\"\"\nInvoke "/api".\n\"\"\"'
    assert warnings == []


def test_recode_contract_retries_when_self_reference_changes():
    results = iter(["Update selves.radius.", "Change self.radius."])
    original = '\"\"\"\nUpdate self.radius.\n\"\"\"'

    changed, warnings = perturb_text(
        original,
        [],
        lambda text: next(results),
        {},
        seed=42,
        protect_examples=True,
        max_attempts=2,
        protect_code_contract=True,
    )

    assert changed == '\"\"\"\nChange self.radius.\n\"\"\"'
    assert warnings == []


def test_original_conditions_keep_existing_numeric_behavior():
    original = '\"\"\"\nClamp the value to 255.\n\"\"\"'

    changed, warnings = perturb_text(
        original,
        [],
        lambda text: "Clamp the value to 525.",
        {},
        seed=42,
        protect_examples=True,
        max_attempts=1,
    )

    assert changed == '\"\"\"\nClamp the value to 525.\n\"\"\"'
    assert warnings == []


def test_all_recode_conditions_protect_quoted_literals():
    config_path = Path(__file__).parents[1] / "configs" / "perturbators.yaml"
    definitions = yaml.safe_load(config_path.read_text(encoding="utf-8"))["perturbators"]
    recode_definitions = {
        name: definition
        for name, definition in definitions.items()
        if name.startswith("recode_") and definition.get("family") == "nlaugmenter"
    }

    assert len(recode_definitions) == 10
    assert all(
        definition.get("protect_quoted_literals") is True
        for definition in recode_definitions.values()
    )
