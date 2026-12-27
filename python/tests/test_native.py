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
