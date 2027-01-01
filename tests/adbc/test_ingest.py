import adbc_drivers_validation.tests.ingest as ingest_tests

from .plasma import get_quirks


def pytest_generate_tests(metafunc) -> None:
    return ingest_tests.generate_tests([get_quirks("plasma:0.0.0")], metafunc)


class TestIngest(ingest_tests.TestIngest):
    pass
