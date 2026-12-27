"""Newline-delimited JSON, independent of any service."""

import json
from collections.abc import AsyncGenerator, AsyncIterable


class NdjsonError(ValueError):
    """The stream is malformed. The message is a fixed text without its content."""


class _RepeatedKeyError(ValueError):
    """An object has the same key more than once."""


async def read_ndjson(
    chunks: AsyncIterable[bytes], *, max_record_bytes: int
) -> AsyncGenerator[dict[str, object]]:
    """Yield the JSON objects in ``chunks``, whose boundaries carry no meaning.

    - Only the byte ``\\n`` ends a record. Unicode line separators are text.
    - Lines that are empty or hold only JSON whitespace are skipped.
    - Every other line must be one JSON object in UTF-8, without a byte order mark.
    - No object may repeat a key, at any depth: which value counts would be unclear.
    - A line may have at most ``max_record_bytes`` bytes, without its ``\\n``. No
      more than that is copied from a chunk, or kept between chunks.
    - The last record may lack its ``\\n``, because an object shows its own end.

    Raises ``NdjsonError`` at the first violation, after yielding every record
    before it. The end of the input is not proof of a complete answer: that is
    for the caller to judge, from the records. Errors from ``chunks`` propagate
    unchanged, and closing their source is up to the caller.
    """
    line = bytearray()
    async for chunk in chunks:
        start = 0
        while (end := chunk.find(b"\n", start)) >= 0:
            _extend(line, chunk, start, end, max_record_bytes)
            record = _parse(line, "a record is not a JSON object in UTF-8")
            line.clear()
            start = end + 1
            if record is not None:
                yield record
        _extend(line, chunk, start, len(chunk), max_record_bytes)
    record = _parse(line, "the stream ended inside a record")
    if record is not None:
        yield record


def _extend(line: bytearray, chunk: bytes, start: int, end: int, limit: int) -> None:
    # Checked before slicing, because a slice is a copy.
    if len(line) + end - start > limit:
        raise NdjsonError("a record is too long")
    line += chunk[start:end]


def _parse(line: bytearray, error: str) -> dict[str, object] | None:
    """Return the object in ``line``, or ``None`` if the line is blank."""
    return parse_object(line, error) if line.strip(b" \t\r") else None


def parse_object(
    data: bytes | bytearray, error: str = "the data is not a JSON object in UTF-8"
) -> dict[str, object]:
    """Return the JSON object that is all of ``data``, by the rules for one record.

    Raises ``NdjsonError`` with ``error``, or with a fixed text for a repeated key.
    """
    try:
        # Decoded here, because json.loads() would also accept UTF-16 and UTF-32.
        value = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_build_object,
            parse_constant=_refuse_constant,
        )
    except _RepeatedKeyError:
        value, error = None, "a record repeats a key"
    except (ValueError, RecursionError):  # RecursionError: nested too deeply.
        value = None
    # Raised outside the handler, because the original error holds the record.
    if not isinstance(value, dict):
        raise NdjsonError(error)
    return value


def _build_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) < len(pairs):
        raise _RepeatedKeyError
    return result


def _refuse_constant(name: str) -> object:
    raise ValueError("NaN and Infinity are not JSON")
