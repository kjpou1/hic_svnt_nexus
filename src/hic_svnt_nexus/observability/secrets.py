"""Removes credentials from texts that are about to be stored.

The second line of defence. The first is that nobody hands over headers, addresses or keys.
But a person may type a key into a chat, or a custom prompt may hold one. What looks like
ordinary words, such as most passwords, cannot be recognized.
"""

import json
import re
from collections.abc import Iterable

REMOVED = "[secret removed]"
# Shorter ones could be a part of ordinary words.
_MIN_LENGTH = 8
# Common forms of keys. No match may end within an escaped character, so that JSON stays valid.
# There, a line break before a key is written as a backslash and a letter.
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
        # Within JSON, some characters are written differently.
        forms = {form for key in known for form in (key, json.dumps(key)[1:-1])}
        longest_first = sorted((f for f in forms if len(f) >= _MIN_LENGTH), key=len, reverse=True)
        self._known = re.compile("|".join(map(re.escape, longest_first))) if longest_first else None

    def clean(self, text: str) -> tuple[str, int]:
        """Return ``text`` without credentials, and how many were removed."""
        count = 0
        if self._known is not None:
            text, count = self._known.subn(REMOVED, text)
        text, more = _FORMS.subn(REMOVED, text)
        return text, count + more
