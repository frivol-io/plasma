"""Every .test file in this directory must parse; the parser must reject malformed input."""

from pathlib import Path

import pytest

from runner import ParseError, parse, run_file

HERE = Path(__file__).parent
FILES = sorted(HERE.rglob("*.test"))


def test_there_are_test_files() -> None:
    assert FILES, "expected at least one .test file"


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(HERE)))
def test_file_parses(path: Path) -> None:
    assert run_file(path)


def test_query_records_keep_types_and_results() -> None:
    (record,) = parse("query IT rowsort\nSELECT 1, 'a'\n----\n1\na\n")
    assert record.types == "IT"
    assert record.sort == "rowsort"
    assert record.expected == ["1", "a"]


@pytest.mark.parametrize(
    "text",
    [
        "statement maybe\nSELECT 1\n",
        "query X\nSELECT 1\n----\n1\n",
        "query I\nSELECT 1\n",
        "frobnicate\n",
    ],
)
def test_malformed_input_is_rejected(text: str) -> None:
    with pytest.raises(ParseError):
        parse(text)
