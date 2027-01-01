import os

import adbc_drivers_validation.model
import adbc_drivers_validation.tests.conftest as suite_conftest
import pytest
from adbc_drivers_validation.tests.conftest import (  # noqa: F401
    conn,
    conn_factory,
    db_kwargs,
    manual_test,
    noci,
    pytest_collection_modifyitems,
)

from .plasma import get_quirks


def pytest_addoption(parser: pytest.Parser) -> None:
    suite_conftest.pytest_addoption(parser)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "requires_features: test needs driver features (suite mark)")


@pytest.fixture(scope="session")
def driver(request: pytest.FixtureRequest) -> adbc_drivers_validation.model.DriverQuirks:
    return get_quirks(request.param)


@pytest.fixture(scope="session")
def driver_path(driver: adbc_drivers_validation.model.DriverQuirks) -> str:
    path = os.environ.get("PLASMA_ADBC_DRIVER")
    if not path:
        pytest.skip("set PLASMA_ADBC_DRIVER to the built libplasma_adbc (see scripts/adbc_validation_suite.py)")
    return path
