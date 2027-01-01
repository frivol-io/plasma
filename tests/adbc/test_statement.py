import adbc_drivers_validation.tests.statement as statement_tests

from .plasma import get_quirks


def pytest_generate_tests(metafunc) -> None:
    return statement_tests.generate_tests([get_quirks("plasma:0.0.0")], metafunc)


class TestStatement(statement_tests.TestStatement):
    pass
