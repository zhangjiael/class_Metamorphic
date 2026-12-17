"""ClassEval-Pro method renaming with condition-specific executable tests."""

import ast
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .dataset import normalize_task
from .func_rename import build_rename_map, rename_skeleton, rename_tests

_HEADING = re.compile(r"^##\s+`([A-Za-z_]\w*)\s*\(", re.MULTILINE)
_FENCE = re.compile(r"(^[ \t]*```[^\n]*\n.*?^[ \t]*```[ \t]*$)", re.MULTILINE | re.DOTALL)
_INLINE_CODE = re.compile(r"(?P<ticks>`+)(?P<body>[^`\n]*)(?P=ticks)")


def rename_spec(source, class_name, mapping):
    blocks = _FENCE.split(source)
    # Examples often share one instance across multiple code fences.
    owners = {class_name, "self", "cls"}
    for block in blocks[1::2]:
        owners.update(re.findall(rf"\b(\w+)\s*=\s*{re.escape(class_name)}\s*\(", block))
    names = "|".join(map(re.escape, mapping))
    owner = "|".join(map(re.escape, owners))
    attr = re.compile(rf"(?<![\w.])((?:{owner})\.)(?:({names}))\b")
    bare = re.compile(rf"(?<![\w.])({names})(?=\s*\(|`)")
    # Inline diagrams often label a method as '(method_name)' without a call.
    # Restrict this rule to a standalone identifier in parentheses, rather than
    # replacing arbitrary matching words, string values, or other.method names.
    diagram_ref = re.compile(rf"(?<=\()\s*({names})\s*(?=\))")

    def rename_diagram(match):
        body = match.group("body")
        # A quoted token is a literal rather than a method reference.
        if '"' in body or "'" in body:
            return match.group()
        body = diagram_ref.sub(lambda m: m.group().replace(m[1], mapping[m[1]]), body)
        return match.group("ticks") + body + match.group("ticks")

    for i, block in enumerate(blocks):
        if i % 2:
            # Skip quoted values and comments in Python examples.
            import io
            import tokenize

            body = block.split("\n", 1)[1].rsplit("\n", 1)[0]
            lines = body.splitlines(keepends=True)
            offsets = [0]
            for line in lines:
                offsets.append(offsets[-1] + len(line))
            tokens = list(tokenize.generate_tokens(io.StringIO(body).readline))
            edits = []
            for j, t in enumerate(tokens):
                if (
                    j >= 2
                    and t.type == tokenize.NAME
                    and t.string in mapping
                    and tokens[j - 1].string == "."
                    and tokens[j - 2].string in owners
                    and (j < 3 or tokens[j - 3].string != ".")
                ):
                    edits.append(
                        (
                            offsets[t.start[0] - 1] + t.start[1],
                            offsets[t.end[0] - 1] + t.end[1],
                            mapping[t.string],
                        )
                    )
            for start, end, new in reversed(edits):
                body = body[:start] + new + body[end:]
            blocks[i] = block.split("\n", 1)[0] + "\n" + body + "\n" + block.rsplit("\n", 1)[1]
        else:
            block = _INLINE_CODE.sub(rename_diagram, block)
            blocks[i] = bare.sub(
                lambda m: mapping[m[1]], attr.sub(lambda m: m[1] + mapping[m[2]], block)
            )
    return "".join(blocks)


def check_reference(config, code, tests, classes):
    # Remove only the entry guard; patch targets referring to __main__ keep working.
    tree = ast.parse(tests)
    lines = tests.splitlines(keepends=True)
    for node in reversed(tree.body):
        if isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'":
            del lines[node.lineno - 1 : node.end_lineno]
    runner = (
        "\nimport unittest, sys\n"
        f"suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in [{', '.join(classes)}])\n"
        "sys.exit(0 if suite.countTestCases() and unittest.TextTestRunner().run(suite).wasSuccessful() else 1)"
    )
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "reference.py"
        p.write_text(code + "\n" + "".join(lines) + runner, encoding="utf-8")
        run = subprocess.run(
            [config["evaluation"].get("python_executable", sys.executable), "-I", str(p)],
            cwd=tmp,
            check=False,
            capture_output=True,
            timeout=config["evaluation"].get("timeout_seconds", 20),
        )
    if run.returncode:
        raise ValueError(run.stderr.decode("utf-8", "replace")[-1600:] or "reference suite failed")


def perturb_rename(config, item, name, operator, parameters, attempts):
    seed = config["experiment"].get("seed", 42)
    row = normalize_task(item)
    row.update(
        dataset="classeval_pro", condition=name, perturbator=name, seed=seed, method_rename_map={}
    )
    try:
        cls = item["class_name"]
        target = next(
            (
                n
                for n in ast.parse(item["solution_code"]).body
                if isinstance(n, ast.ClassDef) and n.name == cls
            ),
            None,
        )
        if target is None:
            raise ValueError("reference class missing")
        functions = {
            n.name for n in target.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        declarations = list(dict.fromkeys(_HEADING.findall(_FENCE.sub("", item["skeleton"]))))
        methods = [
            n
            for n in declarations
            if n in functions and not (n.startswith("__") and n.endswith("__"))
        ]
        row["applicable"] = bool(methods)
        mapping, warnings = build_rename_map(
            {"task_id": item["task_id"], "methods_info": [{"method_name": n} for n in methods]},
            name,
            seed,
            operator,
            parameters,
            attempts,
        )
        occupied = (
            set(dir(object))
            | functions
            | {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
            | {n.attr for n in ast.walk(target) if isinstance(n, ast.Attribute)}
        )
        mapping = {k: v for k, v in mapping.items() if v not in occupied and v != cls}
        row.update(validation_warnings=warnings, metadata={"renamed_methods": len(mapping)})
        if mapping:
            skeleton = rename_spec(item["skeleton"], cls, mapping)
            tests = rename_tests(item["test"], cls, mapping)
            code = rename_skeleton(item["solution_code"], cls, mapping)
            check_reference(config, item["solution_code"], item["test"], item["test_classes"])
            check_reference(config, code, tests, item["test_classes"])
            row.update(skeleton=skeleton, test=tests, changed=True, method_rename_map=mapping)
    except (
        ValueError,
        SyntaxError,
        IndentationError,
        subprocess.TimeoutExpired,
        __import__("tokenize").TokenError,
    ) as exc:
        row.update(valid=False, changed=False, validation_errors=[str(exc)])
    return row
