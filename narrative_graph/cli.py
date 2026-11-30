"""Command-line interface.

    python -m narrative_graph scrape            # stage 1: wiki -> data/raw/*.json
    python -m narrative_graph extract           # stage 2: raw text -> data/processed/graph.json
    python -m narrative_graph load              # stage 3: graph.json -> Neo4j
    python -m narrative_graph analyze top       # stage 4: degree centrality
    python -m narrative_graph analyze path "Frodo Baggins" "Saruman"
    python -m narrative_graph run               # all stages

Add --offline to ``analyze`` to use NetworkX on graph.json instead of Neo4j.
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import replace

from .config import Settings


def cmd_scrape(settings: Settings, args) -> None:
    from .scraper import WikiScraper

    scraper = WikiScraper(settings.wiki_api_url, settings.raw_dir, delay_s=settings.request_delay_s)
    pages = scraper.crawl(settings.seeds, settings.max_pages)
    print(f"Scraped {len(pages)} pages into {settings.raw_dir}/")


def cmd_extract(settings: Settings, args) -> None:
    from .entities import AliasResolver, normalize
    from .extract import GraphBuilder, save_graph
    from .nlp import build_pipeline, extract_facts
    from .scraper import WikiScraper

    pages = WikiScraper(settings.wiki_api_url, settings.raw_dir).load_cached()
    if not pages:
        raise SystemExit(f"No pages in {settings.raw_dir}/. Run the 'scrape' step first.")

    characters = [normalize(p.title) for p in pages if p.is_character]
    events = [normalize(p.title) for p in pages if p.is_event]
    logging.info("%d pages; %d known characters, %d known events", len(pages), len(characters), len(events))

    nlp = build_pipeline(settings.spacy_model, characters, events)
    builder = GraphBuilder(AliasResolver(characters))
    builder.add_all(extract_facts(nlp, ((p.title, p.paragraphs) for p in pages)))

    graph = builder.to_dict(min_mentions=args.min_mentions)
    save_graph(graph, settings.graph_file)
    print(f"Extracted {len(graph['characters'])} characters, {len(graph['events'])} events, "
          f"{len(graph['interactions'])} relationships -> {settings.graph_file}")


def cmd_load(settings: Settings, args) -> None:
    from .extract import load_graph
    from .graph_store import Neo4jStore

    graph = load_graph(settings.graph_file)
    with Neo4jStore(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password) as store:
        store.load(graph)
    print("Graph loaded into Neo4j.")


def cmd_analyze(settings: Settings, args) -> None:
    from .analytics import CypherAnalytics, OfflineAnalytics
    from .extract import load_graph

    store = None
    if args.offline:
        analytics = OfflineAnalytics(load_graph(settings.graph_file))
    else:
        from .graph_store import Neo4jStore
        store = Neo4jStore(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password)
        analytics = CypherAnalytics(store)

    try:
        if args.query == "top":
            print(f"{'#':>3}  {'Character':<30} {'Degree':>6} {'Weighted':>9} {'Centrality':>10}")
            for i, r in enumerate(analytics.degree_centrality(args.limit), 1):
                print(f"{i:>3}  {r.name:<30} {r.degree:>6} {r.weighted:>9} {r.centrality:>10.3f}")

        elif args.query == "pairs":
            for p in analytics.strongest_pairs(args.limit):
                verbs = ", ".join(p["verbs"]) or "-"
                print(f"{p['weight']:>4}  {p['source']} <-> {p['target']}   ({verbs})")

        elif args.query == "events":
            for e in analytics.events(args.limit):
                print(f"{e['mentions']:>4}  {e['event']}: {', '.join(e['top_characters']) or '-'}")

        elif args.query == "path":
            if len(args.names) != 2:
                raise SystemExit('Usage: analyze path "Character A" "Character B"')
            result = analytics.shortest_path(*args.names, max_hops=args.max_hops)
            if result is None:
                print(f"No path within {args.max_hops} hops (check spelling with 'analyze top').")
            else:
                print(f"{result.hops} hop(s):")
                print("  " + result.path[0])
                for name, verbs in zip(result.path[1:], result.verbs):
                    print(f"    --[{', '.join(verbs) or 'appears with'}]--> {name}")

        elif args.query == "bridges":
            if not args.offline:
                raise SystemExit("'bridges' (betweenness centrality) needs --offline.")
            for name, score in analytics.betweenness(args.limit):
                print(f"{score:.3f}  {name}")
    finally:
        if store is not None:
            store.close()


def cmd_run(settings: Settings, args) -> None:
    cmd_scrape(settings, args)
    cmd_extract(settings, args)
    if not args.offline:
        cmd_load(settings, args)
    args.query, args.names = "top", []
    cmd_analyze(settings, args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="narrative_graph", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    parser.add_argument("--max-pages", type=int, help="pages to crawl (default 60)")
    parser.add_argument("--seeds", help='comma-separated seed page titles, e.g. "Harry Potter,Albus Dumbledore"')
    parser.add_argument("--api-url", help="MediaWiki api.php URL, e.g. https://harrypotter.fandom.com/api.php")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("scrape", help="crawl the wiki")

    p_extract = sub.add_parser("extract", help="run NLP and build graph.json")
    p_extract.add_argument("--min-mentions", type=int, default=2)

    sub.add_parser("load", help="load graph.json into Neo4j")

    p_analyze = sub.add_parser("analyze", help="run graph analytics")
    p_analyze.add_argument("query", choices=["top", "pairs", "events", "path", "bridges"])
    p_analyze.add_argument("names", nargs="*", help='two names for "path"')
    p_analyze.add_argument("--offline", action="store_true", help="use NetworkX instead of Neo4j")
    p_analyze.add_argument("--limit", type=int, default=10)
    p_analyze.add_argument("--max-hops", type=int, default=6)

    p_run = sub.add_parser("run", help="scrape + extract + load + analyze")
    p_run.add_argument("--offline", action="store_true", help="skip Neo4j")
    p_run.add_argument("--min-mentions", type=int, default=2)
    p_run.add_argument("--limit", type=int, default=10)
    p_run.add_argument("--max-hops", type=int, default=6)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")

    settings = Settings.from_env()
    overrides = {}
    if args.max_pages:
        overrides["max_pages"] = args.max_pages
    if args.seeds:
        overrides["seeds"] = tuple(s.strip() for s in args.seeds.split(",") if s.strip())
    if args.api_url:
        overrides["wiki_api_url"] = args.api_url
    settings = replace(settings, **overrides)

    commands = {"scrape": cmd_scrape, "extract": cmd_extract, "load": cmd_load,
                "analyze": cmd_analyze, "run": cmd_run}
    try:
        commands[args.command](settings, args)
    except KeyboardInterrupt:
        sys.exit(130)
