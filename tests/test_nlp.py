"""Integration test for the spaCy stage. Skipped automatically if spaCy or the English model
isn't installed (run `python -m spacy download en_core_web_sm` to enable it)."""

import pytest

spacy = pytest.importorskip("spacy")
try:
    spacy.load("en_core_web_sm")
except OSError:
    pytest.skip("en_core_web_sm not installed", allow_module_level=True)

from narrative_graph.nlp import build_pipeline, extract_facts  # noqa: E402


@pytest.fixture(scope="module")
def nlp():
    return build_pipeline("en_core_web_sm", ["Frodo Baggins", "Samwise Gamgee", "Gollum"], ["War of the Ring"])


def test_entity_ruler_finds_fantasy_names(nlp):
    facts = list(extract_facts(nlp, [("Test", ["Gollum attacked Frodo near the end of the War of the Ring."])]))
    assert len(facts) == 1
    assert set(facts[0].persons) == {"Gollum", "Frodo"}
    assert facts[0].events == ["War of the Ring"]


def test_linking_verb(nlp):
    facts = list(extract_facts(nlp, [("Test", ["Samwise Gamgee carried Frodo up the slopes of the mountain."])]))
    a, b, verb = facts[0].links[0]
    assert {a, b} == {"Samwise Gamgee", "Frodo"}
    assert verb == "carry"
