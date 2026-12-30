"""User-facing sentences the engine writes, always in both interface languages."""

from __future__ import annotations

from typing import NamedTuple


class Text(NamedTuple):
    """One sentence in Turkish and English."""

    tr: str
    en: str


NO_TEXT = Text("", "")
