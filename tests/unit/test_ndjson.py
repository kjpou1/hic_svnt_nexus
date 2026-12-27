"""Framing and record validation of newline-delimited JSON."""

import json
import tracemalloc
from collections.abc import AsyncIterator

import pytest

from hic_svnt_nexus.inference.protocols.ndjson import NdjsonError, parse_object, read_ndjson

SECRET = "skmarker5ecret"
MALFORMED = "not a JSON object"
TRUNCATED = "ended inside a record"
TOO_LONG = "too long"
REPEATED = "repeats a key"


async def send(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


async def read(*chunks: bytes, limit: int = 1000) -> list[dict[str, object]]:
    return [record async for record in read_ndjson(send(*chunks), max_record_bytes=limit)]


async def read_until_error(
    *chunks: bytes, limit: int = 1000
) -> tuple[list[dict[str, object]], NdjsonError]:
    records: list[dict[str, object]] = []
    with pytest.raises(NdjsonError) as caught:
        async for record in read_ndjson(send(*chunks), max_record_bytes=limit):
            records.append(record)
    return records, caught.value


def split(data: bytes, size: int) -> list[bytes]:
    return [data[start : start + size] for start in range(0, len(data), size)]


# Framing


@pytest.mark.parametrize("size", [1, 2, 3, 7, 1000])
async def test_chunk_boundaries_do_not_matter(size: int) -> None:
    # Characters of one to four bytes in UTF-8, which chunks cut in two.
    records: list[dict[str, object]] = [{"text": "a é € 😀"}, {"text": " \n"}, {"done": True}]
    data = b"".join(json.dumps(r, ensure_ascii=False).encode() + b"\n" for r in records)
    assert await read(*split(data, size)) == records


@pytest.mark.parametrize("separator", ["\u0085", "\u2028", "\u2029"])
@pytest.mark.parametrize("size", [1, 1000])
async def test_unicode_separators_are_text(separator: str, size: int) -> None:
    data = f'{{"text":"a{separator}b"}}\n'.encode()
    assert await read(*split(data, size)) == [{"text": f"a{separator}b"}]


async def test_empty_chunks_and_blank_lines_are_skipped() -> None:
    assert await read(b"", b"\n \t\r\n", b'{"a":1}\r\n', b"", b'\n{"b":2}\n', b" ") == [
        {"a": 1},
        {"b": 2},
    ]


async def test_records_are_delivered_as_soon_as_they_are_complete() -> None:
    sent: list[int] = []

    async def chunks() -> AsyncIterator[bytes]:
        for number in range(2):
            sent.append(number)
            yield b'{"n":%d}\n' % number

    records = read_ndjson(chunks(), max_record_bytes=100)
    assert sent == []
    assert await anext(records) == {"n": 0}
    assert sent == [0]
    await records.aclose()


# End of the input


async def test_empty_input_has_no_records() -> None:
    assert await read() == []


async def test_last_record_may_lack_its_newline() -> None:
    assert await read(b'{"a":1}\n{"b"', b":2}") == [{"a": 1}, {"b": 2}]


@pytest.mark.parametrize("rest", [b'{"b":', b'{"b":"\xc3', b"{"])
async def test_input_that_ends_inside_a_record_is_an_error(rest: bytes) -> None:
    records, error = await read_until_error(b'{"a":1}\n', rest)
    assert records == [{"a": 1}]
    assert TRUNCATED in str(error)


# Malformed records


@pytest.mark.parametrize(
    "line",
    [
        b"text",
        b'{"a":1} {"b":2}',
        b'{"a":1,}',
        b"[1]",
        b"1",
        b"null",
        b'{"a":NaN}',
        b'{"a":-Infinity}',
        b'{"a":"\xff"}',
        b'\xef\xbb\xbf{"a":1}',
        '{"a":1}'.encode("utf-16-le"),
        b'{"a":' * 50_000,
        b'{"a":' + b"1" * 5000 + b"}",
    ],
    ids=range(13),
)
@pytest.mark.parametrize("size", [1000, 1_000_000])
async def test_malformed_record_ends_the_stream(line: bytes, size: int) -> None:
    data = b'{"first":1}\n' + line + b'\n{"last":1}\n'
    records, error = await read_until_error(*split(data, size), limit=1_000_000)
    # Whatever the chunks are, records before the error are delivered and none after it.
    assert records == [{"first": 1}]
    assert MALFORMED in str(error)


@pytest.mark.parametrize(
    "data",
    [
        f'{{"{SECRET}'.encode(),
        f'{{"a":"{SECRET}"\n'.encode(),
        f'{{"{SECRET}":1,"{SECRET}":2}}\n'.encode(),
    ],
)
async def test_errors_do_not_hold_the_content(data: bytes) -> None:
    _, error = await read_until_error(data)
    assert SECRET not in f"{error!r}"
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest.mark.parametrize(
    "line",
    [
        b'{"done":false,"done":true}',
        b'{"done":true,"done":true}',
        b'{"message":{"content":"a","content":"b"}}',
        b'{"list":[{"a":1,"a":2}]}',
        # The same key, once written as an escape.
        b'{"a":1,"\\u0061":2}',
    ],
)
@pytest.mark.parametrize("end", [b"\n", b""])
async def test_repeated_keys_are_refused(line: bytes, end: bytes) -> None:
    records, error = await read_until_error(b'{"first":1}\n' + line + end)
    assert records == [{"first": 1}]
    assert REPEATED in str(error)


async def test_a_key_may_occur_in_different_objects() -> None:
    line = b'{"a":{"a":1},"b":[{"a":1},{"a":1}],"A":1}\n{"a":1}\n'
    assert await read(line) == [{"a": {"a": 1}, "b": [{"a": 1}, {"a": 1}], "A": 1}, {"a": 1}]


def test_one_object_can_be_parsed_by_the_same_rules() -> None:
    assert parse_object(b'{\n"a": 1}\n') == {"a": 1}
    for data, message in [
        (b"", MALFORMED),
        (b"[]", MALFORMED),
        (b'{"a":NaN}', MALFORMED),
        (b'{"a":1}{}', MALFORMED),
        (b'{"a":1,"a":1}', REPEATED),
    ]:
        with pytest.raises(NdjsonError, match=message) as caught:
            parse_object(data)
        assert caught.value.__context__ is None


# Size


@pytest.mark.parametrize("size", [1, 3, 1000])
async def test_record_size_is_bounded_in_bytes(size: int) -> None:
    line = '{"a":"é"}'.encode()
    data = split(line + b"\n" + line, size)
    assert await read(*data, limit=len(line)) == [{"a": "é"}] * 2
    records, error = await read_until_error(*data, limit=len(line) - 1)
    assert records == []
    assert TOO_LONG in str(error)


@pytest.mark.parametrize("before", [b"", b'{"a":1}\n', b'{"a":'])
@pytest.mark.parametrize("end", [b"\n", b""])
async def test_oversized_record_is_refused_without_copying_it(before: bytes, end: bytes) -> None:
    size = 8 * 1024 * 1024
    chunk = before + b"x" * size + end
    tracemalloc.start()
    try:
        _, error = await read_until_error(chunk, limit=64)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert TOO_LONG in str(error)
    # The chunk itself was allocated before. The margin is for the test's own objects.
    assert peak < size / 8


async def test_endless_record_is_refused_without_reading_on() -> None:
    sent = 0

    async def endless() -> AsyncIterator[bytes]:
        nonlocal sent
        while True:
            sent += 1
            yield b" " * 10

    with pytest.raises(NdjsonError, match=TOO_LONG):
        await anext(read_ndjson(endless(), max_record_bytes=100))
    assert sent == 11


# The source


async def test_errors_of_the_source_propagate_unchanged() -> None:
    failure = ConnectionError("reset")

    async def failing() -> AsyncIterator[bytes]:
        yield b'{"a":1}\n{"b"'
        raise failure

    records = read_ndjson(failing(), max_record_bytes=100)
    assert await anext(records) == {"a": 1}
    with pytest.raises(ConnectionError) as caught:
        await anext(records)
    assert caught.value is failure
