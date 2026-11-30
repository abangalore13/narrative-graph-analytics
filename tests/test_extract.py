from narrative_graph.entities import AliasResolver
from narrative_graph.extract import GraphBuilder, load_graph, save_graph
from narrative_graph.nlp import SentenceFacts


def build():
    resolver = AliasResolver(["Frodo Baggins", "Samwise Gamgee", "Gollum"])
    b = GraphBuilder(resolver)
    b.add_all([
        SentenceFacts("Frodo Baggins", "Sam carried Frodo up the mountain.",
                      persons=["Sam", "Frodo"], links=[("Sam", "Frodo", "carry")]),
        SentenceFacts("Gollum", "Gollum attacked Frodo at the Crack of Doom.",
                      persons=["Gollum", "Frodo"], events=["the Quest of the Ring"],
                      links=[("Gollum", "Frodo", "attack")]),
        SentenceFacts("Samwise Gamgee", "Samwise Gamgee and Frodo Baggins rested.",
                      persons=["Samwise Gamgee", "Frodo Baggins"], links=[("Samwise Gamgee", "Frodo Baggins", None)]),
        SentenceFacts("Gollum", "Gollum followed them and Sam watched him.",
                      persons=["Gollum", "Sam"], events=["the Quest of the Ring"]),
        SentenceFacts("Frodo Baggins", "Lobelia appeared once.", persons=["Lobelia"]),
    ])
    return b


def test_aliases_merge_into_one_node():
    graph = build().to_dict(min_mentions=1)
    names = {c["name"] for c in graph["characters"]}
    assert "Samwise Gamgee" in names and "Sam" not in names
    frodo = next(c for c in graph["characters"] if c["name"] == "Frodo Baggins")
    assert frodo["mentions"] == 3
    assert frodo["pages"] == ["Frodo Baggins", "Gollum", "Samwise Gamgee"]


def test_interaction_weights_and_verbs():
    graph = build().to_dict()
    edges = {(e["source"], e["target"]): e for e in graph["interactions"]}
    sam_frodo = edges[("Frodo Baggins", "Samwise Gamgee")]
    assert sam_frodo["weight"] == 2
    assert sam_frodo["verbs"] == ["carry"]
    assert edges[("Frodo Baggins", "Gollum")]["verbs"] == ["attack"]
    assert len(sam_frodo["examples"]) == 2


def test_rare_characters_are_pruned_with_their_edges():
    graph = build().to_dict(min_mentions=2)
    assert "Lobelia" not in {c["name"] for c in graph["characters"]}


def test_event_participation():
    graph = build().to_dict()
    participants = {p["character"] for p in graph["participations"] if p["event"] == "Quest of the Ring"}
    assert participants == {"Gollum", "Frodo Baggins", "Samwise Gamgee"}


def test_save_and_load(tmp_path):
    graph = build().to_dict()
    path = tmp_path / "processed" / "graph.json"
    save_graph(graph, path)
    assert load_graph(path) == graph
