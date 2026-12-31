"""Credentials never reach a file, and what is stored stays readable. All keys are invented."""

import json

import pytest

from hic_svnt_nexus.observability.secrets import REMOVED, SecretFilter

OWN = 'own-"key"\\with-odd-signs'
FORMS = [
    "sk-or-v1-0123456789abcdef0123456789",
    "lsv2_pt_0123456789abcdef0123",
    "ghp_0123456789abcdefghij0123",
    "AKIA0123456789ABCDEF",
    "Bearer abcdefghij0123456789==",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJl",
    "-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----",
    "-----BEGIN RSA PRIVATE KEY-----\nMIIabc",
]


@pytest.mark.parametrize("key", [OWN, *FORMS])
@pytest.mark.parametrize("before", ["", "It is ", "First\n", 'He said "'])
def test_keys_are_removed_from_text_and_from_json(key: str, before: str) -> None:
    secrets = SecretFilter([OWN])
    text, count = secrets.clean(before + key)
    assert (text, count) == (before + REMOVED, 1)
    body, count = secrets.clean(json.dumps({"content": before + key, "model": "small"}))
    assert (json.loads(body), count) == ({"content": before + REMOVED, "model": "small"}, 1)


@pytest.mark.parametrize(
    ("known", "body"),
    [
        ("", r'{"text": "sk\u002d0123456789abcdef0123"}'),
        ("", r'{"text": "\u003csk-0123456789abcdef0123"}'),
        ("", r'{"text": "\bsk-0123456789abcdef0123"}'),
        ("", r'{"text": "\u001bsk-0123456789abcdef0123"}'),
        ("", r'{"text": "Bearer abcdefghij012345\/6789abcdef"}'),
        ("own/key/0123456789", r'{"text": "own\/key\/0123456789"}'),
        ("ownkéy-0123456789", r'{"text": "ownk\u00E9y-0123456789"}'),
        (OWN, json.dumps({"text": json.dumps({"key": OWN})})),
    ],
)
def test_no_way_of_escaping_hides_a_key(known: str, body: str) -> None:
    cleaned, count = SecretFilter([known]).clean(body)
    text = json.loads(cleaned)["text"]
    assert REMOVED in text
    # Neither the key nor its rest behind an escaped character.
    assert "0123" not in text
    assert "6789" not in text
    assert "with-odd-signs" not in text
    assert count == 1


@pytest.mark.parametrize(
    ("known", "text"),
    [
        # The key would begin with the letter of an escaped line break.
        ("n0123456789", "a\n0123456789"),
        # Or take the backslash of an escaped quotation mark.
        ("abcdefgh\\", 'abcdefgh"x'),
    ],
)
def test_what_only_looks_like_a_key_in_json_is_none(known: str, text: str) -> None:
    body = json.dumps({"text": text})
    assert SecretFilter([known]).clean(body) == (body, 0)


@pytest.mark.parametrize(
    ("known", "body"),
    [
        ("", r'"sk\u002d0123456789abcdef0123"'),
        ("", r'"\u001bsk-0123456789abcdef0123"'),
        ("own/key/0123456789", r'"own\/key\/0123456789"'),
        (OWN, json.dumps(OWN)),
        # A string within a string.
        ("", r'"\"sk\\u002d0123456789abcdef0123\""'),
    ],
)
def test_a_string_alone_is_json_too(known: str, body: str) -> None:
    cleaned, count = SecretFilter([known]).clean(body)
    text = json.loads(cleaned)
    assert text.strip('"\x1b') == REMOVED
    assert count == 1


@pytest.mark.parametrize(
    ("known", "body"),
    [
        ("n0123456789", r'"a\n0123456789"'),
        ("abcdefgh\\", r'"abcdefgh\"x"'),
        ("", r'"plain é \u0041\/"'),
    ],
)
def test_a_string_alone_without_a_key_stays_as_it_was_written(known: str, body: str) -> None:
    assert SecretFilter([known]).clean(body) == (body, 0)


def test_strings_without_a_key_stay_as_they_were_written() -> None:
    kept = r'"a" : "\u0041\/ é", "n": [1.0, 1e5],  "0123456789": 1234567890'
    secrets = SecretFilter([OWN, "1234567890"])
    assert secrets.clean("{" + kept + "}") == ("{" + kept + "}", 0)
    cleaned, count = secrets.clean("{" + kept + ', "k": "sk-0123456789abcdef0123"}')
    assert (cleaned, count) == ("{" + kept + f', "k": "{REMOVED}"}}', 1)


def test_an_unfinished_private_key_leaves_valid_json() -> None:
    key = '-----BEGIN PRIVATE KEY-----\nMII"quoted" \\'
    body, _ = SecretFilter().clean(json.dumps([key, "after"]))
    first, last = json.loads(body)
    assert "MII" not in first
    assert last == "after"


@pytest.mark.parametrize(
    "text",
    [
        "What is a bearer of good news? Basic understanding, risk-taking and task-management.",
        "Bearer internationalization",
        "¿Qué hora es? 你好",
    ],
)
def test_ordinary_words_stay_exactly_as_they_are(text: str) -> None:
    # A key that is this short would remove parts of words.
    assert SecretFilter(["news"]).clean(text) == (text, 0)


def test_keys_are_not_shown_by_accident() -> None:
    assert OWN not in repr(SecretFilter([OWN]))
