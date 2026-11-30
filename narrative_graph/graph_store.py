"""Stage 3: load the graph into Neo4j.

Graph model:

    (:Character {name, mentions, pages})
    (:Event {name, mentions})
    (:Character)-[:INTERACTS_WITH {weight, verbs, examples}]->(:Character)
    (:Character)-[:PARTICIPATED_IN {weight}]->(:Event)

INTERACTS_WITH is conceptually undirected; we store it once (source -> target) and query it
without a direction: ``(a)-[:INTERACTS_WITH]-(b)``.

Everything uses MERGE, so loading is idempotent: running it twice doesn't create duplicates.
Rows are sent in batches with UNWIND, which is far faster than one query per row.
"""

from __future__ import annotations

import logging
from typing import Iterable

log = logging.getLogger(__name__)

BATCH_SIZE = 500

CONSTRAINTS = [
    "CREATE CONSTRAINT character_name IF NOT EXISTS FOR (c:Character) REQUIRE c.name IS UNIQUE",
    "CREATE CONSTRAINT event_name IF NOT EXISTS FOR (e:Event) REQUIRE e.name IS UNIQUE",
]

MERGE_CHARACTERS = """
UNWIND $rows AS row
MERGE (c:Character {name: row.name})
SET c.mentions = row.mentions, c.pages = row.pages
"""

MERGE_EVENTS = """
UNWIND $rows AS row
MERGE (e:Event {name: row.name})
SET e.mentions = row.mentions
"""

MERGE_INTERACTIONS = """
UNWIND $rows AS row
MATCH (a:Character {name: row.source})
MATCH (b:Character {name: row.target})
MERGE (a)-[r:INTERACTS_WITH]->(b)
SET r.weight = row.weight, r.verbs = row.verbs, r.examples = row.examples
"""

MERGE_PARTICIPATIONS = """
UNWIND $rows AS row
MATCH (c:Character {name: row.character})
MATCH (e:Event {name: row.event})
MERGE (c)-[r:PARTICIPATED_IN]->(e)
SET r.weight = row.weight
"""


def batches(rows: list[dict], size: int = BATCH_SIZE) -> Iterable[list[dict]]:
    for i in range(0, len(rows), size):
        yield rows[i:i + size]


class Neo4jStore:
    def __init__(self, uri: str, user: str, password: str) -> None:
        from neo4j import GraphDatabase  # lazy import: only needed for this stage

        if not password:
            raise SystemExit("Set NEO4J_PASSWORD (and NEO4J_URI if Neo4j isn't on localhost).")
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.driver.verify_connectivity()
        log.info("Connected to Neo4j at %s", uri)

    def close(self) -> None:
        self.driver.close()

    def __enter__(self) -> "Neo4jStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def run(self, query: str, **params) -> list[dict]:
        records, _, _ = self.driver.execute_query(query, params)
        return [r.data() for r in records]

    def clear(self) -> None:
        self.run("MATCH (n) WHERE n:Character OR n:Event DETACH DELETE n")

    def load(self, graph: dict, clear_first: bool = True) -> None:
        for statement in CONSTRAINTS:
            self.run(statement)
        if clear_first:
            self.clear()

        steps = [
            (MERGE_CHARACTERS, graph["characters"], "characters"),
            (MERGE_EVENTS, graph["events"], "events"),
            (MERGE_INTERACTIONS, graph["interactions"], "interactions"),
            (MERGE_PARTICIPATIONS, graph["participations"], "participations"),
        ]
        for query, rows, label in steps:
            for batch in batches(rows):
                self.run(query, rows=batch)
            log.info("Loaded %d %s", len(rows), label)
