"""Reconcile a private Delta release with its real baseline and rehearse recovery."""

import argparse
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from app.core.provenance import sha256_file
from app.data.layers import LayerStore
from app.domain.common import AnalyticsError


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compare(previous, baseline, store, release):
    require(release["format"] == "centinela-delta-layers-v1", "Select a Delta release")
    for field in ("dataset", "source_sha256", "study_run_id", "review_run_id"):
        require(baseline["lineage"][field] == release["lineage"][field], field)
    for collection in ("tables", "blobs"):
        require(set(baseline[collection]) == set(release[collection]), collection)
    for name in release["blobs"]:
        require(baseline["blobs"][name] == release["blobs"][name], name)
    counts = {}
    for name, spec in release["tables"].items():
        left = previous.arrow_table(baseline, name)
        right = store.arrow_table(release, name)
        require(spec["extension"] == ".delta" and left.schema == right.schema, name)
        if not left.equals(right):
            keys = [(k, "ascending") for k in left.column_names]
            require(left.sort_by(keys).equals(right.sort_by(keys)), name)
        counts[name] = right.num_rows
    return counts


def rehearse(store, release, tmp):
    root = tmp / "restored"
    restored = LayerStore(root, create=True, table_format="delta")
    with store._read() as db, closing(sqlite3.connect(restored.catalog)) as backup:
        db.backup(backup)
    for folder in ("objects", "tables"):
        shutil.copytree(store.root / folder, root / folder, dirs_exist_ok=True)
    require(restored.release() == release, "Restore of catalog failed")
    restored.verify(release["release_id"])
    # Exercise a second Delta version with two actual chronological partitions.
    # This *separate* catalog only verifies storage and is never served as a study.
    demo = LayerStore(tmp / "history", create=True, table_format="delta")
    name = "gold_annual_series"
    data = store.arrow_table(release, name).sort_by(
        [("year", "ascending"), ("topic_id", "ascending")]
    )
    years = sorted(set(data["year"].to_pylist()))
    require(len(years) > 1, "Multiple years required")
    rows = data.to_pylist()
    earlier = [r for r in rows if r["year"] < years[-1]]

    def publish(records, parent=None):
        return demo.publish(
            {name: {"schema": data.schema, "layer": "gold", "batches": [records]}},
            {},
            {"audit_of": release["release_id"]},
            expected_parent=parent,
        )

    first = publish(earlier)
    second = publish(rows, first["release_id"])
    require(
        second["tables"][name]["version"] > first["tables"][name]["version"],
        "No Delta history",
    )
    require(publish(rows, first["release_id"]) == second, "Retry advanced publication")
    try:
        publish(earlier, first["release_id"])
    except AnalyticsError as exc:
        require(exc.code == "concurrent_release", "Wrong conflict")
    else:
        raise ValueError("Expected parent conflict")
    for rec, records in ((first, earlier), (second, rows)):
        out = demo.arrow_table(rec, name).sort_by(
            [("year", "ascending"), ("topic_id", "ascending")]
        )
        require(out.to_pylist() == records, "Pinned data changed")
    require(demo.release() == second and len(demo.history()) == 2, "Catalog changed")
    return {
        "restored_full_release": True,
        "physical_table_versions": [
            rec["tables"][name]["version"] for rec in (first, second)
        ],
        "historical_rows": [len(earlier), len(rows)],
        "retry_idempotent": True,
        "stale_parent_rejected": True,
    }


def replay_preparation(store, release, raw, tmp):
    from app.data.research_corpus import ingest_research
    from app.research_execution import prepare
    from app.schemas.study import StudyProtocol

    study = json.loads(store.read_blob(release, "study_results"))
    protocol = StudyProtocol.model_validate(study["protocol"])
    corpus = tmp / "corpus.sqlite"
    ingest_research(raw, corpus, approval_reference=protocol.approval_reference)
    documents, origin, prep = prepare(corpus, protocol, tmp / "prepared.sqlite")
    require(
        origin["source_sha256"] == release["lineage"]["source_sha256"], "Wrong sources"
    )
    require(
        prep["workset_id"] == study["preparation"]["workset_id"]
        and prep["decisions"] == study["preparation"]["decisions"],
        "Decisions differ",
    )
    actual = {
        r["document_id"]: (r["article_id"], r["year"], r["text"]) for r in documents
    }
    silver = {
        r["document_id"]: (r["article_id"], r["year"], r["text"])
        for r in store.read_table(release, "silver_prepared_documents")
    }
    require(len(actual) == len(documents) and actual == silver, "Prepared texts differ")
    return {
        k: prep[k] for k in ("input_articles", "included", "workset_id", "decisions")
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("store", "baseline", "raw", "plan"):
        p.add_argument("--" + name, type=Path, required=True)
    args = p.parse_args()
    store, old = LayerStore(args.store), LayerStore(args.baseline)
    release, baseline = store.release(), old.release()
    lineage = release["lineage"]
    require(sha256_file(args.plan) == lineage["signed_plan_sha256"], "Wrong FAA")
    require(
        all(
            sha256_file(args.raw / k) == v for k, v in lineage["source_sha256"].items()
        ),
        "Changed source",
    )
    old.verify(baseline["release_id"])
    store.verify(release["release_id"])
    counts = compare(old, baseline, store, release)
    with TemporaryDirectory(prefix="lake-recovery-", dir=store.root.parent) as tmp:
        recovery = rehearse(store, release, Path(tmp))
        prep = replay_preparation(store, release, args.raw, Path(tmp))
    require(store.release() == release, "Publication changed during verification")
    print(
        json.dumps(
            {
                "status": "passed",
                "release_id": release["release_id"],
                "baseline_release": baseline["release_id"],
                "plan_sha256": lineage["signed_plan_sha256"],
                "dataset": lineage["dataset"],
                "source_files": len(lineage["source_sha256"]),
                "study_run": lineage["study_run_id"],
                "review_run": lineage["review_run_id"],
                "software_sha256": lineage["software_sha256"],
                "tables": len(counts),
                "blobs": len(release["blobs"]),
                "row_counts": counts,
                "recovery": recovery,
                "preparation": prep,
            }
        )
    )


if __name__ == "__main__":
    main()
