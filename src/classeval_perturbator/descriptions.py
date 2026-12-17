from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

from .config import artifact_dir
from .io_utils import write_json

_PROTECTED_FIELD_PREFIXES = (
    ":param",
    ":parameter",
    ":arg",
    ":argument",
    ":key",
    ":keyword",
    ":type",
    ":return",
    ":returns",
    ":rtype",
    ":raise",
    ":raises",
    ":yield",
    ":yields",
    ":ytype",
)


def split_transformable_description(text: str) -> tuple[str, str, str]:
    """Split a ClassEval description into protected prefix, prose, and suffix.

    Only the leading functional prose inside the docstring is transformable.
    Signatures, docstring delimiters, Sphinx fields, doctests, and closing
    delimiters remain byte-for-byte unchanged.
    """
    lines = text.splitlines(keepends=True)
    delimiter_indices = [
        index for index, line in enumerate(lines) if '"""' in line or "'''" in line
    ]
    if len(delimiter_indices) < 2:
        return text, "", ""

    opening = delimiter_indices[0]
    closing = delimiter_indices[-1]
    start = opening + 1
    stop = closing
    for index in range(start, closing):
        stripped = lines[index].lstrip().lower()
        if stripped.startswith(">>>") or stripped.startswith(_PROTECTED_FIELD_PREFIXES):
            stop = index
            break

    # Keep blank lines outside the mutable span so no perturbator receives an
    # empty/whitespace-only sentence at either edge.
    while start < stop and not lines[start].strip():
        start += 1
    while stop > start and not lines[stop - 1].strip():
        stop -= 1

    return "".join(lines[:start]), "".join(lines[start:stop]), "".join(lines[stop:])


def extracted_text(description: str) -> str:
    """Return the readable prose that is actually eligible for perturbation."""
    _, mutable, _ = split_transformable_description(description)
    return textwrap.dedent(mutable).strip()


def build_description_manifest(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    manifest: list[dict[str, Any]] = []
    for task in tasks:
        methods = []
        for method in task.get("methods_info", []):
            description = extracted_text(method.get("method_description", ""))
            if description:
                methods.append(
                    {
                        "method_name": method.get("method_name"),
                        "description": description,
                    }
                )
        manifest.append(
            {
                "task_id": task["task_id"],
                "class_name": task["class_name"],
                "class_description": extracted_text(task.get("class_description", "")),
                "methods": methods,
            }
        )
    return manifest


def write_description_manifest(config: dict[str, Any], tasks: list[dict[str, Any]]) -> Path:
    output = artifact_dir(config) / "description.json"
    write_json(output, build_description_manifest(tasks))
    return output
