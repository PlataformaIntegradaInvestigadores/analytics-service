"""Prepare and publish a catalogue-bound analytical release over Delta."""

import argparse
import json
import os
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import pyarrow as pa

from app.catalog import ingest
from app.core.provenance import sha256_file
from app.data.layers import LayerStore
from app.data.models import ModelStore
from app.domain.common import AnalyticsError, canonical_json, fingerprint
from app.domain.institutional_quality import POLICY as QUALITY_POLICY
from app.domain.institutional_quality import RULES_SHA256, normalize_record
from app.domain.linguistic_quality import POLICY, normalize_model_text
from app.layer import _objects, _verified_report
from app.linguistic_release import _derived_tables
from app.research_execution import run_study


def prepare(intake, release_id, output, *, institutional_quality=False):
    """Export pinned input for model execution; preserve originals in Delta."""
    output = Path(output).resolve()
    if output.is_relative_to(Path(__file__).resolve().parents[1]):
        raise AnalyticsError("unsafe_study_output", "Use external private storage")
    archive = LayerStore(intake)
    release = archive.release(release_id)
    archive.verify(release_id)
    with output.open("xb"):
        pass
    audit = Counter()
    rules = Counter()
    try:
        with closing(sqlite3.connect(output)) as db, db:
            db.execute(
                "CREATE TABLE articles(article_id TEXT,publication_date TEXT,"
                "year INTEGER,document TEXT,original TEXT)"
            )
            for row in archive.read_table(release, "silver_articles"):
                doc = json.loads(row["document"])
                original = canonical_json(doc)
                # The catalogue unit is the Scopus record. DOI is bibliographic
                # metadata and may be shared by records with different texts.
                doc["document_id"] = "source:" + fingerprint(
                    ["centinela-platform", row["article_id"]]
                )
                if institutional_quality:
                    fields, evidence = normalize_record(
                        doc.get("title"), doc.get("abstract")
                    )
                    doc["title"], doc["abstract"] = fields
                    audit["documents"] += 1
                    audit["documents_changed"] += evidence["changed"]
                    audit["language_hint:" + evidence["language_hint"]] += 1
                    rules.update(evidence["rule_counts"])
                else:
                    for field in ("title", "abstract"):
                        if doc.get(field):
                            doc[field], _ = normalize_model_text(doc[field])
                db.execute(
                    "INSERT INTO articles VALUES(?,?,?,?,?)",
                    (
                        row["article_id"],
                        row["publication_date"],
                        row["year"],
                        canonical_json(doc),
                        original,
                    ),
                )
            db.execute("CREATE TABLE manifest(payload TEXT)")
            manifest = {
                "source_version": release["lineage"]["source_version"],
                "use_scope": "research_authorized_as_declared",
                "articles": release["tables"]["silver_articles"]["rows"],
                "catalog_release_id": release_id,
                "lexical_policy": QUALITY_POLICY if institutional_quality else POLICY,
                "lexical_audit": (
                    {
                        "counts": dict(audit),
                        "rules": dict(rules),
                        "rules_sha256": RULES_SHA256,
                    }
                    if institutional_quality
                    else {"scope": "legacy-v2 applied separately to title and abstract"}
                ),
                "document_identity_policy": "centinela-platform-scopus-v1",
            }
            db.execute("INSERT INTO manifest VALUES(?)", (canonical_json(manifest),))
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return manifest


