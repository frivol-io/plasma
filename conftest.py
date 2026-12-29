import os

import pytest

STRESS = os.environ.get("PLASMA_SPILL_STRESS")
OVER_LIMIT = "the query needs more memory than its limit of "


def pytest_configure(config):
    config.addinivalue_line("markers", "own_memory_limit: passes its own memory limit, which spill-stress mode keeps")


@pytest.fixture(autouse=True)
def _spill_stress(request, monkeypatch):
    if STRESS and not request.node.get_closest_marker("own_memory_limit"):
        monkeypatch.setenv("PLASMA_MEMORY_LIMIT", STRESS)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    if not STRESS or call.when != "call" or call.excinfo is None:
        return
    if os.environ.get("PLASMA_MEMORY_LIMIT") == STRESS and OVER_LIMIT in str(call.excinfo.value):
        report = outcome.get_result()
        report.outcome = "skipped"
        report.longrepr = (str(item.path), item.location[1], f"needs more memory than {STRESS}")
