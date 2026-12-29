from pathlib import Path

pytest_plugins = ["pytester"]

ROOT_CONFTEST = Path(__file__).parents[2] / "conftest.py"


def test_spill_stress_skips_only_queries_that_need_more_memory(pytester, monkeypatch):
    pytester.makeconftest(ROOT_CONFTEST.read_text())
    pytester.makepyfile(
        """
        import os
        import pytest

        def over_limit():
            raise RuntimeError("the query needs more memory than its limit of 1024 bytes: it holds 0 bytes")

        def test_refused():
            assert os.environ["PLASMA_MEMORY_LIMIT"] == "1KiB"
            over_limit()

        def test_wrong_answer():
            assert 1 == 2

        @pytest.mark.own_memory_limit
        def test_own_limit_refused():
            over_limit()

        def test_own_limit_from_env(monkeypatch):
            monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "16MiB")
            over_limit()
        """
    )
    monkeypatch.setenv("PLASMA_SPILL_STRESS", "1KiB")
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")
    result.assert_outcomes(skipped=1, failed=3)
    monkeypatch.delenv("PLASMA_SPILL_STRESS")
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")
    result.assert_outcomes(failed=4)
