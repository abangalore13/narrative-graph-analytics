"""Stage 2b: turn per-sentence facts into a graph (nodes + weighted edges).

Pure Python: it consumes SentenceFacts and knows nothing about spaCy, so it's easy to test.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .entities import AliasResolver, normalize, unique_pairs
from .nlp import SentenceFacts

MAX_EXAMPLES = 2


@dataclass
class Interaction:
    weight: int = 0
    verbs: Counter = field(default_factory=Counter)
    examples: list[str] = field(default_factory=list)


class GraphBuilder:
    def __init__(self, resolver: AliasResolver) -> None:
        self.resolver = resolver
        self.character_mentions: Counter[str] = Counter()
        self.character_pages: dict[str, set[str]] = defaultdict(set)
        self.event_mentions: Counter[str] = Counter()
        self.interactions: dict[tuple[str, str], Interaction] = defaultdict(Interaction)
        self.participations: Counter[tuple[str, str]] = Counter()

    def add(self, facts: SentenceFacts) -> None:
        people = [p for p in (self.resolver.resolve(m) for m in facts.persons) if p]
        events = [e for e in (normalize(m) for m in facts.events) if e]

        for person in people:
            self.character_mentions[person] += 1
            self.character_pages[person].add(facts.page)
        for event in events:
            self.event_mentions[event] += 1

        # Co-occurrence in a sentence = one unit of interaction weight.
        verbs_by_pair: dict[tuple[str, str], list[str]] = defaultdict(list)
        for raw_a, raw_b, verb in facts.links:
            a, b = self.resolver.resolve(raw_a), self.resolver.resolve(raw_b)
            if a and b and a != b and verb:
                verbs_by_pair[tuple(sorted((a, b)))].append(verb)

        for pair in unique_pairs(people):
            edge = self.interactions[pair]
            edge.weight += 1
            edge.verbs.update(verbs_by_pair.get(pair, []))
            if len(edge.examples) < MAX_EXAMPLES:
                edge.examples.append(facts.text[:300])

        for person in set(people):
            for event in set(events):
                self.participations[(person, event)] += 1

    def add_all(self, facts: Iterable[SentenceFacts]) -> "GraphBuilder":
        for f in facts:
            self.add(f)
        return self

    def to_dict(self, min_mentions: int = 2) -> dict:
        """Serializable graph. Characters mentioned fewer than ``min_mentions`` times are
        dropped (they're usually NER mistakes), along with their edges."""
        keep = {c for c, n in self.character_mentions.items() if n >= min_mentions}
        return {
            "characters": [
                {"name": c, "mentions": n, "pages": sorted(self.character_pages[c])}
                for c, n in self.character_mentions.most_common() if c in keep
            ],
            "events": [{"name": e, "mentions": n} for e, n in self.event_mentions.most_common()],
            "interactions": [
                {
                    "source": a,
                    "target": b,
                    "weight": edge.weight,
                    "verbs": [v for v, _ in edge.verbs.most_common(3)],
                    "examples": edge.examples,
                }
                for (a, b), edge in sorted(self.interactions.items(), key=lambda kv: -kv[1].weight)
                if a in keep and b in keep
            ],
            "participations": [
                {"character": c, "event": e, "weight": n}
                for (c, e), n in self.participations.most_common() if c in keep
            ],
        }


def save_graph(graph: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=1), encoding="utf-8")


def load_graph(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"{path} not found. Run the 'extract' step first.")
    return json.loads(path.read_text(encoding="utf-8"))
