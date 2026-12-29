"""Preferences about speaking that are neither grammar nor bound to a country."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Convention:
    """The defaults are proposals until Kenneth and Irene have heard them."""

    count_back: bool = True
    """14:35 is "le tre meno venticinque", and not "le due e trentacinque"."""

    def counts_back(self, minute: int) -> bool:
        """Whether to name the next hour. Only for multiples of five, as people do."""
        return self.count_back and minute > 30 and minute % 5 == 0
