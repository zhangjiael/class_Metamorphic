import copy
import json
import random
from types import SimpleNamespace

import pytest

from classeval_perturbator import pro
from classeval_perturbator.pro_markdown import perturb_markdown_task, purpose_spans

SPEC = """# Class Name
`Counter`
# Purpose
Maintains a simple counter.
# Fields
- `value` (int): Current value.
# Methods
## `add(amount)`
- **Purpose**: Adds `amount` to the current value only if positive.
- **Parameters**: `amount` (int) - The increment.
- **Returns**: `int` - New value.
- **Example**:
```python
# Purpose
# Methods
- **Purpose**: This line inside a fence must be untouched.
```
# Implementation Notes
Never change the contract.
"""


def task():
    return {
        "task_id": "pro_test",
        "class_name": "Counter",
        "skeleton": SPEC,
        "test_classes": ["TestCounter"],
        "test": "import unittest\nclass TestCounter(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(Counter().add(2), 2)\n",
        "solution_code": "class Counter:\n    def add(self, amount):\n        return amount\n",
    }


def test_parser_excludes_examples_and_contract_sections():
    spans = purpose_spans(SPEC)
    assert [s.scope for s in spans] == ["class", "method"]
    assert all(SPEC[s.start : s.end] == s.text for s in spans)


def test_identity_roundtrip_preserves_crlf_and_source_record():
    item = task()
    item["skeleton"] = SPEC.replace("\n", "\r\n")
    before = copy.deepcopy(item)
    result = perturb_markdown_task(item, "identity", lambda x: x, {})
    assert result["skeleton"] == item["skeleton"]
    assert result["valid"] and result["applicable"] and not result["changed"]
    assert item == before


def test_whitespace_only_changes_allowed_spans_and_keeps_tests():
    result = perturb_markdown_task(task(), "smoke", pro.whitespace, {})
    restored = result["skeleton"]
    for change in result["metadata"]["changes"]:
        restored = restored.replace(change["replacement"], change["text"], 1)
    assert restored == SPEC
    assert result["test"] == task()["test"]
    assert result["changed"] and result["valid"]


@pytest.mark.parametrize(
    "op",
    [
        lambda s: s.replace("`amount`", "`number`"),
        lambda s: s.replace("only if", "always"),
        lambda s: s + "\n# Injected heading",
    ],
)
def test_unsafe_transform_is_rejected_atomically(op):
    result = perturb_markdown_task(
        task(),
        "rephrasing_sentence",
        lambda prompt, **kw: op(prompt.split("Original passage: ")[-1]),
        {},
    )
    assert not result["valid"]
    assert not result["changed"]
    assert result["skeleton"] == SPEC


def test_unsupported_format_is_not_silently_perturbed():
    item = task()
    item["skeleton"] = "class Counter: pass"
    result = perturb_markdown_task(item, "smoke", pro.whitespace, {})
    assert not result["applicable"] and not result["changed"] and result["valid"]


def test_scope_and_random_state_are_preserved():
    before = random.getstate()
    result = perturb_markdown_task(task(), "smoke", pro.whitespace, {}, scopes=("method",))
    assert random.getstate() == before
    assert all(c["scope"] == "method" for c in result["metadata"]["changes"])


def test_literal_whitespace_smoke_does_not_modify_quoted_text():
    text = 'Copies "a file" into `some directory` and returns a path.'
    result = pro.whitespace(text)
    assert '"a file"' in result and "`some directory`" in result
    assert result != text


def test_paired_metrics_use_same_task_subset_and_empty_is_unavailable():
    baseline = [
        {"task_id": "a", "sample_index": 0, "class_pass": True},
        {"task_id": "b", "sample_index": 0, "class_pass": False},
    ]
    perturbed = [{"task_id": "a", "sample_index": 0, "class_pass": False}]
    result = pro.summarize_pairs(baseline, perturbed, ["a"], [1])
    assert result["original_c_pass_at_1"] == 1
    assert result["absolute_drop_at_1"] == 1
    assert result["flip_rate"] == 1
    assert pro.summarize_pairs(baseline, perturbed, [], [1])["c_pass_at_1"] is None
    with pytest.raises(ValueError, match="Insufficient"):
        pro.summarize_pairs(baseline, perturbed, ["a"], [3])


