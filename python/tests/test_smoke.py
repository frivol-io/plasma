import re

import plasma


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", plasma.__version__)
