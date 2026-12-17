from __future__ import annotations

import argparse
from pathlib import Path

from .config import load_config
from .dataset import prepare_dataset
from .evaluation import evaluate
from .generation import generate
from .metrics import calculate_metrics
from .perturb import perturb_all


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="classeval-perturbator")
    parser.add_argument("--config", default="configs/demo.yaml")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("prepare", help="Normalize ClassEval")
    perturb = subparsers.add_parser("perturb", help="Generate perturbed datasets")
    perturb.add_argument("--names", default="all", help="all or comma-separated names")
    generation = subparsers.add_parser("generate", help="Generate classes through an API")
    generation.add_argument("--condition", default="all")
    evaluation = subparsers.add_parser("evaluate", help="Execute ClassEval tests")
    evaluation.add_argument("--condition", default="all")
    subparsers.add_parser("metrics", help="Calculate functional and robustness metrics")
    subparsers.add_parser("run-demo", help="Run the entire demo pipeline")
    return parser


def _show(paths: list[Path] | Path) -> None:
    values = [paths] if isinstance(paths, Path) else paths
    for value in values:
        print(value)


def main() -> None:
    args = _parser().parse_args()
    config = load_config(args.config)
    if args.command == "prepare":
        _show(prepare_dataset(config))
    elif args.command == "perturb":
        selected = None if args.names == "all" else args.names.split(",")
        _show(perturb_all(config, selected))
    elif args.command == "generate":
        _show(generate(config, args.condition))
    elif args.command == "evaluate":
        _show(evaluate(config, args.condition))
    elif args.command == "metrics":
        _show(calculate_metrics(config))
    elif args.command == "run-demo":
        _show(prepare_dataset(config))
        _show(perturb_all(config))
        _show(generate(config, "all"))
        _show(evaluate(config, "all"))
        _show(calculate_metrics(config))

