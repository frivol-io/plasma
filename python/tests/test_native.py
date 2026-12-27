import threading

import pytest

from plasma import _native


def test_bundled_library_loads() -> None:
    assert _native.LIBRARY.exists()
    assert _native.abi_version() == _native.ABI_VERSION


def test_missing_library_says_how_to_fix(monkeypatch, tmp_path) -> None:
    _native.library.cache_clear()
    monkeypatch.setattr(_native, "LIBRARY", tmp_path / "libplasma.so")
    try:
        with pytest.raises(ImportError, match="reinstall blood-plasma"):
            _native.library()
    finally:
        _native.library.cache_clear()


def force_trap():
    _native.call("plasma_arrow_roundtrip", 0, 0, 0, 0, 0, 0, None, 16)


def test_trap_raises_and_the_library_keeps_working() -> None:
    with pytest.raises(_native.EngineError, match="plasma_arrow_roundtrip stopped: trap") as caught:
        force_trap()
    assert caught.value.code != 0
    assert _native.abi_version() == _native.ABI_VERSION


def test_calls_from_many_threads() -> None:
    results = []
    errors = []

    def work() -> None:
        results.append(_native.abi_version())
        try:
            force_trap()
        except _native.EngineError as error:
            errors.append(error.code)
        results.append(_native.abi_version())

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [_native.ABI_VERSION] * 16
    assert len(errors) == 8 and all(errors)
