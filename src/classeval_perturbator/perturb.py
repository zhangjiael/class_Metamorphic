from __future__ import annotations

import hashlib
import importlib
import inspect
import os
import random
import re
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import artifact_dir, load_perturbator_config
from .dataset import load_classeval, normalize_task
from .descriptions import split_transformable_description, write_description_manifest
from .func_rename import load_func_rename_operator, perturb_func_rename_task
from .io_utils import write_jsonl
from .nlaugmenter_adapter import load_nlaugmenter_operator

PerturbFunction = Callable[..., str]
LLM_PERTURBATORS = {"rephrasing_sentence", "declarative_to_interrogative"}


_LLM_PREFIXES = (
    r"\[\s*modified prompt\s*\]\s*",
    # Models sometimes ignore "return only the sentence" and prepend a
    # one-line introduction, for example "Here is the rephrased sentence:"
    # or "Here is a rephrased version of your sentence while ...:".
    r"here\s+is\s+(?:a|the)\s+rephras[^:\n]*:\s*",
    r"(?:the\s+)?rephrased sentence\s*(?:is)?\s*:\s*",
    r"(?:the\s+)?modified (?:prompt|sentence)\s*(?:is)?\s*:\s*",
)
_LLM_REJECTION_PATTERNS = (
    r"\bi(?:'| a)?m sorry\b",
    r"\bi cannot\b",
    r"\bplease provide\b",
    r"\bas an ai\b",
    r"\[\s*(?:original docstring|modified prompt)\s*\]",
    # If a new unrecognized rephrasing preamble survives prefix removal,
    # reject it instead of silently contaminating the benchmark.
    r"^\s*here\s+is\s+.*\brephras",
)


def clean_llm_output(output: str) -> str:
    """Remove harmless wrappers and reject meta/refusal responses."""
    cleaned = output.strip()
    fenced = re.fullmatch(r"```(?:text)?\s*(.*?)\s*```", cleaned, re.DOTALL | re.IGNORECASE)
    if fenced:
        cleaned = fenced.group(1).strip()
    for prefix in _LLM_PREFIXES:
        cleaned = re.sub(rf"^\s*{prefix}", "", cleaned, count=1, flags=re.IGNORECASE)
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {'"', "'"}:
        cleaned = cleaned[1:-1].strip()
    if not cleaned:
        raise ValueError("LLM returned an empty transformation")
    if any(re.search(pattern, cleaned, re.IGNORECASE) for pattern in _LLM_REJECTION_PATTERNS):
        raise ValueError("LLM returned a refusal or meta response")
    if re.search(r"(?im)^\s*(?::(?:param|return|raise)|>>>)", cleaned):
        raise ValueError("LLM output unexpectedly contains a protected docstring field")
    return cleaned


def _package_root(config: dict[str, Any]) -> Path:
    root = Path(config["paths"]["nlperturbator_root"])
    candidates = [root, root / "NLPerturbator"]
    for candidate in candidates:
        if (candidate / "perturbator").is_dir():
            return candidate
    raise FileNotFoundError(
        f"Could not find perturbator/ under {root}. Set NLPERTURBATOR_ROOT correctly."
    )


def load_operator(
    config: dict[str, Any], name: str, definition: dict[str, Any] | None = None
) -> PerturbFunction:
    definition = definition or {}
    if definition.get("family") == "nlaugmenter":
        class_name = definition.get("class_name")
        if not class_name:
            raise ValueError(f"Missing class_name for NL-Augmenter condition: {name}")
        return load_nlaugmenter_operator(config, class_name)

    package_root = _package_root(config)
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))
    module = importlib.import_module(f"perturbator.{name}")
    if name in LLM_PERTURBATORS and not getattr(module, "_classeval_api_logged", False):
        original_chat = module.chat

        def logged_chat(prompt: str, **kwargs: Any) -> str:
            base_url = (
                os.getenv("CLOSEAI_BASE_URL")
                or os.getenv("DEEPSEEK_BASE_URL")
                or os.getenv("OPENAI_BASE_URL")
                or ""
            )
            model_name = (
                os.getenv("CLOSEAI_MODEL")
                or os.getenv("DEEPSEEK_MODEL")
                or os.getenv("OPENAI_MODEL")
                or "unknown"
            )
            # Ollama's DeepSeek-R1 models may spend the operator's original
            # 256-token budget on reasoning and return an empty final answer.
            # Keep the upstream operator unchanged and widen only local R1 calls.
            if "127.0.0.1:11434" in base_url and model_name.startswith("deepseek-r1"):
                kwargs["max_tokens"] = max(int(kwargs.get("max_tokens", 0)), 1024)
            output = clean_llm_output(original_chat(prompt, **kwargs))
            preview = " ".join(output.split())[:120]
            print(
                f"[LLM API OK] perturbator={name} model={model_name} "
                f"chars={len(output)} output={preview!r}"
            )
            return output

        module.chat = logged_chat
        module._classeval_api_logged = True
    return module.perturbate


