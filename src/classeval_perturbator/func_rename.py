from __future__ import annotations

import ast
import copy
import hashlib
import keyword
import re
from collections.abc import Callable
from typing import Any

from .dataset import normalize_task
from .nlaugmenter_adapter import load_nlaugmenter_operator

RenameOperator = Callable[..., str]

FUNC_RENAME_CLASSES = {
    "recode_func_rename_keyboard_typo": "ButterFingersPerturbation",
    "recode_func_rename_swap_characters": "SwapCharactersPerturbation",
    "recode_func_rename_change_char_case": "ChangeCharCase",
    "recode_func_rename_inflectional_variation": "EnglishInflectionalVariation",
    "recode_func_rename_synonym_substitution": "SynonymSubstitution",
}


def _stable_seed(base_seed: int, task_id: str, condition: str, name: str) -> int:
    value = f"{base_seed}:{task_id}:{condition}:{name}".encode()
    return int.from_bytes(hashlib.sha256(value).digest()[:4], "big")


def _is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


def camel_case_name(name: str) -> str:
    """Toggle a Python identifier between snake_case and lowerCamelCase."""
    prefix = name[: len(name) - len(name.lstrip("_"))]
    core = name[len(prefix) :]
    if not core:
        return name
    if "_" in core:
        words = [word for word in core.split("_") if word]
        if len(words) < 2:
            return name
        return prefix + words[0] + "".join(
            word[0].upper() + word[1:] for word in words[1:]
        )
    converted = re.sub(r"(?<!^)(?=[A-Z])", "_", core).lower()
    return prefix + converted if converted != core else name


def _identifier_words(name: str) -> tuple[str, list[str], str]:
    prefix = name[: len(name) - len(name.lstrip("_"))]
    core = name[len(prefix) :]
    style = "snake" if "_" in core else "camel"
    if style == "snake":
        words = [word for word in core.split("_") if word]
    else:
        words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", core)
    return prefix, words or [core], style


def _words_to_identifier(prefix: str, words: list[str], style: str) -> str:
    cleaned = [re.sub(r"[^A-Za-z0-9]", "", word) for word in words]
    cleaned = [word for word in cleaned if word]
    if not cleaned:
        return ""
    if style == "snake":
        return prefix + "_".join(cleaned)
    return prefix + cleaned[0] + "".join(
        word[0].upper() + word[1:] for word in cleaned[1:]
    )


def _safe_candidate(candidate: str, original: str, occupied: set[str]) -> bool:
    return (
        bool(candidate)
        and candidate != original
        and candidate.isidentifier()
        and not keyword.iskeyword(candidate)
        and not _is_dunder(candidate)
        and candidate not in occupied
    )


def _candidate_from_operator(
    name: str,
    operator: RenameOperator,
    seed: int,
    parameters: dict[str, Any],
    word_level: bool,
) -> str:
    if not word_level:
        return operator(name, seed=seed, **parameters)
    prefix, words, style = _identifier_words(name)
    operator_input = " ".join(words)
    changed = operator(operator_input, seed=seed, **parameters)
    if changed == operator_input:
        return name
    return _words_to_identifier(prefix, changed.split(), style)


def build_rename_map(
    item: dict[str, Any],
    condition: str,
    base_seed: int,
    operator: RenameOperator | None = None,
    parameters: dict[str, Any] | None = None,
    max_attempts: int = 20,
) -> tuple[dict[str, str], list[str]]:
    """Build one deterministic, collision-free method mapping for a class."""
    method_names = [method["method_name"] for method in item.get("methods_info", [])]
    occupied = set(method_names)
    mapping: dict[str, str] = {}
    warnings: list[str] = []
    word_level = condition in {
        "recode_func_rename_inflectional_variation",
        "recode_func_rename_synonym_substitution",
    }
    for original in method_names:
        if _is_dunder(original):
            continue
        occupied.remove(original)
        candidate = original
        for attempt in range(max_attempts):
            seed = _stable_seed(base_seed, item["task_id"], condition, original) + attempt
            if condition == "recode_func_rename_camel_case":
                candidate = camel_case_name(original)
                if candidate == original:
                    break
            elif operator is not None:
                candidate = _candidate_from_operator(
                    original,
                    operator,
                    seed,
                    parameters or {},
                    word_level,
                )
            if _safe_candidate(candidate, original, occupied | set(mapping.values())):
                mapping[original] = candidate
                break
        else:
            warnings.append(
                f"warning: kept method name after {max_attempts} unsafe attempts: {original}"
            )
        occupied.add(mapping.get(original, original))
    return mapping, warnings


