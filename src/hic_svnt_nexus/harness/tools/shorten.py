"""Making the answer of a tool fit into the room that the model has for it."""

import json

# Shorter ones would cut addresses, which the model needs as sources.
_MIN_STRING = 160
_MORE = "…"


def shorten(text: str, room: int) -> tuple[str, bool]:
    """Return at most ``room`` characters of ``text``, and whether something is missing.

    A search answers with a list of pages as JSON. Its beginning would be the first few pages
    only, and the best one may come later (EXP-023). So the long texts in it are cut to the same
    length, and the answer stays JSON. Any other text keeps its beginning.
    """
    if len(text) <= room:
        return text, False
    return _shorten_json(text, room) or text[:room], True


def _shorten_json(text: str, room: int) -> str | None:
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(value, dict | list):
        return None
    best, low, high = None, _MIN_STRING, room
    while low <= high:
        length = (low + high) // 2
        shown = json.dumps(_cut(value, length), ensure_ascii=False, separators=(",", ":"))
        if len(shown) <= room:
            best, low = shown, length + 1
        else:
            high = length - 1
    return best


def _cut(value: object, length: int) -> object:
    """Cut every string, and leave out what is empty."""
    match value:
        case str():
            return value if len(value) <= length else value[: length - 1] + _MORE
        case dict():
            cut = {name: _cut(item, length) for name, item in value.items()}
            return {name: item for name, item in cut.items() if item not in (None, "", [], {})}
        case list():
            return [_cut(item, length) for item in value]
        case _:
            return value
