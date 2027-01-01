import adbc_drivers_validation.tests.connection as connection_tests

from .plasma import get_quirks


def pytest_generate_tests(metafunc) -> None:
    return connection_tests.generate_tests([get_quirks("plasma:0.0.0")], metafunc)


class TestConnection(connection_tests.TestConnection):
    pass