def _line_offsets(source: str) -> list[int]:
    offsets = [0]
    for match in re.finditer(r"\n", source):
        offsets.append(match.end())
    return offsets


def _absolute(offsets: list[int], lineno: int, col: int) -> int:
    return offsets[lineno - 1] + col


def _replace_edits(source: str, edits: list[tuple[int, int, str]]) -> str:
    result = source
    for start, end, replacement in sorted(set(edits), reverse=True):
        result = result[:start] + replacement + result[end:]
    return result


def _replace_method_references(
    text: str, mapping: dict[str, str], class_name: str | None = None
) -> str:
    """Replace declaration/call-shaped references without touching plain words."""
    if not mapping:
        return text
    names = "|".join(map(re.escape, sorted(mapping, key=len, reverse=True)))
    call_pattern = re.compile(
        rf"(?P<prefix>\bdef\s+|\.)(?P<name>{names})\b(?=\s*\()"
    )
    changed = call_pattern.sub(
        lambda match: match.group("prefix") + mapping[match.group("name")], text
    )
    owners = ["self", "cls"]
    if class_name:
        owners.append(class_name)
    callback_pattern = re.compile(
        rf"(?P<owner>\b(?:{'|'.join(map(re.escape, owners))})\.)(?P<name>{names})\b"
    )
    return callback_pattern.sub(
        lambda match: match.group("owner") + mapping[match.group("name")], changed
    )


def _function_name_edit(
    source: str, offsets: list[int], node: ast.FunctionDef | ast.AsyncFunctionDef, new: str
) -> tuple[int, int, str] | None:
    line_start = offsets[node.lineno - 1]
    line_end = source.find("\n", line_start)
    if line_end < 0:
        line_end = len(source)
    line = source[line_start:line_end]
    match = re.search(rf"\bdef\s+{re.escape(node.name)}\b", line[node.col_offset :])
    if not match:
        return None
    name_start = line_start + node.col_offset + match.end() - len(node.name)
    return name_start, name_start + len(node.name), new


def _string_edit(
    source: str,
    offsets: list[int],
    node: ast.Constant,
    mapping: dict[str, str],
    class_name: str,
) -> tuple[int, int, str] | None:
    if not isinstance(node.value, str) or node.end_lineno is None or node.end_col_offset is None:
        return None
    start = _absolute(offsets, node.lineno, node.col_offset)
    end = _absolute(offsets, node.end_lineno, node.end_col_offset)
    segment = source[start:end]
    changed = _replace_method_references(segment, mapping, class_name)
    return (start, end, changed) if changed != segment else None


def rename_skeleton(source: str, class_name: str, mapping: dict[str, str]) -> str:
    """Rename class method definitions, internal calls, and docstring mentions."""
    if not mapping:
        return source
    try:
        tree = ast.parse(source)
    except SyntaxError:
        # Three released ClassEval skeletons contain malformed quotation marks.
        # Boundary-based simultaneous replacement is safe for their declaration-only
        # skeletons and avoids the upstream implementation's substring corruption.
        return _replace_method_references(source, mapping, class_name)
    offsets = _line_offsets(source)
    edits: list[tuple[int, int, str]] = []
    target = next(
        (node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name),
        None,
    )
    if target is None:
        return _replace_method_references(source, mapping, class_name)
    for node in ast.walk(target):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in mapping:
            edit = _function_name_edit(source, offsets, node, mapping[node.name])
            if edit:
                edits.append(edit)
        elif isinstance(node, ast.Attribute) and node.attr in mapping:
            owner = node.value
            if isinstance(owner, ast.Name) and owner.id in {"self", "cls", class_name}:
                end = _absolute(offsets, node.end_lineno, node.end_col_offset)
                edits.append((end - len(node.attr), end, mapping[node.attr]))
    doc_owners: list[ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef] = [target]
    doc_owners.extend(
        node for node in ast.walk(target) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    for owner in doc_owners:
        if owner.body and isinstance(owner.body[0], ast.Expr):
            value = owner.body[0].value
            if isinstance(value, ast.Constant):
                edit = _string_edit(source, offsets, value, mapping, class_name)
                if edit:
                    edits.append(edit)
    return _replace_edits(source, edits)


def rename_method_source(
    source: str,
    mapping: dict[str, str],
    dependency_names: set[str] | None = None,
) -> str:
    """Rename a standalone method implementation without touching external APIs."""
    if not source or not mapping:
        return source
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return _replace_method_references(source, mapping)
    offsets = _line_offsets(source)
    edits: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in mapping:
            edit = _function_name_edit(source, offsets, node, mapping[node.name])
            if edit:
                edits.append(edit)
        elif (
            isinstance(node, ast.Attribute)
            and node.attr in mapping
            and (
                (
                    isinstance(node.value, ast.Name)
                    and node.value.id in {"self", "cls"}
                )
                or node.attr in (dependency_names or set())
            )
        ):
            end = _absolute(offsets, node.end_lineno, node.end_col_offset)
            edits.append((end - len(node.attr), end, mapping[node.attr]))
    return _replace_edits(source, edits)


def _expression_key(node: ast.AST) -> str:
    # ``ast.unparse`` intentionally ignores Load/Store context, so an instance
    # assigned as ``self.store = UserStore()`` matches later ``self.store.foo()``.
    return ast.unparse(node)


def rename_tests(source: str, class_name: str, mapping: dict[str, str]) -> str:
    """Rename calls made through variables known to hold the target class."""
    if not mapping:
        return source
    tree = ast.parse(source)
    offsets = _line_offsets(source)
    instance_keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id == class_name
            ):
                instance_keys.update(_expression_key(target) for target in targets)
    edits: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or node.attr not in mapping:
            continue
        owner = node.value
        direct_class = isinstance(owner, ast.Name) and owner.id == class_name
        constructed = (
            isinstance(owner, ast.Call)
            and isinstance(owner.func, ast.Name)
            and owner.func.id == class_name
        )
        if direct_class or constructed or _expression_key(owner) in instance_keys:
            end = _absolute(offsets, node.end_lineno, node.end_col_offset)
            edits.append((end - len(node.attr), end, mapping[node.attr]))
    return _replace_edits(source, edits)


