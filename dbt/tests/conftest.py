"""Shared fixtures for the dbt-plasma tests.

Running these from the repository root (`uv run --no-sync pytest dbt/tests`) puts this
project directory on `sys.path`, so `dbt.adapters.plasma` resolves through the
`pkgutil.extend_path` namespace packages, with or without dbt-core installed.
"""

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))
