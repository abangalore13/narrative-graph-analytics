"""Stage 4: network analytics.

Two interchangeable back-ends with the same results:
  * ``CypherAnalytics`` runs Cypher queries against Neo4j (the main path).
  * ``OfflineAnalytics`` uses NetworkX on graph.json, so you can explore results (and run the
    tests) without a database. It also adds betweenness centrality.

Degree centrality = how many distinct characters someone interacts with, divided by the
maximum possible (n - 1). Weighted degree sums the interaction weights instead, so a character
who shares 50 sentences with one friend ranks higher than one who's in 1 sentence with them.
"""

from __future__ import annotations

from dataclasses import dataclass

DEGREE_CENTRALITY = """
MATCH (c:Character)
OPTIONAL MATCH (c)-[r:INTERACTS_WITH]-(other:Character)
WITH c, count(DISTINCT other) AS degree, coalesce(sum(r.weight), 0) AS weighted
RETURN c.name AS name, degree, weighted
ORDER BY degree DESC, weighted DESC
LIMIT $limit
"""

CHARACTER_COUNT = "MATCH (c:Character) RETURN count(c) AS n"

# Variable-length bounds can't be query parameters in Cypher, so max_hops is formatted in
# (it's always an int we control, never user text).
SHORTEST_PATH = """
MATCH (a:Character) WHERE toLower(a.name) = toLower($source)
MATCH (b:Character) WHERE toLower(b.name) = toLower($target)
MATCH p = shortestPath((a)-[:INTERACTS_WITH*..{max_hops}]-(b))
RETURN [n IN nodes(p) | n.name] AS path,
       [r IN relationships(p) | r.verbs] AS verbs
"""

STRONGEST_PAIRS = """
MATCH (a:Character)-[r:INTERACTS_WITH]->(b:Character)
RETURN a.name AS source, b.name AS target, r.weight AS weight, r.verbs AS verbs
ORDER BY r.weight DESC
LIMIT $limit
"""

EVENT_PARTICIPANTS = """
MATCH (c:Character)-[r:PARTICIPATED_IN]->(e:Event)
WITH e, c, r ORDER BY r.weight DESC
RETURN e.name AS event, e.mentions AS mentions, collect(c.name)[..5] AS top_characters
ORDER BY mentions DESC
LIMIT $limit
"""


@dataclass
class Ranked:
    name: str
    degree: int
    weighted: int
    centrality: float


@dataclass
class PathResult:
    path: list[str]
    verbs: list[list[str]]

    @property
    def hops(self) -> int:
        return len(self.path) - 1


class CypherAnalytics:
    def __init__(self, store) -> None:
        self.store = store

    def degree_centrality(self, limit: int = 10) -> list[Ranked]:
        n = self.store.run(CHARACTER_COUNT)[0]["n"]
        rows = self.store.run(DEGREE_CENTRALITY, limit=limit)
        denom = max(n - 1, 1)
        return [Ranked(r["name"], r["degree"], r["weighted"], r["degree"] / denom) for r in rows]

    def shortest_path(self, source: str, target: str, max_hops: int = 6) -> PathResult | None:
        if source.lower() == target.lower():
            return PathResult([source], [])
        query = SHORTEST_PATH.replace("{max_hops}", str(int(max_hops)))
        rows = self.store.run(query, source=source, target=target)
        return PathResult(rows[0]["path"], rows[0]["verbs"]) if rows else None

    def strongest_pairs(self, limit: int = 10) -> list[dict]:
        return self.store.run(STRONGEST_PAIRS, limit=limit)

    def events(self, limit: int = 10) -> list[dict]:
        return self.store.run(EVENT_PARTICIPANTS, limit=limit)


class OfflineAnalytics:
    def __init__(self, graph: dict) -> None:
        import networkx as nx

        self.nx = nx
        self.g = nx.Graph()
        for c in graph["characters"]:
            self.g.add_node(c["name"], mentions=c["mentions"])
        for e in graph["interactions"]:
            self.g.add_edge(e["source"], e["target"], weight=e["weight"], verbs=e["verbs"])
        self.graph = graph
        self._lower = {name.lower(): name for name in self.g.nodes}

    def _find(self, name: str) -> str | None:
        return self._lower.get(name.lower())

    def degree_centrality(self, limit: int = 10) -> list[Ranked]:
        centrality = self.nx.degree_centrality(self.g)
        ranked = [
            Ranked(n, self.g.degree(n), int(self.g.degree(n, weight="weight")), centrality[n])
            for n in self.g.nodes
        ]
        ranked.sort(key=lambda r: (-r.degree, -r.weighted, r.name))
        return ranked[:limit]

    def betweenness(self, limit: int = 10) -> list[tuple[str, float]]:
        """Characters who sit on many shortest paths: the 'bridges' between groups."""
        scores = self.nx.betweenness_centrality(self.g)
        return sorted(scores.items(), key=lambda kv: -kv[1])[:limit]

    def shortest_path(self, source: str, target: str, max_hops: int = 6) -> PathResult | None:
        a, b = self._find(source), self._find(target)
        if a is None or b is None:
            return None
        try:
            path = self.nx.shortest_path(self.g, a, b)
        except self.nx.NetworkXNoPath:
            return None
        if len(path) - 1 > max_hops:
            return None
        verbs = [self.g.edges[u, v]["verbs"] for u, v in zip(path, path[1:])]
        return PathResult(path, verbs)

    def strongest_pairs(self, limit: int = 10) -> list[dict]:
        return [
            {"source": e["source"], "target": e["target"], "weight": e["weight"], "verbs": e["verbs"]}
            for e in self.graph["interactions"][:limit]
        ]

    def events(self, limit: int = 10) -> list[dict]:
        by_event: dict[str, list[tuple[int, str]]] = {}
        for p in self.graph["participations"]:
            by_event.setdefault(p["event"], []).append((p["weight"], p["character"]))
        rows = []
        for e in self.graph["events"][:limit]:
            people = sorted(by_event.get(e["name"], []), reverse=True)
            rows.append({"event": e["name"], "mentions": e["mentions"],
                         "top_characters": [c for _, c in people[:5]]})
        return rows
