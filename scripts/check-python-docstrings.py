#!/usr/bin/env python3
"""Fail when a public object in python/plasma lacks a docstring with an example."""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "python" / "plasma"


def check_file(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name.startswith("_") and node.name != "__init__":
                continue
            doc = ast.get_docstring(node)
            if not doc:
                problems.append(f"{path}:{node.lineno}: `{node.name}` has no docstring")
            elif ">>>" not in doc:
                problems.append(f"{path}:{node.lineno}: `{node.name}` docstring has no runnable example (`>>>`)")
    return problems


def main() -> int:
    all_problems = []
    for py in sorted(ROOT.rglob("*.py")):
        if "__pycache__" in str(py):
            continue
        all_problems.extend(check_file(py))
    if all_problems:
        for p in all_problems:
            print(p, file=sys.stderr)
        print(f"\n{len(all_problems)} public object(s) missing docstrings with examples", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
