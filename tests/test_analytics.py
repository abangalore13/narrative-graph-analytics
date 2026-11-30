import pytest

from narrative_graph.analytics import CypherAnalytics, OfflineAnalytics, SHORTEST_PATH
from narrative_graph.graph_store import batches

GRAPH = {
    "characters": [{"name": n, "mentions": 5, "pages": []} for n in
                   ["Frodo", "Sam", "Gandalf", "Saruman", "Gollum", "Tom Bombadil"]],
    "events": [{"name": "Council of Elrond", "mentions": 4}],
    "interactions": [
        {"source": "Frodo", "target": "Sam", "weight": 40, "verbs": ["carry"], "examples": []},
        {"source": "Frodo", "target": "Gandalf", "weight": 12, "verbs": ["warn"], "examples": []},
        {"source": "Frodo", "target": "Gollum", "weight": 9, "verbs": ["attack"], "examples": []},
        {"source": "Gandalf", "target": "Saruman", "weight": 7, "verbs": ["imprison"], "examples": []},
        {"source": "Gollum", "target": "Sam", "weight": 3, "verbs": [], "examples": []},
    ],
    "participations": [
        {"character": "Frodo", "event": "Council of Elrond", "weight": 3},
        {"character": "Gandalf", "event": "Council of Elrond", "weight": 2},
    ],
}


@pytest.fixture
def offline():
    return OfflineAnalytics(GRAPH)


def test_degree_centrality(offline):
    top = offline.degree_centrality(3)
    assert top[0].name == "Frodo"
    assert top[0].degree == 3 and top[0].weighted == 61
    assert top[0].centrality == pytest.approx(3 / 5)  # 3 of 5 possible other characters


def test_shortest_path_case_insensitive(offline):
    result = offline.shortest_path("sam", "SARUMAN")
    assert result.path == ["Sam", "Frodo", "Gandalf", "Saruman"]
    assert result.hops == 3
    assert result.verbs == [["carry"], ["warn"], ["imprison"]]


def test_no_path_for_isolated_or_unknown(offline):
    assert offline.shortest_path("Frodo", "Tom Bombadil") is None
    assert offline.shortest_path("Frodo", "Nobody") is None
    assert offline.shortest_path("Sam", "Saruman", max_hops=2) is None


def test_bridges_and_events(offline):
    assert offline.betweenness(1)[0][0] == "Frodo"
    assert offline.events()[0]["top_characters"] == ["Frodo", "Gandalf"]


class FakeStore:
    def __init__(self):
        self.queries = []

    def run(self, query, **params):
        self.queries.append((query, params))
        if "count(c) AS n" in query:
            return [{"n": 6}]
        if "shortestPath" in query:
            return [{"path": ["Sam", "Frodo"], "verbs": [["carry"]]}]
        return [{"name": "Frodo", "degree": 3, "weighted": 61}]


def test_cypher_backend_formats_results_and_hop_limit():
    store = FakeStore()
    cypher = CypherAnalytics(store)
    assert cypher.degree_centrality(1)[0].centrality == pytest.approx(3 / 5)

    result = cypher.shortest_path("Sam", "Frodo", max_hops=4)
    assert result.path == ["Sam", "Frodo"]
    query, params = store.queries[-1]
    assert "*..4" in query and "{max_hops}" not in query
    assert params == {"source": "Sam", "target": "Frodo"}
    assert "{max_hops}" in SHORTEST_PATH


def test_batches():
    rows = [{"i": i} for i in range(1201)]
    assert [len(b) for b in batches(rows, 500)] == [500, 500, 201]
