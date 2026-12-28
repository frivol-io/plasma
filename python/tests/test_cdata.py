import ctypes
import datetime
import decimal
import resource
import sys

import pyarrow as pa
import pytest

from plasma import _native

SCHEMA_SLOTS = 9
ARRAY_SLOTS = 10
RELEASE_SCHEMA_SLOT = 7
RELEASE_ARRAY_SLOT = 8
RELEASE = ctypes.CFUNCTYPE(None, ctypes.c_void_p)


@pytest.fixture(scope="session")
def lib():
    return _native.library()


def address(fn):
    return ctypes.cast(fn, ctypes.c_void_p).value


def release(struct, slot):
    callback = struct[slot]
    if callback:
        RELEASE(callback)(ctypes.addressof(struct))


def roundtrip(lib, value):
    in_schema = (ctypes.c_uint64 * SCHEMA_SLOTS)()
    in_array = (ctypes.c_uint64 * ARRAY_SLOTS)()
    out_schema = (ctypes.c_uint64 * SCHEMA_SLOTS)()
    out_array = (ctypes.c_uint64 * ARRAY_SLOTS)()
    value._export_to_c(ctypes.addressof(in_array), ctypes.addressof(in_schema))
    error = ctypes.create_string_buffer(256)
    failed = lib.plasma_arrow_roundtrip(
        ctypes.addressof(in_schema),
        ctypes.addressof(in_array),
        ctypes.addressof(out_schema),
        ctypes.addressof(out_array),
        address(lib.plasma_arrow_release_schema),
        address(lib.plasma_arrow_release_array),
        error,
        len(error),
    )
    release(in_array, RELEASE_ARRAY_SLOT)
    release(in_schema, RELEASE_SCHEMA_SLOT)
    if failed:
        raise ValueError(error.raw[:failed].decode())
    kind = pa.RecordBatch if isinstance(value, pa.RecordBatch) else pa.Array
    return kind._import_from_c(ctypes.addressof(out_array), ctypes.addressof(out_schema))


CASES = [
    pa.array([True, None, False], pa.bool_()),
    pa.array([1, None, -3], pa.int8()),
    pa.array([1, None, -3], pa.int16()),
    pa.array([1, None, -3], pa.int32()),
    pa.array([1, None, -(2**63)], pa.int64()),
    pa.array([1, None, 255], pa.uint8()),
    pa.array([1, None, 65535], pa.uint16()),
    pa.array([1, None, 2**32 - 1], pa.uint32()),
    pa.array([1, None, 2**64 - 1], pa.uint64()),
    pa.array([1.5, None, float("inf")], pa.float32()),
    pa.array([1.5, None, -0.0], pa.float64()),
    pa.array(["a", None, "a string longer than twelve"], pa.string()),
    pa.array(["a", None, "é"], pa.large_string()),
    pa.array([b"\x00\x01", None, b""], pa.binary()),
    pa.array([b"x", None, b"y" * 40], pa.large_binary()),
    pa.array(["short", None, "a string longer than twelve"], pa.string_view()),
    pa.array([b"short", None, b"z" * 30], pa.binary_view()),
    pa.array([datetime.date(2024, 2, 29), None], pa.date32()),
    pa.array([datetime.datetime(2024, 3, 1, 12, 34, 56, 500000), None], pa.timestamp("us")),
    pa.array([datetime.datetime(2024, 3, 1), None], pa.timestamp("ns", tz="UTC")),
    pa.array([1, None], pa.duration("ms")),
    pa.array([], pa.int64()),
    pa.array([decimal.Decimal("1.25"), None, decimal.Decimal("-99999999999999999.99")], pa.decimal128(19, 2)),
    pa.array([decimal.Decimal("12345678901234567890123456789012345678"), decimal.Decimal(-1)], pa.decimal128(38, 0)),
]


@pytest.mark.parametrize("array", CASES, ids=lambda a: str(a.type))
def test_arrays_round_trip(lib, array):
    out = roundtrip(lib, array)
    assert out.type == array.type
    assert out.equals(array)


def test_slices_round_trip(lib):
    array = pa.array([f"value {i}" if i % 3 else None for i in range(100)])
    assert roundtrip(lib, array.slice(7, 20)).equals(array.slice(7, 20))
    numbers = pa.array([i if i % 5 else None for i in range(100)], pa.int32())
    assert roundtrip(lib, numbers.slice(13, 50)).equals(numbers.slice(13, 50))


def test_record_batches_round_trip(lib):
    batch = pa.record_batch(
        [pa.array([1, 2, None]), pa.array(["x", None, "z"]), pa.array([True, False, None])],
        schema=pa.schema([pa.field("id", pa.int64(), nullable=False), ("name", pa.string()), ("ok", pa.bool_())]),
    )
    out = roundtrip(lib, batch.slice(0, 2))
    assert out.equals(batch.slice(0, 2))
    assert out.schema.field("id").nullable is False


POINT = pa.struct([pa.field("x", pa.int64(), nullable=False), ("label", pa.string())])

NESTED = [
    pa.array([[1, 2], None, [], [None, 4]], pa.list_(pa.int64())),
    pa.array([["a"], None, ["b", "c"]], pa.large_list(pa.string())),
    pa.array([[1, 2], None, [3, None]], pa.list_(pa.int32(), 2)),
    pa.array([{"x": 1, "label": "a"}, None, {"x": 3, "label": None}], POINT),
    pa.array([[("a", 1), ("b", None)], None, []], pa.map_(pa.string(), pa.int64())),
    pa.array([[{"x": 1, "label": "p"}], [], None], pa.list_(POINT)),
    pa.array([[[[1]], [[2, 3], []]], None], pa.list_(pa.list_(pa.list_(pa.int64())))),
    pa.array([], pa.list_(pa.int64())),
]


@pytest.mark.parametrize("array", NESTED, ids=lambda a: str(a.type))
def test_nested_arrays_round_trip(lib, array):
    out = roundtrip(lib, array)
    assert out.type == array.type
    assert out.equals(array)


def test_nested_slices_round_trip(lib):
    lists = pa.array([[i] * (i % 4) if i % 5 else None for i in range(60)], pa.list_(pa.int64()))
    assert roundtrip(lib, lists.slice(11, 30)).equals(lists.slice(11, 30))
    points = pa.array([{"x": i, "label": str(i)} if i % 3 else None for i in range(40)], POINT)
    assert roundtrip(lib, points.slice(5, 20)).equals(points.slice(5, 20))


def test_unsupported_types_raise_a_clear_error(lib):
    with pytest.raises(ValueError, match="Arrow format 'd:40,2,256' is not supported yet"):
        roundtrip(lib, pa.array([1], pa.decimal256(40, 2)))
    with pytest.raises(ValueError, match="dictionary-encoded arrays are not supported yet"):
        roundtrip(lib, pa.array(["a", "b", "a"]).dictionary_encode())


def test_nan_survives(lib):
    out = roundtrip(lib, pa.array([float("nan")], pa.float64()))
    assert out[0].as_py() != out[0].as_py()


def peak_rss_mb():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 2**20 if sys.platform == "darwin" else peak / 2**10


def test_repeated_round_trips_release_everything(lib):
    array = pa.array(["a string longer than twelve"] * 100_000)
    for _ in range(5):
        roundtrip(lib, array)
    before = peak_rss_mb()
    for _ in range(200):
        roundtrip(lib, array)
    assert peak_rss_mb() - before < 200
