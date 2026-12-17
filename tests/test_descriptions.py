from classeval_perturbator.descriptions import (
    build_description_manifest,
    extracted_text,
    split_transformable_description,
)
from classeval_perturbator.perturb import clean_llm_output, perturb_text

METHOD_DESCRIPTION = '''def calculate(self, height):
        """
        Calculate the area from self.radius and height.
        Keep this second explanatory sentence.
        :param height: height of the cylinder, float
        :return: area of the cylinder, float
        >>> calculator.calculate(3)
        12.0
        """'''


def test_extracts_only_functional_prose():
    prefix, mutable, suffix = split_transformable_description(METHOD_DESCRIPTION)

    assert "def calculate" in prefix
    assert "Calculate the area" in mutable
    assert "Keep this second" in mutable
    assert ":param" not in mutable
    assert ":return:" not in mutable
    assert ":param height:" in suffix
    assert ":return:" in suffix
    assert ">>> calculator.calculate(3)" in suffix


def test_extracted_text_is_clean_and_dedented():
    assert extracted_text(METHOD_DESCRIPTION) == (
        "Calculate the area from self.radius and height.\nKeep this second explanatory sentence."
    )


def test_perturbation_preserves_parameters_returns_examples_and_whitespace():
    seen = []

    def operator(text, seed):
        seen.append((text, seed))
        return text.replace("Calculate", "Compute")

    changed, errors = perturb_text(
        METHOD_DESCRIPTION,
        identifiers=["height", "calculate"],
        operator=operator,
        parameters={},
        seed=42,
        protect_examples=True,
        max_attempts=1,
    )

    assert errors == []
    assert seen == [
        (
            (
                "Calculate the area from self.radius and height.\n"
                "        Keep this second explanatory sentence."
            ),
            42,
        )
    ]
    assert "Compute the area" in changed
    assert ":param height: height of the cylinder, float" in changed
    assert ":return: area of the cylinder, float" in changed
    assert ">>> calculator.calculate(3)" in changed


def test_clean_llm_output_removes_known_wrappers():
    assert clean_llm_output("[modified prompt] Can you calculate the area?") == (
        "Can you calculate the area?"
    )
    assert clean_llm_output('The rephrased sentence is: "Compute the area."') == (
        "Compute the area."
    )
    assert (
        clean_llm_output(
            "Here is the rephrased sentence: This class serves as a student assessment system."
        )
        == "This class serves as a student assessment system."
    )
    assert (
        clean_llm_output(
            "Here is a rephrased version of your sentence while preserving its exact meaning:"
            "\n\nThis class computes several areas."
        )
        == "This class computes several areas."
    )


def test_perturb_text_retries_transient_operator_failure():
    calls = 0

    def flaky_operator(text):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("temporary failure")
        return text.replace("Calculate", "Compute")

    changed, errors = perturb_text(
        METHOD_DESCRIPTION,
        identifiers=[],
        operator=flaky_operator,
        parameters={},
        seed=42,
        protect_examples=True,
        max_attempts=3,
    )

    assert "Compute the area" in changed
    assert errors == []
    assert calls == 2


def test_perturb_text_protects_domain_terms_and_quoted_literals():
    description = '''def winner(self):
        """
        Return the class winner, either "X" or "O".
        :return: winner, str
        """'''
    calls = []

    def operator(text, seed):
        calls.append(seed)
        if seed == 42:
            return text.replace("class", "course").replace('"X"', '"adam"')
        return text.replace("winner", "victor")

    changed, errors = perturb_text(
        description,
        identifiers=[],
        operator=operator,
        parameters={},
        seed=42,
        protect_examples=True,
        max_attempts=2,
        protected_terms=["class"],
        protect_quoted_literals=True,
    )

    assert errors == []
    assert calls == [42, 43]
    assert 'class victor, either "X" or "O"' in changed


def test_clean_llm_output_rejects_refusal():
    try:
        clean_llm_output("I'm sorry, but I cannot rephrase an empty sentence.")
    except ValueError as exc:
        assert "refusal or meta" in str(exc)
    else:
        raise AssertionError("refusal response should have been rejected")


def test_description_manifest_contains_only_sent_prose():
    tasks = [
        {
            "task_id": "ClassEval_0",
            "class_name": "AreaCalculator",
            "class_description": '    """\n    Calculate areas.\n    """\n',
            "methods_info": [
                {"method_name": "calculate", "method_description": METHOD_DESCRIPTION}
            ],
        }
    ]

    manifest = build_description_manifest(tasks)

    assert manifest[0]["class_description"] == "Calculate areas."
    assert manifest[0]["methods"][0]["description"].startswith("Calculate the area")
    assert ":param" not in manifest[0]["methods"][0]["description"]
