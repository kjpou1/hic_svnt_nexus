"""Choosing what a model reads of a list of web pages, such as the answer of a search.

The beginning of every page often misses the line with the answer, and everything takes a local
model seconds to read (EXP-024). So the pages are cut into passages, and those that share rare
words with the question are kept. No model is asked.
"""

import json
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import cast

from hic_svnt_nexus.harness.tools.dates import find_dates

_PASSAGE = 240
_TITLE = 80
# Where a page may be cut: what a search has left out, lines, and sentences.
_BREAK = re.compile(r"\[\.\.\.\]|\n+|(?<=[.!?]) (?=[^\W\d_a-z]|[#*•])")
# The order of the search counts a little: about a third of a good match for the last of ten.
_RANK = 0.033


@dataclass(frozen=True, slots=True)
class Page:
    title: str
    address: str
    text: str


def read_pages(text: str) -> list[Page] | None:
    """Return the pages if ``text`` is JSON with one list of them, whatever its name is."""
    try:
        value: object = json.loads(text)
    except (ValueError, RecursionError):
        return None
    fields = cast(dict[str, object], value).values() if isinstance(value, dict) else [value]
    found = [pages for each in fields if (pages := _as_pages(each))]
    return found[0] if len(found) == 1 else None


def _as_pages(value: object) -> list[Page] | None:
    if not isinstance(value, list):
        return None
    pages: list[Page] = []
    for item in cast(list[object], value):
        if not isinstance(item, dict):
            return None
        texts = {
            name: field
            for name, field in cast(dict[str, object], item).items()
            if isinstance(field, str)
        }
        address, title = texts.pop("url", ""), texts.pop("title", "")
        if not address or not texts:
            return None
        pages.append(Page(_flat(title)[:_TITLE], address, max(texts.values(), key=len)))
    return pages


def choose_passages(pages: list[Page], room: int, question: str, today: date | None) -> str:
    """Return the best passages in at most ``room`` characters, in the order of the pages."""
    wanted = _words(question)
    passages = [
        (number, place, text)
        for number, page in enumerate(pages)
        for place, text in enumerate(_split(page.text))
    ]
    shared = {passage: _words(passage[2]) & wanted for passage in passages}
    spread = Counter(word for words in shared.values() for word in words)
    worth = {word: math.log(1 + len(passages) / count) for word, count in spread.items()}
    full = sum(sorted(worth.values())[-3:]) or 1.0
    score = {
        passage: sum(worth[word] for word in words) / full - _RANK * passage[0]
        for passage, words in shared.items()
    }
    ranked = sorted(passages, key=score.__getitem__, reverse=True)
    if today is not None:
        ranked = [*_around(today, (each for each in ranked if shared[each])), *ranked]
    left = room
    chosen: set[tuple[int, int, str]] = set()
    for passage in ranked:
        number, _, text = passage
        is_new = all(number != other[0] for other in chosen)
        need = len(text) + 1 + (len(_head(pages[number])) + 2 if is_new else 0)
        if passage not in chosen and need <= left:
            chosen.add(passage)
            left -= need
    lines: list[str] = []
    shown = -1
    for number, _, text in sorted(chosen):
        if number != shown:
            lines.append(f"\n{_head(pages[number])}")
            shown = number
        lines.append(text)
    return "\n".join(lines).strip()


def _around(today: date, passages: Iterable[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """The passages with the next date and with the last one: answers to "when" are there."""
    dated = [(day, each) for each in passages for _, day in find_dates(each[2])]
    ahead = [pair for pair in dated if pair[0] >= today]
    behind = [pair for pair in dated if pair[0] < today]
    # Of several with the same date, the first and therefore best one.
    first = [min(ahead, key=lambda pair: pair[0])[1]] if ahead else []
    return first + ([max(behind, key=lambda pair: pair[0])[1]] if behind else [])


def _head(page: Page) -> str:
    return f"{page.title}\n{page.address}".strip()


def _split(text: str) -> list[str]:
    passages: list[str] = []
    for part in filter(None, map(_flat, _BREAK.split(text))):
        rest = part
        while len(rest) > _PASSAGE * 1.5:
            end = rest.rfind(" ", 1, _PASSAGE)
            end = end if end > 0 else _PASSAGE
            passages.append(rest[:end])
            rest = rest[end:].strip()
        if passages and len(passages[-1]) + len(rest) < _PASSAGE:
            passages[-1] += f" {rest}"
        elif rest:
            passages.append(rest)
    return passages


def _words(text: str) -> set[str]:
    """Beginnings of words, so that other endings match. Frequent words count little anyway."""
    return {word[:6] for word in re.findall(r"\w{3,}", text.lower())}


def _flat(text: str) -> str:
    return " ".join(text.split())
