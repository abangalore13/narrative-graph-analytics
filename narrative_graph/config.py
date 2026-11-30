"""Settings for the pipeline, read from environment variables with sensible defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# The default target is The One Wiki to Rule Them All (lotr.fandom.com). Any MediaWiki-based
# wiki (every Fandom wiki, Wikipedia, etc.) works: set WIKI_API_URL and pass your own seeds.
DEFAULT_API_URL = "https://lotr.fandom.com/api.php"
DEFAULT_SEEDS = (
    "Frodo Baggins",
    "Samwise Gamgee",
    "Gandalf",
    "Aragorn II",
    "Gollum",
    "Sauron",
    "War of the Ring",
)


@dataclass(frozen=True)
class Settings:
    wiki_api_url: str = DEFAULT_API_URL
    seeds: tuple[str, ...] = DEFAULT_SEEDS
    max_pages: int = 60
    request_delay_s: float = 1.0
    data_dir: Path = Path("data")
    spacy_model: str = "en_core_web_sm"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = field(default="", repr=False)  # never printed

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def graph_file(self) -> Path:
        return self.data_dir / "processed" / "graph.json"

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        seeds = env.get("WIKI_SEEDS")
        return cls(
            wiki_api_url=env.get("WIKI_API_URL", DEFAULT_API_URL),
            seeds=tuple(s.strip() for s in seeds.split(",") if s.strip()) if seeds else DEFAULT_SEEDS,
            max_pages=int(env.get("MAX_PAGES", 60)),
            request_delay_s=float(env.get("REQUEST_DELAY_SECONDS", 1.0)),
            data_dir=Path(env.get("DATA_DIR", "data")),
            spacy_model=env.get("SPACY_MODEL", "en_core_web_sm"),
            neo4j_uri=env.get("NEO4J_URI", "bolt://localhost:7687"),
            neo4j_user=env.get("NEO4J_USER", "neo4j"),
            neo4j_password=env.get("NEO4J_PASSWORD", ""),
        )
