"""Conservative, offset-based Markdown adaptation; no reference-code access."""

from __future__ import annotations

import inspect
import json
import random
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from .dataset import normalize_task
from .perturb import LLM_PERTURBATORS, _protected_count, _stable_seed


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    scope: str
    text: str


def purpose_spans(source: str) -> list[Span]:
    """Recognize class Purpose sections and one-line method Purpose bullets.

    Unknown layouts are left untouched. Fences, examples, all other fields,
    and whitespace surrounding mutable prose are retained byte-for-byte.
    """
    spans = []
    offset = 0
    section = ""
    fence = None
    for line in source.splitlines(keepends=True):
        fence_match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if fence_match:
            marker = fence_match[1]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            offset += len(line)
            continue
        if fence is not None:
            offset += len(line)
            continue
        heading = re.match(r"^\s*(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            if len(heading[1]) == 1:
                section = heading[2].strip().strip("*").lower()
            elif section != "methods":
                section = ""
            offset += len(line)
            continue
        method = re.match(r"^\s*[-*]\s+\*\*Purpose\*\*:\s*", line)
        start = None
        scope = "class"
        if section == "purpose" and line.strip():
            start = len(line) - len(line.lstrip())
        elif section == "methods" and method:
            start = method.end()
            scope = "method"
        if start is not None:
            end = len(line.rstrip())
            if end > start:
                spans.append(Span(offset + start, offset + end, scope, line[start:end]))
        offset += len(line)
    return spans


# Exact inline-code/literal preservation and conservative contract vocabulary.
_LITERALS = re.compile(
    r"`+[^`\n]*`+|\"(?:\\.|[^\"\\])*\"|(?<!\w)'(?:\\.|[^'\\])*'(?!\w)|(?<![\w.])[-+]?\d+(?:\.\d+)?(?![\w.])"
)
_CONTRACT = {"True", "False", "None", "not", "no", "never", "only", "unless", "if", "AND", "OR"}


def identifiers(source: str, class_name: str) -> list[str]:
    names = {class_name}
    for code in re.findall(r"`([^`\n]+)`", source):
        names.update(re.findall(r"\b[A-Za-z_]\w*\b", code))
    return sorted(names)


_CONTEXT_OPERATORS = {
    "recode_synonym_insertion",
    "recode_synonym_substitution",
}

_REWRITE_OPERATORS = {
    "grammatical_person_variation",
    "active_and_passive_voice_variation",
    "word_class_variation",
    "synonym_substitution",
    "recode_english_inflectional_variation",
    "recode_tense_past",
    "recode_tense_future",
}


# Links protect their URL and delimiters, while allowing the visible label to change.
_MARKUP = re.compile(r"\\`|\\\*|!?\[|\]\([^\n)]*\)|\*\*|__|(?<!\w)[*_]|[*_](?!\w)|`+")


def _sentence_ranges(text):
    """Find sentence boundaries outside inline literals and Markdown emphasis."""
    protected = list(_LITERALS.finditer(text))
    ranges = []
    start = 0
    emphasis = None
    i = 0
    while i < len(text):
        literal = next((m for m in protected if m.start() == i), None)
        if literal:
            i = literal.end()
            continue
        marker = text[i:i + 2]
        if marker in ('**', '__'):
            emphasis = None if emphasis == marker else marker if emphasis is None else emphasis
            i += 2
            continue
        if text[i] in '.!?;:' and emphasis is None and (i + 1 == len(text) or text[i + 1].isspace()):
            if text[start:i + 1].strip():
                ranges.append((start, i + 1))
            start = i + 1
        i += 1
    if text[start:].strip():
        ranges.append((start, len(text)))
    return ranges


def segmented_transform(text, name, operator, kwargs, protect_code, skipped):
    """Apply the operator only to text between protected Markdown delimiters."""
    parts = []
    start = 0
    in_code = False
    for match in _MARKUP.finditer(text):
        chunk = text[start : match.start()]
        if chunk.strip() and not (in_code and protect_code):
            leading = chunk[: len(chunk) - len(chunk.lstrip())]
            trailing = chunk[len(chunk.rstrip()) :]
            try:
                changed = operator(chunk.strip(), **kwargs).strip()
            except ValueError as exc:
                if "Sample larger than population" not in str(exc):
                    raise
                skipped.append({"text": chunk.strip(), "reason": str(exc)})
                changed = chunk.strip()
            if not changed or "\n" in changed or "\r" in changed or _MARKUP.search(changed):
                raise ValueError("operator altered Markdown structure")
            chunk = leading + changed + trailing
        parts.extend((chunk, match.group()))
        if match.group().startswith("`"):
            in_code = not in_code
        start = match.end()
    chunk = text[start:]
    if chunk.strip() and not (in_code and protect_code):
        leading = chunk[: len(chunk) - len(chunk.lstrip())]
        trailing = chunk[len(chunk.rstrip()) :]
        try:
            changed = operator(chunk.strip(), **kwargs).strip()
        except ValueError as exc:
            if "Sample larger than population" not in str(exc):
                raise
            skipped.append({"text": chunk.strip(), "reason": str(exc)})
            changed = chunk.strip()
        if not changed or "\n" in changed or "\r" in changed or _MARKUP.search(changed):
            raise ValueError("operator altered Markdown structure")
        chunk = leading + changed + trailing
    parts.append(chunk)
    return "".join(parts)


# Match whole literals first. A word inside a quoted path is protected at that
# occurrence only; its ordinary use elsewhere remains available to the operator.
_BEHAVIOR = (
    r"(?i:\b(?:at least|at most|no more than|no less than|greater than|less than|"
    r"equal to|only if|if and only if|must not|does not|cannot|without|except|"
    r"before|after|otherwise|never|unless|not|no|only|if|and|or|must)\b)"
)
_CODE_FORM = r"\b(?:[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+|[A-Za-z]+_\w+|[A-Za-z_]\w*(?=\())\b"


def contextual_transform(text, name, operator, kwargs, class_name, extra_terms):
    exact = set(extra_terms) | {class_name, "True", "False", "None"}
    words = "|".join(re.escape(word) for word in sorted(exact, key=len, reverse=True) if word)
    pattern = re.compile(
        rf"{_LITERALS.pattern}|{_MARKUP.pattern}|{_BEHAVIOR}|{_CODE_FORM}|(?<!\w)(?:{words})(?!\w)"
    )
    matches = list(pattern.finditer(text))
    prefix = "ZXQKEEP"
    while prefix.casefold() in text.casefold():
        prefix += "X"
    markers = [f"{prefix}{i}QXZ" for i in range(len(matches))]
    token_pattern = re.compile(re.escape(prefix) + r"\d+QXZ")
    pairs = list(zip(markers, matches))
    masked = text
    for marker, match in reversed(pairs):
        masked = masked[: match.start()] + marker + masked[match.end() :]
    transformed = operator(masked, **kwargs).strip()
    if token_pattern.findall(transformed) != markers:
        raise ValueError("protected placeholder missing, duplicated, changed or reordered")
    # Prevent an edit from joining prose to a protected identifier.
    for (marker, original), found in zip(pairs, token_pattern.finditer(transformed)):
        for old_edge, new_edge in (
            (text[: original.start()][-1:], transformed[: found.start()][-1:]),
            (text[original.end() :][:1], transformed[found.end() :][:1]),
        ):
            if re.match(r"\w", new_edge) and not re.match(r"\w", old_edge):
                raise ValueError(f"word attached to protected expression {original[0]!r}")
    values = {marker: match[0] for marker, match in pairs}
    restored = token_pattern.sub(lambda m: values[m[0]], transformed)
    if Counter(m[0] for m in matches) != Counter(pattern.findall(restored)):
        raise ValueError("protected expression counts changed after restoration")
    if name == "recode_synonym_insertion":
        # Every original word must still be present, in order.
        output_words = iter(re.findall(r"\w+", restored))
        if not all(word in output_words for word in re.findall(r"\w+", text)):
            raise ValueError("synonym insertion removed or replaced an original word")
    return restored


def perturb_markdown_task(
    item: dict[str, Any],
    name: str,
    operator: Callable,
    parameters: dict,
    seed: int = 42,
    attempts: int = 3,
    scopes: tuple[str, ...] = ("class", "method"),
    protected_terms: tuple[str, ...] = (),
    request_logger: Callable | None = None,
    native_rephrasing: bool = False,
    raw_classeval_rephrasing: bool = False,
    show_timing: bool = False,
) -> dict[str, Any]:
    task_started = time.perf_counter()
    if raw_classeval_rephrasing and name != "rephrasing_sentence":
        raise ValueError("raw_classeval_rephrasing only supports rephrasing_sentence")
    if attempts < 1:
        raise ValueError("attempts must be positive")
    source = item["skeleton"]
    spans = [s for s in purpose_spans(source) if s.scope in scopes]
    extract_elapsed = time.perf_counter() - task_started
    identifiers_started = time.perf_counter()
    names = [] if raw_classeval_rephrasing else identifiers(source, item["class_name"])
    protected = set() if raw_classeval_rephrasing else set(names) | _CONTRACT | set(protected_terms)
    if show_timing:
        print(f"[Pro 任务开始] {name} {item['task_id']} 片段数={len(spans)} Markdown提取={extract_elapsed:.3f}s 标识符收集={time.perf_counter()-identifiers_started:.3f}s", flush=True)
    errors, changes, skipped = [], [], []
    rewritten = source
    state = random.getstate()
    try:
        for index, span in reversed(list(enumerate(spans))):
            span_started = time.perf_counter()
            if show_timing:
                print(f"[Pro 片段开始] {item['task_id']} #{index} {span.scope} 字符数={len(span.text)}", flush=True)
            selected_sentence = None
            if name == "rephrasing_sentence" and not native_rephrasing:
                sentence_ranges = _sentence_ranges(span.text)
                if sentence_ranges:
                    chooser = random.Random(_stable_seed(seed, item["task_id"], name, str(index)))
                    start, end = chooser.choice(sentence_ranges)
                    while start < end and span.text[start].isspace():
                        start += 1
                    selected_sentence = (start, end)
            counts = {word: _protected_count(span.text, word) for word in protected}
            strict = name in LLM_PERTURBATORS
            literals = Counter(_LITERALS.findall(span.text))
            if show_timing:
                print(f"[Pro 保护词准备] {item['task_id']} #{index} 耗时={time.perf_counter()-span_started:.3f}s", flush=True)
            feedback = ""
            accepted = None
            reason = "protected content or Markdown structure changed"
            for attempt in range(attempts):
                attempt_started = time.perf_counter()
                local_seed = _stable_seed(seed, item["task_id"], name, str(index)) + attempt
                random.seed(local_seed)
                kwargs = dict(parameters)
                if "seed" in inspect.signature(operator).parameters:
                    kwargs["seed"] = local_seed
                candidate = None

                def log_request(
                    status,
                    reason="",
                    candidate=None,
                    strict=strict,
                    index=index,
                    span=span,
                    attempt=attempt,
                ):
                    if strict and request_logger:
                        request_logger(
                            {
                                "condition": name,
                                "task_id": item["task_id"],
                                "span_index": index,
                                "scope": span.scope,
                                "attempt": attempt + 1,
                                "status": status,
                                "original": span.text,
                                "response": candidate,
                                "reason": reason,
                            }
                        )

                try:
                    if strict and native_rephrasing and raw_classeval_rephrasing:
                        candidate = operator(span.text, **kwargs).strip()
                    elif strict and native_rephrasing:
                        kwargs["protected_terms"] = protected
                        kwargs["protected_literals"] = set(_LITERALS.findall(span.text))
                        api_started = time.perf_counter()
                        if show_timing:
                            print(f"[Pro API 开始] {item['task_id']} #{index} 尝试={attempt+1}", flush=True)
                        try:
                            candidate = operator(span.text, **kwargs).strip()
                        finally:
                            if show_timing:
                                print(f"[Pro API 结束] {item['task_id']} #{index} 含选句和请求={time.perf_counter()-api_started:.3f}s", flush=True)
                    elif strict:
                        selected_text = span.text
                        if selected_sentence is not None:
                            start, end = selected_sentence
                            selected_text = span.text[start:end]
                        instruction = (
                            "Rephrase the following sentence while preserving its meaning."
                            if name == "rephrasing_sentence"
                            else "Convert one statement to a question."
                        )
                        required = {w: _protected_count(selected_text, w) for w in protected if _protected_count(selected_text, w)}
                        selected_literals = Counter(_LITERALS.findall(selected_text))
                        prompt = (
                            f"{instruction} Return the complete supplied text on one line. Preserve "
                            "every requirement, condition and example. "
                            "Copy each protected term and literal exactly, case-sensitively, "
                            "with its original occurrence count. Preserve all Markdown formatting "
                            "markers exactly and in their original order. Return only the revised passage.\n"
                            f"Protected terms: {json.dumps(required)}\n"
                            f"Protected literals: {json.dumps(selected_literals)}\n"
                            f"Validation feedback: {feedback or 'first attempt'}\n"
                            f"Original passage: {selected_text}"
                        )
                        if show_timing:
                            print(f"[Pro API 开始] {item['task_id']} #{index} 尝试={attempt+1} 提示词字符数={len(prompt)}", flush=True)
                        api_started = time.perf_counter()
                        try:
                            candidate = operator(prompt, temperature=0.2, max_tokens=1024).strip()
                        finally:
                            if show_timing:
                                print(f"[Pro API 结束] {item['task_id']} #{index} 耗时={time.perf_counter()-api_started:.3f}s（含 SDK 内部重试）", flush=True)
                        if selected_sentence is not None:
                            candidate = span.text[:start] + candidate + span.text[end:]
                    elif name == "recode_back_translation":
                        if getattr(operator, "__name__", "") == "nlaugmenter_BackTranslation":
                            kwargs["_pro_translate_long"] = True
                            kwargs["_pro_max_length"] = kwargs.pop("max_length", 1024)
                        candidate = operator(span.text, **kwargs).strip()
                    elif name in _CONTEXT_OPERATORS:
                        candidate = contextual_transform(
                            span.text, name, operator, kwargs, item["class_name"], protected_terms
                        )
                    else:
                        candidate = segmented_transform(
                            span.text, name, operator, kwargs, name in _REWRITE_OPERATORS, skipped
                        ).strip()
                    validation_started = time.perf_counter()
                    if not raw_classeval_rephrasing and name != "recode_back_translation" and (
                        not candidate
                        or any(c in candidate for c in "\r\n")
                        or re.match(r"^(?:#|[-*+]\s|>|~~~)", candidate)
                        or re.findall(r"`+", candidate) != re.findall(r"`+", span.text)
                        or [m.group() for m in _MARKUP.finditer(candidate)]
                        != [m.group() for m in _MARKUP.finditer(span.text)]
                    ):
                        reason = feedback = "empty text or changed Markdown structure"
                        if show_timing:
                            print(f"[Pro Markdown检查] {item['task_id']} #{index} 耗时={time.perf_counter()-validation_started:.3f}s 结果=失败", flush=True)
                        log_request("validation_failed", reason, candidate)
                        continue
                    if show_timing:
                        print(f"[Pro Markdown检查] {item['task_id']} #{index} 耗时={time.perf_counter()-validation_started:.3f}s 结果=通过", flush=True)
                    terms_started = time.perf_counter()
                    diff = {}
                    for word, before in counts.items():
                        after = _protected_count(candidate, word)
                        if after != before:
                            diff[word] = [before, after]
                    observed = Counter(_LITERALS.findall(candidate))
                    literal_diff = {
                        w: [literals[w], observed[w]]
                        for w in literals.keys() | observed.keys()
                        if literals[w] != observed[w]
                    }
                    if strict and not raw_classeval_rephrasing and (diff or literal_diff):
                        if show_timing:
                            print(f"[Pro 保护词检查] {item['task_id']} #{index} 耗时={time.perf_counter()-terms_started:.3f}s 结果=失败", flush=True)
                        reason = feedback = (
                            f"count mismatch [required, observed]: terms={diff}, literals={literal_diff}"
                        )
                        log_request("validation_failed", reason, candidate)
                        continue
                    accepted = candidate
                    if show_timing:
                        print(f"[Pro 保护词检查] {item['task_id']} #{index} 耗时={time.perf_counter()-terms_started:.3f}s 结果=通过", flush=True)
                    log_request("success", candidate=candidate)
                    break
                except Exception as exc:  # noqa: BLE001 - isolate external operator failures
                    reason = f"{type(exc).__name__}: {exc}"
                    log_request("request_failed", type(exc).__name__)
                finally:
                    if show_timing:
                        print(f"[Pro 尝试结束] {item['task_id']} #{index} 尝试={attempt+1} 耗时={time.perf_counter()-attempt_started:.3f}s", flush=True)
            if show_timing:
                print(f"[Pro 片段结束] {item['task_id']} #{index} 状态={'通过' if accepted is not None else '失败'} 总耗时={time.perf_counter()-span_started:.3f}s", flush=True)
            if accepted is None:
                errors.append(f"span {index}: {reason}")
            elif accepted != span.text:
                rewritten = rewritten[: span.start] + accepted + rewritten[span.end :]
                changes.append(
                    {
                        **asdict(span),
                        "replacement": accepted,
                        "term_changes": diff,
                        "literal_changes": literal_diff,
                        "possible_contract_change": bool(
                            literal_diff or _CONTRACT.intersection(diff)
                        ),
                    }
                )
    finally:
        random.setstate(state)
    result = normalize_task(item)
    result.update(
        dataset="classeval_pro",
        condition=name,
        perturbator=name,
        seed=seed,
        skeleton=rewritten,
        applicable=bool(spans),
        changed=rewritten != source,
        valid=not errors or bool(changes),
        validation_errors=errors,
        protected_identifiers=names,
        metadata={
            "operator_family": (
                "llm"
                if name in LLM_PERTURBATORS
                else "back_translation"
                if name == "recode_back_translation"
                else "non_llm"
            ),
            "protected_changed": any(c["term_changes"] or c["literal_changes"] for c in changes),
            "eligible_segments": len(spans),
            "changed_segments": len(changes),
            "failed_segments": len(errors),
            "partial": bool((errors or skipped) and changes),
            "skipped_fragments": skipped,
            "changes": changes,
        },
    )
    if show_timing:
        print(f"[Pro 任务结束] {name} {item['task_id']} 耗时={time.perf_counter()-task_started:.3f}s", flush=True)
    return result
