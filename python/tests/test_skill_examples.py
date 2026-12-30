import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check-skill-examples.py"
SKILL = ROOT / "skills" / "plasma" / "SKILL.md"

spec = importlib.util.spec_from_file_location("check_skill_examples", SCRIPT)
check_skill_examples = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = check_skill_examples
spec.loader.exec_module(check_skill_examples)


def make_block(code: str, number: int = 1, line: int = 1):
    return check_skill_examples.Block(SKILL, number, line, code)


def test_skill_has_nine_python_blocks():
    blocks = check_skill_examples.extract_python_blocks(SKILL)
    assert len(blocks) == 9
    assert all(block.code.strip() for block in blocks)
    assert [block.line for block in blocks] == sorted(block.line for block in blocks)


def test_extraction_skips_other_languages(tmp_path):
    skill = tmp_path / "SKILL.md"
    skill.write_text(
        "# Skill\n"
        "\n"
        "```python\n"
        "print(1)\n"
        "```\n"
        "\n"
        "```sql\n"
        "SELECT 1;\n"
        "```\n"
        "\n"
        "```python\n"
        "print(2)\n"
        "```\n"
        "\n"
        "text with ```python inside a paragraph is not a fence\n"
    )
    blocks = check_skill_examples.extract_python_blocks(skill)
    assert [block.code for block in blocks] == ["print(1)\n", "print(2)\n"]
    assert [block.number for block in blocks] == [1, 2]


def test_extraction_rejects_unterminated_block(tmp_path):
    skill = tmp_path / "SKILL.md"
    skill.write_text("```python\nprint(1)\n")
    with pytest.raises(ValueError, match="unterminated python code block"):
        check_skill_examples.extract_python_blocks(skill)


def test_run_block_passes_on_success():
    ok, output = check_skill_examples.run_block(make_block("print('hi')"), [sys.executable])
    assert ok
    assert output == "hi"


def test_run_block_reports_failure():
    code = "import sys\nprint('boom', file=sys.stderr)\nsys.exit(3)\n"
    ok, output = check_skill_examples.run_block(make_block(code), [sys.executable])
    assert not ok
    assert "boom" in output


def test_run_block_runs_in_temp_dir_with_fixture():
    code = (
        "from pathlib import Path\n"
        f"assert Path('fixture.csv').read_text() == {check_skill_examples.FIXTURE_CSV!r}\n"
        "assert Path('example_1.py').is_file()\n"
        "print('fixture ok')\n"
    )
    ok, output = check_skill_examples.run_block(make_block(code), [sys.executable])
    assert ok, output
    assert output == "fixture ok"


def test_run_block_times_out():
    ok, output = check_skill_examples.run_block(
        make_block("import time\ntime.sleep(60)\n"), [sys.executable], timeout=5
    )
    assert not ok
    assert "timed out" in output