def test_summary_drop_uses_paired_tasks_and_handles_zero_baseline(tmp_path, monkeypatch):
    import csv

    root = tmp_path / "evaluation"
    root.mkdir()
    def record(task_id, passed):
        status = "success" if passed else "fail"
        return {"task_id": task_id, "sample_index": 0, "class_pass": passed,
                "class_status": "class_success" if passed else "class_fail",
                "test_class_status": {"Test": status}}
    (root / "original.json").write_text(json.dumps([record("a", True), record("b", False)]))
    (root / "variant.json").write_text(json.dumps([record("a", False)]))
    (root / "zero.json").write_text(json.dumps([record("b", True)]))
    monkeypatch.setattr(pro, "artifact_dir", lambda cfg: tmp_path)
    monkeypatch.setattr(pro, "select", lambda *args, **kwargs: ["original", "variant", "zero"])
    monkeypatch.setattr(pro, "dataset_rows", lambda cfg, name: [
        {"task_id": i, "valid": True} for i in
        ({"original": ["a", "b"], "variant": ["a"], "zero": ["b"]}[name])
    ])
    with pro.metrics({}).open(encoding="utf-8-sig", newline="") as f:
        rows = {r["condition"]: r for r in csv.DictReader(f)}
    assert rows["variant"]["paired_task_count"] == "1"
    assert float(rows["variant"]["paired_original_class_success_pass_at_1"]) == 1
    assert float(rows["variant"]["absolute_drop"]) == 1
    assert float(rows["variant"]["relative_drop"]) == 1
    assert float(rows["zero"]["absolute_drop"]) == -1
    assert rows["zero"]["relative_drop"] == ""


def test_pro_runs_only_requested_class_with_main_guard():
    import sys

    task_data = {
        "test": """import unittest
class TestGood(unittest.TestCase):
    def test_ok(self): self.assertTrue(True)
class TestBad(unittest.TestCase):
    def test_no(self): self.assertTrue(False)
if __name__ == '__main__':
    unittest.main()
"""
    }
    config = {"evaluation": {"python_executable": sys.executable}}
    good = pro.run_pro_test_class(config, task_data, "", "TestGood")
    bad = pro.run_pro_test_class(config, task_data, "", "TestBad")
    assert good["testsRun"] == 1 and pro.test_answer(good) == "success"
    assert bad["testsRun"] == 1 and pro.test_answer(bad) == "fail"
    assert pro.test_answer({"testsRun": 0, "errors": 0, "failures": 0}) == "error"


def test_pipeline_with_stub_model_and_real_unittest(tmp_path, monkeypatch):
    import sys

    data = tmp_path / "data.json"
    data.write_text(json.dumps([task()]), encoding="utf-8")
    definitions = tmp_path / "operators.yaml"
    definitions.write_text("perturbators:\n  pro_whitespace_smoke: {}\n", encoding="utf-8")
    config = {
        "experiment": {"run_id": "pro_test", "task_limit": None},
        "paths": {
            "class_eval_data": str(data),
            "artifacts_dir": str(tmp_path),
            "perturbators_config": str(definitions),
        },
        "generation": {"model_env": "PRO_TEST_MODEL"},
        "evaluation": {"python_executable": sys.executable},
        "metrics": {"pass_at_k": [1]},
    }
    requests = []

    def create(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=task()["solution_code"]))]
        )

    monkeypatch.setattr(
        pro,
        "_client",
        lambda cfg: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ),
    )
    monkeypatch.setenv("PRO_TEST_MODEL", "stub")
    pro.prepare(config)
    pro.perturb(config, "all")
    pro.generate(config, "all")
    assert len(requests) == 2
    assert SPEC in requests[0]["messages"][1]["content"]
    assert "assertEqual" not in str(requests)
    pro.evaluate(config, "all")
    path = pro.metrics(config)
    text = path.read_text(encoding="utf-8-sig")
    assert "class_success_pass_at_1" in text and "fun_success_pass_at_1" in text
    result = json.loads((tmp_path / "pro_test/evaluation/pro_whitespace_smoke.json").read_text())
    assert result[0]["class_pass"]


def test_method_rename_fails_before_processing(tmp_path):
    path = tmp_path / "operators.yaml"
    path.write_text("perturbators:\n  rename: {family: func_rename}\n")
    with pytest.raises(ValueError, match="not supported"):
        pro.perturb({"paths": {"perturbators_config": str(path)}}, "all")


def test_typo_in_protected_term_is_recorded():
    result = perturb_markdown_task(
        task(), "keyboard_typo", lambda s: s.replace("amount", "amunt"), {}
    )
    assert result["valid"] and result["metadata"]["protected_changed"]
    assert result["metadata"]["changes"][0]["term_changes"]["amount"] == [1, 0]


