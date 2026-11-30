# Narrative Graph Analytics Pipeline

An end-to-end pipeline that turns the unstructured text of a fictional wiki into a **graph of
characters, events and relationships**, stores it in **Neo4j**, and runs **network analytics**
on it: who's most central to the story, who bridges separate groups, and the shortest chain of
relationships between any two characters.

```
 Fandom / MediaWiki        BeautifulSoup              spaCy NER + dependency parse         Neo4j (Ubuntu VM)
┌───────────────────┐   ┌──────────────────┐   ┌────────────────────────────────────┐   ┌──────────────────┐
│  scrape           │──▶│ clean paragraphs │──▶│ extract                            │──▶│ load             │
│  BFS crawl, cache │   │ (no infoboxes,   │   │  PERSON / EVENT entities           │   │  MERGE + UNWIND  │
│  retries, polite  │   │  refs, navboxes) │   │  alias resolution ("Sam" → Samwise)│   └────────┬─────────┘
└───────────────────┘   └──────────────────┘   │  verb linking pairs ("carry")      │            ▼
                                               └────────────────────────────────────┘   ┌──────────────────┐
                                                                                        │ analyze (Cypher) │
                                                                                        │  degree centrality│
                                                                                        │  shortest paths  │
                                                                                        └──────────────────┘
```

By default it crawls **The One Wiki to Rule Them All** (lotr.fandom.com), but any MediaWiki-based
wiki works (every Fandom wiki, e.g. Harry Potter, Star Wars, League of Legends).

## How it works

### 1. Scrape (`scraper.py`)
- Uses the MediaWiki `action=parse` API to get each article's rendered HTML, links and categories.
- **BeautifulSoup** removes infoboxes, tables, reference markers like `[1]`, navboxes, image
  captions and edit links, leaving clean narrative paragraphs.
- **Breadth-first crawl** from seed pages, following article links up to `--max-pages`.
- Polite and fault-tolerant: custom User-Agent, a delay between requests, retries with
  exponential backoff on network errors, 429 and 5xx. Every page is cached in `data/raw/`, so
  re-runs never download a page twice.

### 2. Extract (`nlp.py`, `entities.py`, `extract.py`)
- **spaCy** `en_core_web_sm` runs NER and dependency parsing on every paragraph.
- Pretrained NER is trained on news and misses names like "Gollum" or "Éowyn", so an
  **EntityRuler** is added *before* the statistical NER, seeded with character and event names
  taken from the wiki's own page titles and categories.
- **Relationship pairs**: two characters in the same sentence add 1 to the weight of their
  relationship. The pipeline also finds the **verb that links them** in the dependency tree,
  using their lowest common ancestor. For example, *"Sam carried Frodo"* gives `carry`.
- **Alias resolution** merges "Frodo", "Mr. Frodo" and "Frodo's" into a single
  *Frodo Baggins* node. Ambiguous names like "Baggins" are left alone rather than guessed.
- Characters mentioned only once are pruned as likely NER noise.
- Output: `data/processed/graph.json`.

### 3. Load (`graph_store.py`)
Graph model in Neo4j:
```
(:Character {name, mentions, pages})
(:Event {name, mentions})
(:Character)-[:INTERACTS_WITH {weight, verbs, examples}]->(:Character)
(:Character)-[:PARTICIPATED_IN {weight}]->(:Event)
```
Uniqueness constraints, idempotent `MERGE`s, and batched `UNWIND` writes of 500 rows at a time.

### 4. Analyze (`analytics.py`)
Cypher queries for:
- **Degree centrality**: number of distinct characters each character interacts with,
  normalized by *n − 1*, plus weighted degree.
- **Shortest path** between two characters with `shortestPath()`, showing the linking verbs on each hop.
- **Strongest relationships** and **event participants**.

The same analytics are also implemented with **NetworkX** (`--offline`), which adds
**betweenness centrality** to find the "bridge" characters between groups.

