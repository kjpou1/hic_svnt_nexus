"""How the answer of a tool fits into the room for it."""

import json

import pytest

from hic_svnt_nexus.harness.tools.shorten import shorten


def search(pages: int, length: int) -> str:
    return json.dumps(
        {
            "query": "last fight",
            "answer": None,
            "images": [],
            "results": [
                {
                    "url": f"https://news.example.org/a-long-address/of-page/{number}",
                    "score": 0.5,
                    "content": f"Fact {number}. " + "è" * length,
                    "raw_content": None,
                }
                for number in range(pages)
            ],
        }
    )


def test_what_fits_stays_unchanged() -> None:
    text = search(2, 10)
    assert shorten(text, len(text)) == (text, False)


def test_every_page_of_a_search_keeps_its_beginning_and_its_address() -> None:
    shown, is_cut = shorten(search(10, 3000), 5000)
    assert is_cut and 4500 < len(shown) <= 5000
    value = json.loads(shown)
    # What is empty only takes room.
    assert set(value) == {"query", "results"}
    for number, page in enumerate(value["results"]):
        assert page["url"].endswith(f"/of-page/{number}")
        assert page["content"].startswith(f"Fact {number}. ") and page["content"].endswith("…")
        assert page["score"] == 0.5


def test_a_short_page_leaves_its_room_to_the_others() -> None:
    shown, _ = shorten(json.dumps(["short", "a" * 9000, "b" * 9000]), 2000)
    short, first, second = json.loads(shown)
    assert short == "short"
    assert len(first) == len(second) > 950


@pytest.mark.parametrize(
    "text",
    [
        "Plain text. " * 100,
        '{"not": "complete' + "x" * 900,
        json.dumps("only a string" * 90),
        # Too many parts for any length.
        json.dumps(["x" * 200] * 90),
        "[" * 100_000,
    ],
)
def test_any_other_text_keeps_its_beginning(text: str) -> None:
    assert shorten(text, 500) == (text[:500], True)


def test_no_room_is_left() -> None:
    assert shorten(search(3, 10), 0) == ("", True)
