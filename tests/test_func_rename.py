import ast

from classeval_perturbator.func_rename import (
    build_rename_map,
    camel_case_name,
    perturb_func_rename_task,
    rename_method_source,
    rename_skeleton,
    rename_tests,
)


def _task():
    description = '''def get_user_name(self):
        """Return get_user_name and call self.get_user_name()."""'''
    skeleton = '''class UserStore:
    def get_user_name(self):
        """Return get_user_name and call self.get_user_name()."""
        pass

    def count(self):
        pass

    def count_all(self):
        return self.count()

    def __len__(self):
        return self.count_all()
'''
    test = '''class UserStoreTest:
    def setUp(self):
        self.store = UserStore()

    def test_name(self):
        self.store.get_user_name()
        self.store.count_all()
'''
    return {
        "task_id": "ClassEval_test",
        "class_name": "UserStore",
        "class_description": "",
        "skeleton": skeleton,
        "test": test,
        "test_classes": ["UserStoreTest"],
        "import_statement": [],
        "fields": [],
        "methods_info": [
            {
                "method_name": "get_user_name",
                "method_description": description,
                "test_class": "UserStoreTest",
                "test_code": test,
                "solution_code": "def get_user_name(self): return 'x'",
                "dependencies": {"method_dependencies": []},
            },
            {
                "method_name": "count",
                "method_description": "",
                "dependencies": {"method_dependencies": []},
            },
            {
                "method_name": "count_all",
                "method_description": "",
                "dependencies": {"method_dependencies": ["count"]},
            },
            {
                "method_name": "__len__",
                "method_description": "",
                "dependencies": {"method_dependencies": ["count_all"]},
            },
        ],
    }


def test_camel_case_name_toggles_snake_and_camel():
    assert camel_case_name("get_user_name") == "getUserName"
    assert camel_case_name("getUserName") == "get_user_name"
    assert camel_case_name("_get_user") == "_getUser"
    assert camel_case_name("_validate_phoneNumber") == "_validatePhoneNumber"


def test_camel_mapping_skips_dunder_and_avoids_substring_corruption():
    mapping, warnings = build_rename_map(
        _task(), "recode_func_rename_camel_case", base_seed=42
    )

    assert mapping == {
        "get_user_name": "getUserName",
        "count_all": "countAll",
    }
    assert warnings == []

    changed = rename_skeleton(_task()["skeleton"], "UserStore", mapping)
    ast.parse(changed)
    assert "def getUserName(" in changed
    assert "self.getUserName()" in changed
    assert "def count(" in changed
    assert "def countAll(" in changed
    assert "def __len__(" in changed


def test_camel_task_renames_tests_and_metadata_consistently():
    changed = perturb_func_rename_task(
        _task(), "recode_func_rename_camel_case", base_seed=42
    )

    assert changed["method_rename_map"]["get_user_name"] == "getUserName"
    assert "self.store.getUserName()" in changed["test"]
    assert "self.store.countAll()" in changed["test"]
    assert changed["methods_info"][0]["method_name"] == "getUserName"
    assert changed["methods_info"][2]["dependencies"]["method_dependencies"] == [
        "count"
    ]


def test_test_renamer_does_not_touch_unrelated_attribute():
    source = '''def test_value():
    store = UserStore()
    other = OtherStore()
    store.count()
    other.count()
'''

    changed = rename_tests(source, "UserStore", {"count": "countChanged"})

    assert "store.countChanged()" in changed
    assert "other.count()" in changed


def test_skeleton_renamer_does_not_change_plain_words_or_string_values():
    source = '''class Message:
    def send(self, action="send"):
        """Accept the literal value 'send' and then call self.send()."""
        return re.match("send", action)
'''

    changed = rename_skeleton(source, "Message", {"send": "SeNd"})

    assert 'def SeNd(self, action="send")' in changed
    assert "literal value 'send'" in changed
    assert "self.SeNd()" in changed
    assert 're.match("send", action)' in changed


def test_nonstandard_skeleton_falls_back_to_structured_references():
    source = '''"""wrapped source
class Message:
    def send(self, action="send"):
        return self.send()
"""'''

    changed = rename_skeleton(source, "Message", {"send": "sendChanged"})

    assert "def sendChanged(" in changed
    assert 'action="send"' in changed
    assert "self.sendChanged()" in changed


def test_method_source_renamer_preserves_standard_library_attributes():
    source = '''def match(self, pattern, text):
    if self.match(pattern, text):
        return re.match(pattern, text)
'''

    changed = rename_method_source(source, {"match": "matchChanged"})

    assert "def matchChanged(" in changed
    assert "self.matchChanged(" in changed
    assert "re.match(" in changed


def test_method_source_renames_declared_dependency_on_peer_instance():
    source = '''def transfer(self, other_account):
    self.withdraw()
    other_account.deposit()
'''

    changed = rename_method_source(
        source,
        {"transfer": "transFer", "withdraw": "withDraw", "deposit": "dePosit"},
        {"withdraw", "deposit"},
    )

    assert "def transFer(" in changed
    assert "self.withDraw()" in changed
    assert "other_account.dePosit()" in changed


def test_skeleton_docstring_renames_target_class_callback_only():
    source = '''class DiscountStrategy:
    def fidelity_promo(self):
        """Use DiscountStrategy.fidelity_promo, not re.match, as callback."""
        pass
'''

    changed = rename_skeleton(
        source,
        "DiscountStrategy",
        {"fidelity_promo": "fidelityPromo", "match": "matCh"},
    )

    assert "DiscountStrategy.fidelityPromo" in changed
    assert "re.match" in changed


def test_character_recipe_retries_collisions_deterministically():
    calls = []

    def operator(text, seed=0, **parameters):
        calls.append((text, seed, parameters))
        return "count_all" if len(calls) == 1 else f"{text}_changed"

    mapping, warnings = build_rename_map(
        _task(),
        "recode_func_rename_keyboard_typo",
        base_seed=42,
        operator=operator,
        max_attempts=3,
    )

    assert mapping["get_user_name"] == "get_user_name_changed"
    assert mapping["count"] == "count_changed"
    assert mapping["count_all"] == "count_all_changed"
    assert "__len__" not in mapping
    assert warnings == []
    assert calls[1][1] == calls[0][1] + 1


def test_word_level_recipe_preserves_snake_style():
    def operator(text, seed=0, **parameters):
        del seed, parameters
        return text.replace("get", "fetch")

    mapping, warnings = build_rename_map(
        _task(),
        "recode_func_rename_synonym_substitution",
        base_seed=42,
        operator=operator,
        max_attempts=2,
    )

    assert mapping["get_user_name"] == "fetch_user_name"
    assert warnings


def test_unsafe_recipe_result_keeps_original_with_warning():
    mapping, warnings = build_rename_map(
        _task(),
        "recode_func_rename_swap_characters",
        base_seed=42,
        operator=lambda text, seed=0: "not-valid!",
        max_attempts=2,
    )

    assert mapping == {}
    assert len(warnings) == 3
