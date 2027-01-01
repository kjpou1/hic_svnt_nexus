"""What a model reads of a list of web pages, and which dates in it are past."""

import json
from datetime import date

import pytest

from hic_svnt_nexus.core.prompts import AFTER_TOOLS
from hic_svnt_nexus.harness.tools.dates import describe_dates, find_dates, mark_dates
from hic_svnt_nexus.harness.tools.passages import choose_passages, read_pages

TODAY = date(2027, 1, 1)
FILLER = "Trains are a pleasant way to travel, and many people like them a lot. " * 12


def search(*texts: str) -> str:
    pages = [
        {"url": f"https://news.example.org/{number}", "title": f"Page {number}", "content": text}
        for number, text in enumerate(texts)
    ]
    return json.dumps({"query": "trains", "images": [], "results": pages})


def choose(question: str, *texts: str, room: int = 600) -> str:
    pages = read_pages(search(*texts))
    assert pages is not None
    shown = choose_passages(pages, room, question, TODAY)
    assert len(shown) <= room
    return shown


def test_the_answer_is_found_late_on_a_late_page() -> None:
    last = f"{FILLER}\nThe lighthouse keeper of Ardmore is called Maeve.\n{FILLER}"
    shown = choose("Who is the lighthouse keeper of Ardmore?", FILLER, FILLER, last)
    assert "called Maeve" in shown
    assert "Page 2\nhttps://news.example.org/2" in shown


def test_the_next_and_the_last_date_are_always_shown() -> None:
    text = (
        f"The next strike is on 20 November 2026.\n{FILLER}\nStrike: 16 December 2026.\n{FILLER}\n"
        f"Strike: 10 January 2027.\n{FILLER}\nStrike: 3 March 2027."
    )
    shown = choose("When is the next strike?", *[f"The next strike. {FILLER}"] * 5, text, room=900)
    assert "16 December 2026" in shown and "10 January 2027" in shown


def test_pages_keep_their_order() -> None:
    shown = choose("blue whale", "A whale.", "A blue whale.", "Blue.", room=200)
    assert shown.index("/0") < shown.index("/1") < shown.index("/2")


@pytest.mark.parametrize(
    "text",
    [
        "Plain text.",
        "{",
        "[" * 100_000,
        '{"results": []}',
        '{"results": [{"url": "https://example.org"}]}',
        '{"results": ["a", "b"]}',
        '[{"name": "no address", "content": "x"}]',
        # Nobody knows which list is meant.
        '{"a": [{"url": "u", "text": "x"}], "b": [{"url": "u", "text": "x"}]}',
    ],
)
def test_anything_else_is_no_list_of_pages(text: str) -> None:
    assert read_pages(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "20 November 2026",
        "November 20, 2026",
        "Nov. 20th, 2026",
        "20 novembre 2026",
        "20 de noviembre de 2026",
        "le 20 novembre 2026",
        "20. November 2026",
        "2026-11-20",
    ],
)
def test_dates_are_found_in_several_languages(text: str) -> None:
    assert [day for _, day in find_dates(f"It is on {text}, they say.")] == [date(2026, 11, 20)]


@pytest.mark.parametrize(
    "text",
    [
        "20 November",
        "31 February 2026",
        "11/12/2026",
        "https://example.org/2026-11-20",
        "https://example.org/events/2026-11-20-party",
        "20 November 20265",
    ],
)
def test_what_is_no_certain_date_is_left_alone(text: str) -> None:
    assert mark_dates(text, TODAY) == text


def test_every_date_says_whether_it_is_past() -> None:
    assert mark_dates("16 dicembre 2026, 1 gennaio 2027 e 10 gennaio 2027.", TODAY) == (
        "16 dicembre 2026 [past], 1 gennaio 2027 [today] e 10 gennaio 2027 [still to come]."
    )


def test_the_dates_are_summed_up() -> None:
    assert describe_dates("Nothing.", TODAY, AFTER_TOOLS) == "Today is 1 January 2027."
    assert "No date in the results is still to come" in describe_dates(
        "1 May 2026", TODAY, AFTER_TOOLS
    )
    both = describe_dates("3 March 2027, 1 May 2026, 10 January 2027", TODAY, AFTER_TOOLS)
    assert "still to come: 10 January 2027, 3 March 2027." in both
