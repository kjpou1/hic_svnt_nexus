"""Removes credentials from texts that are about to be stored.

The second line of defence. The first is that nobody hands over headers, addresses or keys.
But a person may type a key into a chat, or a custom prompt may hold one. What looks like
ordinary words, such as most passwords, cannot be recognized. **It finds many credentials, and
guarantees nothing**; ADR 0013 has the limits.
"""

import json
import re
from collections.abc import Iterable

REMOVED = "[secret removed]"
# Shorter ones could be a part of ordinary words.
_MIN_LENGTH = 8
_JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
# Common forms of keys. Also for JSON that was cut off, which can only be read as text: there, a
# line break before a key is a backslash and a letter, and no match ends within such a pair.
_FORMS = re.compile(
    r"""-----BEGIN[ ][A-Z ]*PRIVATE[ ]KEY-----(?:[^"\\]|\\[^"])*?
        (?:-----END[ ][A-Z ]*PRIVATE[ ]KEY-----|(?=\\?")|\Z)
    |(?:(?<!\w)|(?<=\\[nrt]))(?:
        sk-[\w-]{16,}|lsv2_\w{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}
        |xox[abprs]-[\w-]{10,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}
        |(?:Bearer|Basic)[ ]+(?=[\w.~+/-]*\d)[\w.~+/-]{16,}=*)""",
    re.VERBOSE,
)


class SecretFilter:
    """Knows the keys of this Nexus, and common forms of others. Its ``repr`` shows none."""

    def __init__(self, known: Iterable[str] = ()) -> None:
        self._forms: frozenset[str] = frozenset()
        self._known: re.Pattern[str] | None = None
        self.learn(known)

    def learn(self, keys: Iterable[str]) -> None:
        """Also remove ``keys`` from now on. Earlier ones stay known."""
        # The second form is for JSON that was cut off, or stands within other text.
        new = {form for key in keys for form in (key, json.dumps(key)[1:-1])}
        forms = self._forms | {form for form in new if len(form) >= _MIN_LENGTH}
        if forms == self._forms:
            return
        self._forms = forms
        longest_first = sorted(forms, key=len, reverse=True)
        # Replaced as a whole, because another thread may be using it.
        self._known = re.compile("|".join(map(re.escape, longest_first))) if longest_first else None

    def clean(self, text: str) -> tuple[str, int]:
        """Return ``text`` without credentials, and how many were removed.

        If there are none, the text is returned exactly as it was. Valid JSON stays valid, and
        in it only the strings that had a credential are written anew.
        """
        try:
            # A string alone is JSON too. Anything else has no strings to look at.
            is_json = isinstance(json.loads(text), (dict, list, str))
        except (ValueError, RecursionError):
            is_json = False
        return self._clean_strings(text) if is_json else self._clean_text(text)

    def _clean_strings(self, text: str) -> tuple[str, int]:
        """Look at what the strings of JSON mean, because a key can be escaped in many ways."""
        count = 0

        def replace(literal: re.Match[str]) -> str:
            nonlocal count
            # A string may hold JSON itself.
            cleaned, removed = self.clean(json.loads(literal[0]))
            count += removed
            return json.dumps(cleaned, ensure_ascii=False) if removed else literal[0]

        return _JSON_STRING.sub(replace, text), count

    def _clean_text(self, text: str) -> tuple[str, int]:
        count = 0
        if self._known is not None:
            text, count = self._known.subn(REMOVED, text)
        text, more = _FORMS.subn(REMOVED, text)
        return text, count + more
