"""Build and query a private, release-pinned thematic graph from the local lake."""

import argparse
import json
from collections import Counter
from pathlib import Path

from neo4j import GraphDatabase

from app.data.layers import LayerStore
from app.domain.common import AnalyticsError, fingerprint

# Only the graph worker shares this private network namespace.
URI = "bolt://127.0.0.1:7687"
LABELS = ("LakeTopic", "LakeArticle", "LakeAffiliation")
TRAVERSALS = """
MATCH (t:LakeTopic {release:$r})-[:HAS_ARTICLE]->(a:LakeArticle {release:$r})
      -[:HAS_AFFILIATION]->(f:LakeAffiliation {release:$r})
RETURN t.id AS topic, a.year AS year, f.id AS affiliation, count(DISTINCT a) AS count
"""
EXPLORE = """
MATCH (:LakeGraph {id:$r, ready:true})
MATCH (t:LakeTopic {release:$r, id:$topic})-[:HAS_ARTICLE]->(a:LakeArticle {release:$r})
      -[:HAS_AFFILIATION]->(f:LakeAffiliation {release:$r})
WHERE $year IS NULL OR a.year=$year
RETURN f.id AS affiliation, count(DISTINCT a) AS articles
ORDER BY articles DESC, affiliation LIMIT $limit
"""


def projection(store, release):
    if release["format"] != "centinela-delta-layers-v1":
        raise AnalyticsError(
            "graph_source", "Select a published Delta research release"
        )
    study = json.loads(store.read_blob(release, "study_results"))
    topics = sorted(t["topic_id"] for t in study["topics"])
    if (
        len(set(topics)) != len(topics)
        or study["run_id"] != release["lineage"]["study_run_id"]
    ):
        raise AnalyticsError("graph_source", "Topic model and release differ")
    docs = {
        r["document_id"]: (r["article_id"], r["year"])
        for r in store.read_table(release, "silver_prepared_documents")
    }
    assignments = store.read_table(release, "silver_topic_assignments")
    if len(docs) != len(assignments) or set(docs) != {
        r["document_id"] for r in assignments
    }:
        raise AnalyticsError(
            "graph_source", "Prepared documents and assignments differ"
        )
    articles = {}
    for row in assignments:
        if row["topic_id"] is None:
            continue
        article, year = docs[row["document_id"]]
        if article in articles or row["topic_id"] not in topics:
            raise AnalyticsError("graph_source", "Invalid frozen topic assignment")
        articles[article] = (row["topic_id"], year)
    annual = Counter(articles.values())
    for row in store.read_table(release, "gold_annual_series"):
        if annual[(row["topic_id"], row["year"])] != row["count"]:
            raise AnalyticsError("graph_source", "Assigned articles differ from Gold")
    links = sorted(
        (r["article_id"], r["affiliation_id"])
        for r in store.read_table(release, "silver_articles_affiliations")
        if r["article_id"] in articles
    )
    if len(set(links)) != len(links):
        raise AnalyticsError("graph_source", "Duplicate local affiliation relation")
    counts = Counter((*articles[a], f) for a, f in links)
    return topics, articles, links, counts, study["topic_model_id"]


def _write_rows(session, query, rows, release):
    for start in range(0, len(rows), 1000):
        session.run(query, r=release, rows=rows[start : start + 1000]).consume()