def test_llm_retries_with_term_counts():
    prompts = []

    def chat(prompt, **kwargs):
        prompts.append(prompt)
        original = prompt.split("Original passage: ")[-1]
        return original.replace("only", "") if len(prompts) == 1 else original

    result = perturb_markdown_task(task(), "rephrasing_sentence", chat, {}, scopes=("method",))
    assert result["valid"] and len(prompts) == 2
    assert '"only": 1' in prompts[0] and "'only': [1, 0]" in prompts[1]


def test_rephrasing_sends_only_one_sentence_and_preserves_others():
    item = task()
    item["skeleton"] = "# Purpose\nFirst task works. Second task works. Third task works."
    received = []

    def chat(prompt, **kwargs):
        sentence = prompt.split("Original passage: ")[-1]
        received.append(sentence)
        return sentence.replace("works", "functions")

    result = perturb_markdown_task(item, "rephrasing_sentence", chat, {})
    assert len(received) == 1 and received[0].count(".") == 1
    assert result["valid"] and result["changed"]
    assert result["skeleton"].count("functions") == 1
    assert result["skeleton"].count("works") == 2


def test_native_rephrasing_uses_upstream_operator_and_restores_chat():
    import types
    module = types.ModuleType("test_native_rephrase")
    calls = []
    def chat(prompt, **kwargs):
        calls.append((prompt, kwargs))
        return "Updated `value`."
    module.chat = chat
    exec("def perturbate(prompt, times, seed, protected_terms=None, protected_literals=None):\n    sentence = prompt\n    protection = ' Markdown Protected terms: ' + repr(protected_terms)\n    return chat('Sentence:\\n' + sentence + protection, temperature=0.2, max_tokens=256)\n", module.__dict__)
    import sys
    sys.modules[module.__name__] = module
    try:
        item = task()
        item["skeleton"] = "# Purpose\nOriginal `value`."
        result = perturb_markdown_task(item, "rephrasing_sentence", module.perturbate,
                                      {"times": 1}, attempts=1, native_rephrasing=True)
        assert result["valid"] and result["changed"]
        assert calls[0][1] == {"temperature": 0.2, "max_tokens": 256}
        assert "'value'" in calls[0][0] and "Markdown" in calls[0][0]
        assert module.chat is chat
    finally:
        del sys.modules[module.__name__]


def test_llm_request_log_records_failures_and_success():
    item = task()
    item["skeleton"] = "# Purpose\nDo not change `value`."
    events = []
    calls = iter([RuntimeError("API failed"), "Do change `value`.", "Do not modify `value`."])

    def fake_chat(prompt, **kwargs):
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        return result

    result = perturb_markdown_task(
        item, "rephrasing_sentence", fake_chat, {}, attempts=3, request_logger=events.append
    )
    assert result["valid"] and result["changed"]
    assert [x["status"] for x in events] == ["request_failed", "validation_failed", "success"]
    assert [x["attempt"] for x in events] == [1, 2, 3]
    assert events[0]["response"] is None
    assert events[1]["response"] == "Do change `value`."
    assert events[2]["response"] == "Do not modify `value`."


def test_llm_attempt_console_output(capsys):
    record = {
        "status": "validation_failed",
        "condition": "rephrasing_sentence",
        "task_id": "ClassEval_0",
        "span_index": 2,
        "attempt": 1,
        "response": "revised text",
        "reason": "identifier changed",
    }
    pro.print_llm_attempt(record)
    output = capsys.readouterr().out
    assert "validation_failed" in output and "ClassEval_0" in output
    assert "identifier changed" in output


@pytest.mark.parametrize("name", ["recode_synonym_substitution", "recode_synonym_insertion"])
def test_contextual_protection_allows_plain_users(name):
    item = task()
    item["skeleton"] = (
        "# Purpose\nReturns None if at least 3 users call `register_user(username)` in `/var/users`.\n"
    )

    def edit(text):
        assert "None" not in text and "register_user" not in text and "at least" not in text
        return text.replace("users", "users members" if name.endswith("insertion") else "members")

    result = perturb_markdown_task(item, name, edit, {})
    assert result["changed"] and result["valid"]
    assert "None if at least 3" in result["skeleton"]
    assert "`register_user(username)` in `/var/users`" in result["skeleton"]


def test_synonym_insertion_must_keep_original_words():
    result = perturb_markdown_task(
        task(), "recode_synonym_insertion", lambda s: s.replace("counter", "tracker"), {}
    )
    assert not result["valid"] and "original word" in str(result["validation_errors"])


