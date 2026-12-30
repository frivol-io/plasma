#!/usr/bin/env python3
"""Run every python code block in the agent skills so the examples cannot rot."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"

FENCE = re.compile(r"^```(?P<info>\S*)\s*$")

FIXTURE_NAME = "fixture.csv"
FIXTURE_CSV = "city,qty\nOslo,2\nLima,5\nOslo,3\n"

TIMEOUT_SECONDS = 300


@dataclass
class Block:
    skill: Path
    number: int
    line: int
    code: str


def extract_python_blocks(skill: Path) -> list[Block]:
    blocks: list[Block] = []
    in_python = False
    start = 0
    lines: list[str] = []
    for lineno, raw in enumerate(skill.read_text().splitlines(), 1):
        fence = FENCE.match(raw.strip())
        if fence and not in_python:
            if fence.group("info") == "python":
                in_python = True
                start = lineno
                lines = []
            continue
        if fence and in_python:
            blocks.append(Block(skill, len(blocks) + 1, start, "\n".join(lines) + "\n"))
            in_python = False
            continue
        if in_python:
            lines.append(raw)
    if in_python:
        raise ValueError(f"{skill}:{start}: unterminated python code block")
    return blocks


def uv_python_command() -> list[str]:
    return ["uv", "run", "--no-sync", "--project", str(ROOT), "python"]


def run_block(block: Block, command: list[str], timeout: float = TIMEOUT_SECONDS) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="plasma-skill-example-") as tmp:
        workdir = Path(tmp)
        (workdir / FIXTURE_NAME).write_text(FIXTURE_CSV)
        script = workdir / f"example_{block.number}.py"
        script.write_text(block.code)
        try:
            proc = subprocess.run(
                [*command, script.name],
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return False, f"timed out after {timeout}s"
    output = (proc.stdout + proc.stderr).strip()
    return proc.returncode == 0, output


def main(command: list[str] | None = None) -> int:
    command = command or uv_python_command()
    skills = sorted(SKILLS_DIR.glob("*/SKILL.md"))
    if not skills:
        print(f"no skills found under {SKILLS_DIR}", file=sys.stderr)
        return 1
    failures: list[str] = []
    total = 0
    for skill in skills:
        for block in extract_python_blocks(skill):
            total += 1
            where = f"{skill.relative_to(ROOT)} example {block.number} (line {block.line})"
            ok, output = run_block(block, command)
            if ok:
                print(f"ok    {where}")
                continue
            failures.append(where)
            print(f"FAIL  {where}")
            if output:
                print("\n".join(f"  {line}" for line in output.splitlines()))
    if failures:
        print(f"\n{len(failures)} of {total} skill example(s) failed", file=sys.stderr)
        return 1
    print(f"{total} skill example(s) passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