def perturb_func_rename_task(
    item: dict[str, Any],
    condition: str,
    base_seed: int,
    operator: RenameOperator | None = None,
    parameters: dict[str, Any] | None = None,
    max_attempts: int = 20,
) -> dict[str, Any]:
    mapping, warnings = build_rename_map(
        item,
        condition,
        base_seed,
        operator,
        parameters,
        max_attempts,
    )
    result = normalize_task(item)
    result.update(
        {
            "condition": condition,
            "perturbator": condition,
            "seed": base_seed,
            "skeleton": rename_skeleton(item["skeleton"], item["class_name"], mapping),
            "test": rename_tests(item["test"], item["class_name"], mapping),
            "method_rename_map": mapping,
            "protected_identifiers": _protected_identifiers(item),
            "changed": bool(mapping),
            "validation_warnings": warnings,
            "metadata": {
                "changed_segments": len(mapping),
                "renamed_methods": len(mapping),
            },
        }
    )
    methods = copy.deepcopy(item.get("methods_info", []))
    for method in methods:
        old_name = method.get("method_name", "")
        method["method_name"] = mapping.get(old_name, old_name)
        if isinstance(method.get("method_description"), str):
            method["method_description"] = _replace_method_references(
                method["method_description"], mapping, item["class_name"]
            )
        if isinstance(method.get("solution_code"), str):
            dependencies = method.get("dependencies", {})
            dependency_names = set(dependencies.get("method_dependencies", []))
            method["solution_code"] = rename_method_source(
                method["solution_code"], mapping, dependency_names
            )
        if isinstance(method.get("test_code"), str):
            method["test_code"] = rename_tests(method["test_code"], item["class_name"], mapping)
        dependencies = method.get("dependencies", {})
        if isinstance(dependencies.get("method_dependencies"), list):
            dependencies["method_dependencies"] = [
                mapping.get(name, name) for name in dependencies["method_dependencies"]
            ]
    result["methods_info"] = methods
    return result


def _protected_identifiers(item: dict[str, Any]) -> list[str]:
    protected = {item["class_name"]}
    for method in item.get("methods_info", []):
        name = method.get("method_name", "")
        if _is_dunder(name):
            protected.add(name)
        description = method.get("method_description", "")
        match = re.search(r"def\s+\w+\s*\((.*?)\)", description, re.DOTALL)
        if match:
            for parameter in match.group(1).split(","):
                parameter_name = parameter.strip().split(":", 1)[0].split("=", 1)[0]
                parameter_name = parameter_name.strip().lstrip("*")
                if parameter_name:
                    protected.add(parameter_name)
    return sorted(protected, key=len, reverse=True)


def load_func_rename_operator(
    config: dict[str, Any], condition: str
) -> RenameOperator | None:
    if condition == "recode_func_rename_camel_case":
        return None
    class_name = FUNC_RENAME_CLASSES.get(condition)
    if class_name is None:
        raise ValueError(f"Unsupported function rename condition: {condition}")
    return load_nlaugmenter_operator(config, class_name)

