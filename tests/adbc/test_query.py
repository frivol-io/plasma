import adbc_drivers_validation.tests.query as query_tests

from .plasma import get_quirks


def pytest_generate_tests(metafunc) -> None:
    return query_tests.generate_tests([get_quirks("plasma:0.0.0")], metafunc)


class TestQuery(query_tests.TestQuery):
    pass