def verify_graph(session, rid, topics, articles, links, expected):
    count = session.run(
        "MATCH (n) WHERE (n:LakeTopic OR n:LakeArticle OR n:LakeAffiliation) "
        "AND n.release=$r RETURN labels(n)[0] AS kind, count(*) AS n",
        r=rid,
    )
    sizes = {r["kind"]: r["n"] for r in count}
    for label, size in zip(
        LABELS, (len(topics), len(articles), len({f for _, f in links})), strict=True
    ):
        if sizes.get(label, 0) != size:
            raise AnalyticsError("graph_integrity", "Graph node counts differ")
    memberships = session.run(
        "MATCH (t:LakeTopic {release:$r})-[:HAS_ARTICLE]->(a:LakeArticle {release:$r}) "
        "RETURN a.id AS id,t.id AS topic,a.year AS year",
        r=rid,
    )
    actual = Counter((r["id"], r["topic"], r["year"]) for r in memberships)
    if actual != Counter((a, t, y) for a, (t, y) in articles.items()):
        raise AnalyticsError("graph_integrity", "Topic to article paths differ")
    relations = session.run(
        "MATCH (a:LakeArticle {release:$r})-[:HAS_AFFILIATION]->"
        "(f:LakeAffiliation {release:$r}) "
        "RETURN a.id AS article, f.id AS affiliation",
        r=rid,
    )
    if Counter((r["article"], r["affiliation"]) for r in relations) != Counter(links):
        raise AnalyticsError("graph_integrity", "Article to affiliation paths differ")
    cypher = {
        (r["topic"], r["year"], r["affiliation"]): r["count"]
        for r in session.run(TRAVERSALS, r=rid)
    }
    if cypher != expected:
        raise AnalyticsError("graph_integrity", "Traversal counts differ from Delta")
    return {
        "topics": len(topics),
        "assigned_articles": len(articles),
        "article_affiliations": len(links),
        "affiliations": sizes.get("LakeAffiliation", 0),
        "topic_year_affiliation_groups": len(cypher),
        "groups_sha256": fingerprint(sorted((*key, n) for key, n in cypher.items())),
    }


def build(session, store, release):
    rid = release["release_id"]
    topics, articles, links, counts, model = projection(store, release)
    for label in LABELS:
        session.run(
            f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) "
            "REQUIRE (n.release, n.id) IS UNIQUE"
        ).consume()
    session.run(
        "CREATE CONSTRAINT IF NOT EXISTS FOR (g:LakeGraph) REQUIRE g.id IS UNIQUE"
    ).consume()
    ready = session.run(
        "MERGE (g:LakeGraph {id:$r}) ON CREATE SET g.ready=false "
        "RETURN g.ready AS ready",
        r=rid,
    ).single()["ready"]
    if not ready:
        _write_rows(
            session,
            "UNWIND $rows AS id MERGE (:LakeTopic {release:$r,id:id})",
            topics,
            rid,
        )
        _write_rows(
            session,
            "UNWIND $rows AS row MATCH (t:LakeTopic {release:$r,id:row.topic}) "
            "MERGE (a:LakeArticle {release:$r,id:row.id}) SET a.year=row.year "
            "MERGE (t)-[:HAS_ARTICLE]->(a)",
            [
                {"id": a, "topic": t, "year": y}
                for a, (t, y) in sorted(articles.items())
            ],
            rid,
        )
        _write_rows(
            session,
            "UNWIND $rows AS row MATCH (a:LakeArticle {release:$r,id:row.article}) "
            "MERGE (f:LakeAffiliation {release:$r,id:row.affiliation}) "
            "MERGE (a)-[:HAS_AFFILIATION]->(f)",
            [{"article": a, "affiliation": f} for a, f in links],
            rid,
        )
    result = verify_graph(session, rid, topics, articles, links, counts)
    session.run(
        "MATCH (g:LakeGraph {id:$r}) SET g.ready=true,g.model=$model",
        r=rid,
        model=model,
    ).consume()
    return {
        "status": "passed",
        "release_id": rid,
        "model_id": model,
        "existing_projection": ready,
        **result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "explore"))
    parser.add_argument("--store", type=Path, default=Path("/lake"))
    parser.add_argument("--release", required=True)
    parser.add_argument("--topic")
    parser.add_argument("--year", type=int)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    store = LayerStore(args.store)
    release = store.release(args.release)
    with (
        GraphDatabase.driver(URI, auth=None) as driver,
        driver.session(database="neo4j") as session,
    ):
        if args.command == "build":
            result = build(session, store, release)
        else:
            if not args.topic or not 1 <= args.limit <= 100:
                parser.error("Provide --topic and a --limit of 1..100")
            ready = session.run(
                "MATCH (g:LakeGraph {id:$r, ready:true}) RETURN g.model AS model",
                r=args.release,
            ).single()
            if not ready:
                parser.error("Projection unavailable for this release")
            result = {
                "release_id": args.release,
                "model_id": ready["model"],
                "topic": args.topic,
                "year": args.year,
                "items": [
                    r.data()
                    for r in session.run(
                        EXPLORE,
                        r=args.release,
                        topic=args.topic,
                        year=args.year,
                        limit=args.limit,
                    )
                ],
            }
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
