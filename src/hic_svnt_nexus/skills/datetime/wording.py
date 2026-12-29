"""What a wording is: it turns a moment into a sentence, and knows no clock."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class Language(Protocol):
    """The sentences of one language. The moment is local already."""

    def time(self, moment: datetime) -> str: ...

    def date(self, moment: datetime) -> str: ...

    def weekday(self, moment: datetime) -> str: ...


@dataclass(frozen=True)
class Wording:
    """One way to express answers, with the languages it has, such as ``"it"``."""

    languages: dict[str, Language]

    def answer(self, query: object, language: object, moment: datetime) -> str:
        """Raises ``ValueError`` for an unknown query or language."""
        words = self.languages.get(language) if isinstance(language, str) else None
        if words is None:
            raise ValueError(f"unknown language: {language!r}")
        match query:
            case "time":
                return words.time(moment)
            case "date":
                return words.date(moment)
            case "weekday":
                return words.weekday(moment)
            case _:
                raise ValueError(f"unknown query: {query!r}")
