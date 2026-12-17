from classeval_perturbator.generation import extract_code


def test_extract_fenced_code():
    assert extract_code("```python\nclass A:\n    pass\n```") == "class A:\n    pass"


def test_extract_plain_code():
    assert extract_code("class A:\n    pass") == "class A:\n    pass"

