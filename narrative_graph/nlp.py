"""Stage 2a: run spaCy over the scraped text.

For every sentence we record:
  * PERSON entities (characters) and EVENT entities,
  * for each pair of characters in the sentence, the verb that links them in the dependency
    parse, if any ("Gollum *attacked* Frodo" -> "attack").

spaCy's pretrained NER was trained on news text, so it misses many fantasy names. To fix that we
add an EntityRuler *before* the statistical NER, seeded with names we already know are
characters/events (from the wiki's own page titles and categories). The ruler's matches are
kept, and the NER fills in everything else.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Iterable, Iterator

log = logging.getLogger(__name__)


@dataclass
class SentenceFacts:
    page: str
    text: str
    persons: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    # (mention_a, mention_b, verb lemma or None) for every pair of persons in the sentence
    links: list[tuple[str, str, str | None]] = field(default_factory=list)


def build_pipeline(model: str, known_characters: Iterable[str] = (), known_events: Iterable[str] = ()):
    """Load a spaCy model and add an EntityRuler with domain-specific names."""
    import spacy  # imported lazily so the rest of the package works without spaCy installed

    try:
        nlp = spacy.load(model)
    except OSError as exc:
        raise SystemExit(
            f"spaCy model '{model}' is not installed. Run: python -m spacy download {model}"
        ) from exc

    patterns = []
    for name in sorted(set(known_characters)):
        patterns.append({"label": "PERSON", "pattern": name})
        first = name.split()[0]
        if len(name.split()) > 1 and len(first) > 2:
            patterns.append({"label": "PERSON", "pattern": first})
    for name in sorted(set(known_events)):
        patterns.append({"label": "EVENT", "pattern": name})

    if patterns:
        ruler = nlp.add_pipe("entity_ruler", before="ner", config={"overwrite_ents": False})
        ruler.add_patterns(patterns)
        log.info("EntityRuler loaded with %d patterns", len(patterns))
    return nlp


def linking_verb(span_a, span_b) -> str | None:
    """Lowest common ancestor of two entities in the dependency tree, if it's a verb.

    In "Sam carried Frodo up the mountain", both "Sam" (nsubj) and "Frodo" (dobj) hang off
    "carried", so the relationship verb is "carry".
    """
    ancestors_a = {span_a.root.i} | {t.i for t in span_a.root.ancestors}
    token = span_b.root
    while True:
        if token.i in ancestors_a:
            break
        if token.head.i == token.i:  # reached the sentence root without meeting
            return None
        token = token.head
    if token.pos_ == "VERB" and token.i not in (span_a.root.i, span_b.root.i):
        return token.lemma_.lower()
    return None


def extract_facts(nlp, pages: Iterable[tuple[str, list[str]]], batch_size: int = 32) -> Iterator[SentenceFacts]:
    """Yield SentenceFacts for every sentence that mentions at least one character or event.

    ``pages`` is an iterable of (page_title, paragraphs).
    """
    def paragraphs():
        for title, paras in pages:
            for para in paras:
                yield para, title

    for doc, title in nlp.pipe(paragraphs(), as_tuples=True, batch_size=batch_size):
        for sent in doc.sents:
            persons = [e for e in sent.ents if e.label_ == "PERSON"]
            events = [e for e in sent.ents if e.label_ == "EVENT"]
            if not persons and not events:
                continue
            facts = SentenceFacts(
                page=title,
                text=sent.text.strip(),
                persons=[p.text for p in persons],
                events=[e.text for e in events],
            )
            for i in range(len(persons)):
                for j in range(i + 1, len(persons)):
                    facts.links.append((persons[i].text, persons[j].text, linking_verb(persons[i], persons[j])))
            yield facts
