"""Name cleanup and alias resolution (pure Python, no spaCy needed).

Text refers to the same character in many ways: "Frodo Baggins", "Frodo", "Mr. Frodo",
"Frodo's". To build a clean graph, every mention must map to a single canonical node.
"""

from __future__ import annotations

import re
from collections import defaultdict
from itertools import combinations
from typing import Iterable

TITLES = {
    "mr", "mrs", "miss", "master", "lord", "lady", "king", "queen", "prince", "princess",
    "sir", "captain", "steward", "uncle", "aunt", "old", "young", "the",
}

_POSSESSIVE = re.compile(r"['’]s$|['’]$")
_PARENTHETICAL = re.compile(r"\s*\(.*?\)\s*")


def normalize(name: str) -> str:
    """Strip possessives, honorifics, disambiguators and extra whitespace."""
    name = _PARENTHETICAL.sub(" ", name)       # "Aragorn (character)" -> "Aragorn"
    name = name.strip(" \t\n.,;:\"'“”")
    name = _POSSESSIVE.sub("", name)
    tokens = name.split()
    while tokens and tokens[0].lower().rstrip(".") in TITLES:
        tokens = tokens[1:]
    return " ".join(tokens)


class AliasResolver:
    """Maps any mention to a canonical character name.

    Built from a list of known full names (e.g. character page titles). A one-word mention that
    matches the first or last word of exactly ONE known name resolves to that name; if it's
    ambiguous ("Baggins" could be Frodo or Bilbo), it's left as-is rather than guessed.
    """

    def __init__(self, known_names: Iterable[str]) -> None:
        self.canonical: dict[str, str] = {}
        self._by_part: dict[str, set[str]] = defaultdict(set)
        for raw in known_names:
            self.add(raw)

    def add(self, raw: str) -> None:
        name = normalize(raw)
        if not name:
            return
        self.canonical.setdefault(name.lower(), name)
        parts = name.split()
        if len(parts) > 1:
            for part in (parts[0], parts[-1]):
                if part[:1].isupper():
                    self._by_part[part.lower()].add(name)

    def resolve(self, mention: str) -> str | None:
        name = normalize(mention)
        if not name:
            return None
        key = name.lower()
        if key in self.canonical:
            return self.canonical[key]
        if " " not in name:
            candidates = self._by_part.get(key, set())
            if len(candidates) == 1:
                return next(iter(candidates))
            # Nicknames that are a prefix of a first name ("Sam" -> "Samwise Gamgee"),
            # again only when exactly one known character matches.
            if not candidates and len(key) >= 3:
                prefixed = {full for full in self.canonical.values()
                            if " " in full and full.split()[0].lower().startswith(key)}
                if len(prefixed) == 1:
                    return next(iter(prefixed))
        return name


def unique_pairs(names: Iterable[str]) -> list[tuple[str, str]]:
    """All unordered pairs of distinct names, each pair sorted so (A, B) == (B, A)."""
    distinct = sorted(set(names))
    return list(combinations(distinct, 2))
