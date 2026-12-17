from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .config import artifact_dir, load_perturbator_config
from .io_utils import read_jsonl, write_json

SYSTEM_PROMPT = """You are an expert Python programmer.
Complete the requested Python class according to the provided class skeleton.
Return only executable Python code. Implement the complete class and all required methods.
Preserve all class names, method names, signatures, parameters, and imports.
Do not include explanations, Markdown fences, tests, or example usage."""


def extract_code(content: str) -> str:
    content = content.strip()
    match = re.search(r"```(?:python)?\s*(.*?)```", content, re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else content


def _client(config: dict[str, Any]):
    from openai import OpenAI

    generation = config["generation"]
    api_key = os.getenv(generation["api_key_env"])
    if not api_key:
        raise RuntimeError(f"Missing API key: {generation['api_key_env']}")
    base_url = os.getenv(generation["base_url_env"]) or None
    return OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=float(generation.get("timeout_seconds", 180)),
        max_retries=int(generation.get("max_retries", 3)),
    )


def _conditions(config: dict[str, Any], condition: str) -> list[str]:
    if condition == "all":
        return ["original", *load_perturbator_config(config).keys()]
    return [part.strip() for part in condition.split(",") if part.strip()]


def generate(config: dict[str, Any], condition: str = "all") -> list[Path]:
    client = _client(config)
    model = os.getenv(config["generation"]["model_env"])
    if not model:
        raise RuntimeError(f"Missing model name: {config['generation']['model_env']}")

    run_dir = artifact_dir(config)
    outputs: list[Path] = []
    for name in _conditions(config, condition):
        dataset_path = (
            run_dir / "datasets" / "original.jsonl"
            if name == "original"
            else run_dir / "datasets" / "perturbed" / f"{name}.jsonl"
        )
        rows = read_jsonl(dataset_path)
        generated: list[dict[str, Any]] = []
        for row in rows:
            predictions: list[str] = []
            if row.get("valid", True):
                for sample_index in range(
                    int(config["generation"].get("n_samples", 1))
                ):
                    prompt = (
                        f"Complete the class {row['class_name']} in the following skeleton:\n\n"
                        f"{row['skeleton']}"
                    )
                    response = client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": prompt},
                        ],
                        temperature=float(config["generation"].get("temperature", 0)),
                        max_tokens=int(config["generation"].get("max_tokens", 8192)),
                    )
                    content = response.choices[0].message.content or ""
                    code = extract_code(content)
                    predictions.append(code)
                    print(
                        f"[CODE API OK] condition={name} task={row['task_id']} "
                        f"sample={sample_index + 1} chars={len(code)}"
                    )
            generated.append(
                {
                    "task_id": row["task_id"],
                    "condition": name,
                    "changed": row.get("changed", False),
                    "valid": row.get("valid", True),
                    "predict": predictions,
                }
            )
        output = run_dir / "generations" / f"{name}.json"
        write_json(output, generated)
        outputs.append(output)
    return outputs