def _operator_parameters(definition: dict[str, Any]) -> dict[str, Any]:
    """Remove adapter routing metadata before invoking a perturbation."""
    routing_keys = {
        "class_name",
        "family",
        "max_attempts",
        "protect_quoted_literals",
        "protected_terms",
    }
    return {key: value for key, value in definition.items() if key not in routing_keys}


def _stable_seed(base_seed: int, task_id: str, name: str, field: str) -> int:
    digest = hashlib.sha256(f"{base_seed}:{task_id}:{name}:{field}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def collect_identifiers(item: dict[str, Any]) -> list[str]:
    names = {item["class_name"]}
    for method in item.get("methods_info", []):
        names.add(method.get("method_name", ""))
        description = method.get("method_description", "")
        match = re.search(r"def\s+\w+\s*\((.*?)\)", description, re.DOTALL)
        if match:
            for parameter in match.group(1).split(","):
                name = parameter.strip().split(":", 1)[0].split("=", 1)[0].strip()
                if name and name not in {"self", "cls"}:
                    names.add(name.lstrip("*"))
    for field in item.get("fields", []):
        if isinstance(field, str):
            match = re.search(r"self\.(\w+)", field)
            if match:
                names.add(match.group(1))
    return sorted((name for name in names if name), key=len, reverse=True)


def _protected_count(text: str, value: str) -> int:
    """Count identifiers by token boundary and literals by exact occurrence."""
    if re.fullmatch(r"[A-Za-z_]\w*", value):
        return len(re.findall(rf"\b{re.escape(value)}\b", text))
    if re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", value):
        return len(
            re.findall(rf"(?<![\w.]){re.escape(value)}(?![\w.])", text)
        )
    return text.count(value)


def _quoted_literals(text: str) -> list[str]:
    # A single quote is a delimiter only when it is not embedded in a word.
    # This avoids treating contractions such as ``user's`` as code literals.
    pattern = r'''(?:"(?:\\.|[^"\\])*"|(?<!\w)'(?:\\.|[^'\\])*'(?!\w))'''
    return re.findall(pattern, text)


def _numeric_literals(text: str) -> list[str]:
    """Return standalone integer/decimal constants from a prompt segment."""
    pattern = r"(?<![\w.])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?![\w.])"
    return re.findall(pattern, text)


def perturb_text(
    text: str,
    identifiers: list[str],
    operator: PerturbFunction,
    parameters: dict[str, Any],
    seed: int,
    protect_examples: bool,
    max_attempts: int,
    protected_terms: list[str] | None = None,
    protect_quoted_literals: bool = False,
    protect_code_contract: bool = False,
) -> tuple[str, list[str]]:
    # Examples are always protected by the class-level extraction policy. Keep
    # the argument for configuration/API compatibility with existing runs.
    del protect_examples
    prefix, mutable, suffix = split_transformable_description(text)
    if not mutable.strip():
        return text, []
    leading = mutable[: len(mutable) - len(mutable.lstrip())]
    trailing = mutable[len(mutable.rstrip()) :]
    operator_input = mutable.strip()
    kwargs = dict(parameters)
    protected_values = set(identifiers)
    protected_values.update(protected_terms or [])
    if protect_code_contract:
        # These tokens define observable behavior in ClassEval prompts.  This
        # stricter policy is used by migrated ReCode/NL-Augmenter conditions;
        # existing NLPerturbator behavior remains unchanged.
        protected_values.update({"self", "cls"})
        protected_values.update(_numeric_literals(operator_input))
    if protect_quoted_literals:
        protected_values.update(_quoted_literals(operator_input))
    original_counts = {
        value: _protected_count(operator_input, value) for value in protected_values if value
    }
    last_changed = operator_input
    last_exception: Exception | None = None
    successful_calls = 0
    for attempt in range(max_attempts):
        attempt_seed = seed + attempt
        random.seed(attempt_seed)
        call_kwargs = dict(kwargs)
        if "seed" in inspect.signature(operator).parameters:
            call_kwargs["seed"] = attempt_seed
        try:
            last_changed = operator(operator_input, **call_kwargs).strip()
            successful_calls += 1
        except Exception as exc:  # noqa: BLE001 - retry transient third-party/API failures
            last_exception = exc
            continue
        if all(
            _protected_count(last_changed, value) == count
            for value, count in original_counts.items()
        ):
            return prefix + leading + last_changed + trailing + suffix, []
    if successful_calls == 0 and last_exception is not None:
        raise last_exception
    changed_protected_values = [
        value
        for value, count in original_counts.items()
        if _protected_count(last_changed, value) != count
    ]
    return text, [
        f"warning: skipped unsafe segment after {max_attempts} attempts; protected values: "
        + ", ".join(changed_protected_values)
    ]


def perturb_task(
    item: dict[str, Any],
    name: str,
    operator: PerturbFunction,
    parameters: dict[str, Any],
    base_seed: int,
    protect_examples: bool,
    max_attempts: int,
    protected_terms: list[str] | None = None,
    protect_quoted_literals: bool = False,
    protect_code_contract: bool = False,
) -> dict[str, Any]:
    result = normalize_task(item)
    result.update({"condition": name, "perturbator": name, "seed": base_seed})
    identifiers = collect_identifiers(item)
    skeleton = item["skeleton"]
    errors: list[str] = []
    warnings: list[str] = []
    changed_segments = 0

    replacements: list[tuple[str, str, str]] = []
    class_description = item.get("class_description", "")
    if class_description:
        replacements.append(("class_description", class_description, "class"))
    for index, method in enumerate(item.get("methods_info", [])):
        description = method.get("method_description", "")
        if description:
            replacements.append((f"method_{index}", description, f"method_{index}"))

    for label, original, field_key in replacements:
        matched_original = original
        indent_added = False
        if matched_original not in skeleton and label.startswith("method_"):
            indented = textwrap.indent(original, "    ")
            if indented in skeleton:
                matched_original = indented
                indent_added = True
        if matched_original not in skeleton:
            message = f"{label} was not found in skeleton"
            if label == "class_description":
                # Some official ClassEval records contain a separately stored
                # class description whose whitespace/text is not present in
                # the released skeleton. Skipping that optional segment is
                # safe; method contracts can still be perturbed and evaluated.
                warnings.append(f"warning: skipped optional segment: {message}")
            else:
                errors.append(message)
            continue
        field_seed = _stable_seed(base_seed, item["task_id"], name, field_key)
        try:
            modified, field_errors = perturb_text(
                original,
                identifiers,
                operator,
                parameters,
                field_seed,
                protect_examples,
                max_attempts,
                protected_terms,
                protect_quoted_literals,
                protect_code_contract,
            )
        except Exception as exc:  # noqa: BLE001 - isolate failures in third-party operators
            errors.append(f"{label}: {type(exc).__name__}: {exc}")
            continue
        for message in field_errors:
            target = warnings if message.startswith("warning:") else errors
            target.append(f"{label}: {message}")
        if modified != original:
            changed_segments += 1
        replacement = textwrap.indent(modified, "    ") if indent_added else modified
        skeleton = skeleton.replace(matched_original, replacement, 1)

    for identifier in identifiers:
        if len(re.findall(rf"\b{re.escape(identifier)}\b", skeleton)) != len(
            re.findall(rf"\b{re.escape(identifier)}\b", item["skeleton"])
        ):
            errors.append(f"identifier occurrence count changed: {identifier}")

    result.update(
        {
            "skeleton": skeleton,
            "protected_identifiers": identifiers,
            "changed": skeleton != item["skeleton"],
            "applicable": bool(replacements),
            "valid": not errors,
            "validation_errors": errors,
            "validation_warnings": warnings,
            "metadata": {"changed_segments": changed_segments},
        }
    )
    return result


def perturb_all(config: dict[str, Any], selected: list[str] | None = None) -> list[Path]:
    tasks = load_classeval(config)
    write_description_manifest(config, tasks)
    definitions = load_perturbator_config(config)
    names = selected or list(definitions)
    unknown = sorted(set(names) - set(definitions))
    if unknown:
        raise ValueError(f"Unknown perturbators: {', '.join(unknown)}")

    output_dir = artifact_dir(config) / "datasets" / "perturbed"
    base_seed = int(config["experiment"].get("seed", 42))
    protect_examples = bool(config["perturbation"].get("protect_examples", True))
    normal_attempts = int(config["perturbation"].get("max_identifier_attempts", 20))
    llm_attempts = int(config["perturbation"].get("llm_identifier_attempts", 1))
    outputs: list[Path] = []
    for name in names:
        definition = definitions[name] or {}
        if definition.get("family") == "func_rename":
            operator = load_func_rename_operator(config, name)
            condition_attempts = int(definition.get("max_attempts", normal_attempts))
            rows = [
                perturb_func_rename_task(
                    task,
                    name,
                    base_seed,
                    operator,
                    _operator_parameters(definition),
                    condition_attempts,
                )
                for task in tasks
            ]
            output = output_dir / f"{name}.jsonl"
            write_jsonl(output, rows)
            outputs.append(output)
            continue
        operator = load_operator(config, name, definition)
        default_attempts = llm_attempts if name in LLM_PERTURBATORS else normal_attempts
        condition_attempts = int(definition.get("max_attempts", default_attempts))
        rows = [
            perturb_task(
                task,
                name,
                operator,
                _operator_parameters(definition),
                base_seed,
                protect_examples,
                condition_attempts,
                definition.get("protected_terms"),
                bool(definition.get("protect_quoted_literals", False)),
                definition.get("family") == "nlaugmenter",
            )
            for task in tasks
        ]
        output = output_dir / f"{name}.jsonl"
        write_jsonl(output, rows)
        outputs.append(output)
    return outputs