## Setup

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m spacy download en_core_web_sm
```

## Neo4j on an Ubuntu VM (via SSH)

1. Copy the setup script to the VM and run it there:
   ```bash
   scp scripts/setup_neo4j_ubuntu.sh you@your-vm:~
   ssh you@your-vm
   bash setup_neo4j_ubuntu.sh 'a-strong-password'
   exit
   ```
2. From your laptop, open an **SSH tunnel** so Neo4j never has to be exposed to the internet:
   ```bash
   ssh -N -L 7687:localhost:7687 -L 7474:localhost:7474 you@your-vm
   ```
   Leave that running. Neo4j on the VM is now reachable at `bolt://localhost:7687`, and the
   browser UI is at http://localhost:7474.
3. In another terminal:
   ```bash
   export NEO4J_PASSWORD='a-strong-password'
   ```

**No VM?** Run Neo4j locally with Docker instead: `NEO4J_PASSWORD=... docker compose up -d`.

## Usage

```bash
python -m narrative_graph --max-pages 60 scrape      # ~1 min (1 request/second)
python -m narrative_graph extract
python -m narrative_graph load
python -m narrative_graph analyze top                 # most central characters
python -m narrative_graph analyze path "Samwise Gamgee" "Saruman"
python -m narrative_graph analyze pairs               # strongest relationships
python -m narrative_graph analyze events

# Or all at once:
python -m narrative_graph run

# Without Neo4j (NetworkX on graph.json):
python -m narrative_graph analyze top --offline
python -m narrative_graph analyze bridges --offline   # betweenness centrality
```

Example output of `analyze path`:
```
3 hop(s):
  Samwise Gamgee
    --[carry]--> Frodo Baggins
    --[warn]--> Gandalf
    --[imprison]--> Saruman
```

### Another wiki

```bash
python -m narrative_graph --api-url https://harrypotter.fandom.com/api.php \
    --seeds "Harry Potter,Hermione Granger,Albus Dumbledore,Lord Voldemort" run --offline
```

### Useful Cypher in the Neo4j browser

```cypher
// Visualize Frodo's neighborhood
MATCH p=(:Character {name:'Frodo Baggins'})-[:INTERACTS_WITH]-() RETURN p LIMIT 50

// Relationships described with a specific verb
MATCH (a)-[r:INTERACTS_WITH]-(b) WHERE 'kill' IN r.verbs RETURN a.name, b.name, r.weight
```

## Configuration

| Environment variable    | Default                            |
|-------------------------|------------------------------------|
| `WIKI_API_URL`          | `https://lotr.fandom.com/api.php`  |
| `WIKI_SEEDS`            | Frodo, Sam, Gandalf, Aragorn, ...  |
| `MAX_PAGES`             | `60`                               |
| `REQUEST_DELAY_SECONDS` | `1.0`                              |
| `DATA_DIR`              | `data`                             |
| `NEO4J_URI`             | `bolt://localhost:7687`            |
| `NEO4J_USER`            | `neo4j`                            |
| `NEO4J_PASSWORD`        | (required for `load`/`analyze`)    |

## Tests

```bash
pytest
```
Covers HTML cleaning, the crawler (breadth-first order, retry on 503, missing pages, caching,
page limit, all with a fake HTTP session), alias resolution, graph building, and both analytics
back-ends. `tests/test_nlp.py` runs the real spaCy model and is skipped if it isn't installed.

## Project layout

```
narrative_graph/
├── cli.py          # command-line entry point (python -m narrative_graph)
├── config.py       # settings from environment variables
├── scraper.py      # stage 1: MediaWiki API + BeautifulSoup crawler
├── nlp.py          # stage 2a: spaCy NER, EntityRuler, verb linking
├── entities.py     # name normalization & alias resolution
├── extract.py      # stage 2b: facts -> weighted graph (graph.json)
├── graph_store.py  # stage 3: Neo4j loader
└── analytics.py    # stage 4: Cypher + NetworkX analytics
scripts/setup_neo4j_ubuntu.sh
tests/
```

## Notes

Wiki text on Fandom is licensed CC BY-SA. Scraped data stays local in `data/` (which is
git-ignored) and isn't redistributed. Please keep the request delay to avoid stressing the
wiki's servers.