def test_pro_method_rename_keeps_unrelated_objects_and_literals():
    from classeval_perturbator.pro_rename import rename_spec

    source = """# Methods
## `register_user(username)`
- **Purpose**: Calls `register_user(username)`.
- **Example**:
```python
p = Counter()
p.register_user("register_user")
other.register_user()
```
"""
    result = rename_spec(source, "Counter", {"register_user": "registerUser"})
    assert "## `registerUser(username)`" in result
    assert 'p.registerUser("register_user")' in result
    assert "other.register_user()" in result


def test_rename_inline_diagram_method_reference_preserves_other_identifiers():
    from classeval_perturbator.pro_rename import rename_spec

    source = (
        "- **Data Flow**: `Request -> Category Check (is_success) -> Commit`.\n"
        "See `other.is_success` and `prefix_is_success` and `'is_success'`.\n"
        "```python\nother.is_success()\nlabel = 'is_success'\n```\n"
    )
    result = rename_spec(source, "Example", {"is_success": "isSuccess"})
    assert "Category Check (isSuccess)" in result
    assert "`other.is_success`" in result
    assert "`prefix_is_success`" in result
    assert "`'is_success'`" in result
    assert "other.is_success()" in result
    assert "label = 'is_success'" in result


def test_pro_rename_runs_reference_and_condition_tests(tmp_path):
    import sys

    from classeval_perturbator.pro_rename import perturb_rename

    item = task()
    item["skeleton"] = item["skeleton"].replace("`add(amount)`", "`add_value(amount)`")
    item["solution_code"] = item["solution_code"].replace("def add(", "def add_value(")
    item["test"] = item["test"].replace(".add(", ".add_value(")
    config = {"experiment": {"seed": 42}, "evaluation": {"python_executable": sys.executable}}
    row = perturb_rename(config, item, "recode_func_rename_camel_case", None, {}, 1)
    assert row["valid"] and row["changed"]
    assert row["method_rename_map"] == {"add_value": "addValue"}
    assert ".addValue(" in row["test"] and "`addValue(" in row["skeleton"]


def test_priority_tasks_respect_order_limit_and_missing_ids(tmp_path):
    source = tmp_path / "data.json"
    rows = []
    for name in ("first", "second", "third", "fourth"):
        entry = task()
        entry["task_id"] = name
        rows.append(entry)
    source.write_text(json.dumps(rows), encoding="utf-8")
    cfg = {
        "paths": {"class_eval_data": str(source)},
        "experiment": {"priority_task_ids": ["third", "first"], "task_limit": 3},
    }
    assert [row["task_id"] for row in pro.tasks(cfg)] == ["third", "first", "second"]
    cfg["experiment"]["priority_task_ids"] = ["missing"]
    with pytest.raises(ValueError, match="Unknown priority"):
        pro.tasks(cfg)


def test_protect_bold_and_partial_failure():
    item = task()
    item["skeleton"] = "# Purpose\n**Critical** example.\n# Methods\n- **Purpose**: Broken.\n"

    def op(text):
        if "Broken" in text:
            raise RuntimeError("failed")
        return text.replace("Critical", "Important")

    result = perturb_markdown_task(item, "keyboard_typo", op, {})
    assert result["valid"] and result["metadata"]["partial"]
    assert "**Important**" in result["skeleton"] and "Broken." in result["skeleton"]


def test_rewrite_protects_inline_code_but_noise_can_change_it():
    item = task()
    for name, expected in [("synonym_substitution", "`amount`"), ("keyboard_typo", "`amunt`")]:
        result = perturb_markdown_task(item, name, lambda s: s.replace("amount", "amunt"), {})
        assert result["valid"] and expected in result["skeleton"]


def test_back_translation_uses_raw_translation_without_integrity_filter():
    item = task()
    item["skeleton"] = "# Purpose\nUse `field` to call `method()`."
    received = []

    def translate(text):
        received.append(text)
        return "Use changed field without formatting."

    result = perturb_markdown_task(item, "recode_back_translation", translate, {})
    assert received == ["Use `field` to call `method()`."]
    assert result["valid"] and result["changed"]
    assert "Use changed field without formatting." in result["skeleton"]
    assert result["metadata"]["protected_changed"]


def test_back_translation_attempts_full_long_purpose():
    item = task()
    text = "Long description " * 30
    item["skeleton"] = "# Purpose\n" + text
    calls = []

    def operator(value, **kwargs):
        calls.append((value, kwargs))
        return "Translated long description."

    operator.__name__ = "nlaugmenter_BackTranslation"
    result = perturb_markdown_task(item, "recode_back_translation", operator, {})
    assert result["changed"] and result["valid"]
    assert len(calls) == 1 and len(calls[0][0]) >= 360
    assert calls[0][1]["_pro_translate_long"] is True
