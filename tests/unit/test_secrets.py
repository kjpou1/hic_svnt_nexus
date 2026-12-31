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