def publish(
    intake, release_id, corpus, study_directory, plan, destination, expected_parent=None
):
    archive = LayerStore(intake)
    source = archive.release(release_id)
    archive.verify(release_id)
    corpus, study_directory, plan = map(Path, (corpus, study_directory, plan))
    report = _verified_report(study_directory / "report.json")
    inventory = json.loads((study_directory / "run-manifest.json").read_text())
    for name, digest in inventory.items():
        if Path(name).name != name or sha256_file(study_directory / name) != digest:
            raise AnalyticsError("study_artifact_mismatch", "Study files changed")
    with closing(sqlite3.connect(corpus)) as db:
        origin = json.loads(db.execute("SELECT payload FROM manifest").fetchone()[0])
    if (
        origin["catalog_release_id"] != release_id
        or report["identity"]["source_snapshot_sha256"] != sha256_file(corpus)
        or report["identity"]["source_version"] != source["lineage"]["source_version"]
    ):
        raise AnalyticsError(
            "layer_lineage_mismatch", "Catalogue, corpus and study differ"
        )
    model = ModelStore(study_directory / "models.sqlite").load(report["topic_model_id"])
    tables = _derived_tables(report, [], study_directory / "prepared.sqlite", model)
    # No paired candidate experiment was executed by this job.
    del tables["gold_topic_comparison"]
    for name in source["tables"]:
        table = archive.arrow_table(source, name)
        tables[name] = {
            "schema": table.schema,
            "layer": source["tables"][name]["layer"],
            "batches": (
                batch.to_pylist() for batch in table.to_batches(max_chunksize=5000)
            ),
        }
    tables["silver_articles_authors"] = _objects(
        [], "silver", [("article_id", pa.string()), ("author_id", pa.string())]
    )
    tables["bronze_authors"] = _objects(
        [],
        "bronze",
        [
            (field, pa.string())
            for field in ("identifier", "first_name", "last_name", "auth_name")
        ],
    )
    blobs = {
        name: {"layer": layer, "path": study_directory / filename}
        for name, layer, filename in (
            ("study_results", "gold", "report.json"),
            ("study_topic_models", "models", "models.sqlite"),
            ("study_protocol", "silver", "protocol.json"),
        )
    }
    destination = Path(destination).resolve()
    if (
        destination.is_relative_to(Path(__file__).resolve().parents[1])
        or destination == archive.root
        or destination in corpus.parents
    ):
        raise AnalyticsError(
            "unsafe_layer_output", "Use separate private publication storage"
        )
    target = LayerStore(destination, create=True, table_format="delta")
    lineage = {
        "dataset": origin["source_version"],
        "source_sha256": {},
        "catalog_release_id": release_id,
        "study_run_id": report["run_id"],
        "source_snapshot_sha256": sha256_file(corpus),
        "signed_plan_sha256": sha256_file(plan),
        "lexical_policy": origin.get("lexical_policy", POLICY),
        "lexical_audit": origin.get("lexical_audit", {}),
        "document_identity_policy": origin.get("document_identity_policy", "legacy"),
        "author_catalog_available": False,
        "source": "centinela-platform-api",
        "catalog_received": source["lineage"]["received"],
        "catalog_rejected": source["lineage"].get("rejected", 0),
        "catalog_profile": source["lineage"].get("catalog_profile", {}),
        "descriptor_origin": "author_keywords_from_search_topics",
        "human_evaluation": "pending",
    }
    hashes = {corpus: sha256_file(corpus), plan: sha256_file(plan)}
    hashes.update({spec["path"]: sha256_file(spec["path"]) for spec in blobs.values()})
    release = target.publish(
        tables, blobs, lineage, expected_parent=expected_parent, source_hashes=hashes
    )
    return target.verify(release["release_id"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get("ANALYTICS_CATALOG_URL"))
    parser.add_argument("--lake", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--approval-reference", required=True)
    parser.add_argument("--articles-key", default="articles")
    args = parser.parse_args()
    if not args.url:
        parser.error("Set ANALYTICS_CATALOG_URL or --url")
    args.work.mkdir(parents=True, exist_ok=False)
    loaded = ingest(
        args.url, args.lake, args.approval_reference, articles_key=args.articles_key
    )
    intake = args.lake / "catalog-intake"
    corpus = args.work / "prepared-source.sqlite"
    prepare(intake, loaded["release_id"], corpus)
    run_study(
        corpus,
        args.work / "study",
        json.loads(args.protocol.read_text(encoding="utf8")),
    )
    result = publish(
        intake,
        loaded["release_id"],
        corpus,
        args.work / "study",
        args.plan,
        args.work / "publication",
    )
    receipt = {
        "status": "ready_for_institutional_verification",
        "verification": result,
        "publication_directory": str(args.work / "publication"),
        "catalog_release_id": loaded["release_id"],
        "protocol_sha256": sha256_file(args.protocol),
        "plan_sha256": sha256_file(args.plan),
    }
    (args.work / "completion.json").write_text(canonical_json(receipt), encoding="utf8")
    print(canonical_json(receipt))


if __name__ == "__main__":
    main()
