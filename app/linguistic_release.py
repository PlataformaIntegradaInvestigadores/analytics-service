"""Publish the reviewed linguistic study as a private child of a Delta archive."""

import argparse
import json
import shutil
from collections import defaultdict
from pathlib import Path

from app.application.topic_map import frozen_map
from app.application.topic_terms import term_membership, topic_term_weights
from app.core.provenance import sha256_file, source_files
from app.data.documents import read_database
from app.data.layers import LayerStore
from app.data.models import ModelStore
from app.domain.common import AnalyticsError, canonical_json, fingerprint
from app.layer import _objects, _sql_table, _verified_report
from app.research_execution import topic_quality


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(canonical_json(value), encoding="utf-8")


def _inherited(archive, parent, name):
    table = archive.arrow_table(parent, name)
    return {
        "schema": table.schema,
        "layer": parent["tables"][name]["layer"],
        "batches": (
            batch.to_pylist() for batch in table.to_batches(max_chunksize=5000)
        ),
    }


def _term_index(study, model, prepared):
    import pyarrow as pa

    selected = defaultdict(list)
    with read_database(prepared) as db:
        for article, text, topic in db.execute(
            "SELECT p.article_id,p.text,a.topic_id FROM prepared p "
            "JOIN assignments a USING(document_id) WHERE a.topic_id IS NOT NULL "
            "ORDER BY a.topic_id,p.article_id"
        ):
            selected[topic].append({"article_id": article, "text": text})
    rows = []
    for node in study["topics"]:
        topic = node["topic_id"]
        weights = topic_term_weights(model, node)
        rows.extend(
            {"topic_id": topic, **row}
            for row in term_membership(selected[topic], weights, model)
        )
    return _objects(
        rows,
        "silver",
        [("topic_id", pa.string()), ("article_id", pa.string()), ("term", pa.string())],
    )


def _derived_tables(study, candidates, prepared, model):
    import pyarrow as pa

    i, s, f = pa.int64(), pa.string(), pa.float64()
    prediction = study["prediction"]
    records = [
        (partition, row)
        for partition, key in (
            ("development", "validation_records"),
            ("previously_observed_exploratory", "test_records"),
        )
        for row in prediction[key]
    ]
    forecasts = [
        {
            "candidate_id": name,
            "topic_id": r["topic_id"],
            "year": r["year"],
            "observed": r["observed"],
            "prediction": r[value],
            "model_id": r["model_id"] if name == "ridge" else None,
            "trained_through": r["observed_through"],
            "partition": partition,
        }
        for partition, r in records
        for name, value in (
            ("ridge", "prediction"),
            ("last_value", "baseline_last_value"),
        )
    ]
    series_schema = [
        ("topic_id", s),
        ("year", i),
        ("count", i),
        ("denominator", i),
        ("share", f),
        ("coverage", s),
        ("unassigned_documents", i),
    ]
    return {
        "silver_prepared_documents": _sql_table(
            prepared, "prepared", layer="silver", integers=("year",)
        ),
        "silver_topic_assignments": _sql_table(prepared, "assignments", layer="silver"),
        "silver_topic_term_articles": _term_index(study, model, prepared),
        "gold_annual_series": _objects(
            [
                {"topic_id": topic, **row}
                for topic, rows in sorted(study["series"].items())
                for row in rows
            ],
            "gold",
            series_schema,
        ),
        "gold_forecast_comparison": _objects(
            forecasts,
            "gold",
            [
                (name, t)
                for name, t in (
                    ("candidate_id", s),
                    ("topic_id", s),
                    ("year", i),
                    ("observed", i),
                    ("prediction", f),
                    ("model_id", s),
                    ("trained_through", i),
                    ("partition", s),
                )
            ],
        ),
        "gold_topic_comparison": _objects(
            [
                {
                    "candidate_id": c["candidate_id"],
                    "model_id": c["model_id"],
                    "training_json": canonical_json(c["training"]),
                    "validation_json": canonical_json(c["validation"]),
                }
                for c in candidates
            ],
            "gold",
            [
                ("candidate_id", s),
                ("model_id", s),
                ("training_json", s),
                ("validation_json", s),
            ],
        ),
    }


def _study_for_dashboard(study, model, candidates, prepared, output, catalog):
    chosen = next(c for c in candidates if c["model_id"] == model["model_id"])
    fit = study["protocol"]["topic_fit_end"]
    cutoff = study["protocol"]["validation_end"]
    end = study["protocol"]["test_end"]
    with read_database(prepared) as db:
        observations = [
            {"text": row[0]}
            for row in db.execute(
                "SELECT text FROM prepared WHERE year > ? ORDER BY document_id",
                (cutoff,),
            )
        ]
    diagnostic = topic_quality(model, observations)
    attributes = ("mean_npmi", "term_diversity", "document_count")
    dashboard = {
        **study,
        "topics": [
            {**topic, **catalog.get(topic["topic_id"], {})} for topic in study["topics"]
        ],
        "topic_quality_train": {k: chosen["training"][k] for k in attributes},
        "topic_quality_test": {k: diagnostic[k] for k in attributes},
        "topic_candidates": [
            {
                "topics": c["k"],
                "model_id": c["model_id"],
                "mean_npmi": c["validation"]["mean_npmi"],
                "term_diversity": c["validation"]["term_diversity"],
            }
            for c in candidates
        ],
        "protocol": {
            **study["protocol"],
            "rationale": (
                "Cohorte fija y reconstrucción por año de publicación. "
                f"Títulos y resúmenes. Vocabulario ajustado hasta {fit}. "
                f"Validación {fit + 1}–{cutoff} y diagnóstico {cutoff + 1}–{end}."
            ),
        },
    }
    dashboard.pop("report_sha256")
    dashboard["report_sha256"] = fingerprint(dashboard)
    save(output, dashboard)


def reviewed_catalog(judgment, study):
    records = judgment["topics_reviewed"]
    expected = {topic["topic_id"] for topic in study["topics"]}
    if all(isinstance(record, str) for record in records):
        if len(records) == len(expected) and set(records) == expected:
            return {}
    elif all(isinstance(record, dict) for record in records):
        catalog = {}
        for record in records:
            topic = record.get("topic_id")
            label = record.get("label")
            scope = record.get("scope")
            if (
                not isinstance(topic, str)
                or not isinstance(label, str)
                or not isinstance(scope, str)
                or not 0 < len(label.strip()) <= 80
                or not 0 < len(scope.strip()) <= 320
                or topic in catalog
            ):
                break
            catalog[topic] = {"label": label.strip(), "scope": scope.strip()}
        else:
            if set(catalog) == expected and len(
                {row["label"].casefold() for row in catalog.values()}
            ) == len(expected):
                return catalog
    raise AnalyticsError(
        "incomplete_topic_catalog", "Review every topic with a unique label"
    )


def publish(reference, directory, destination, plan, semantic):
    reference, directory, destination, plan, semantic = map(
        lambda x: Path(x).resolve(), (reference, directory, destination, plan, semantic)
    )
    if destination.is_relative_to(Path(__file__).resolve().parents[1]) or any(
        a.is_relative_to(destination) or destination.is_relative_to(a)
        for a in (reference, directory)
    ):
        raise AnalyticsError("unsafe_layer_output", "Use a separate private archive")
    study = _verified_report(directory / "report.json")
    artifacts = read(directory / "run-manifest.json")
    for name, digest in artifacts.items():
        if Path(name).name != name or sha256_file(directory / name) != digest:
            raise AnalyticsError(
                "study_artifact_mismatch", "Experiment artifact changed"
            )
    decision = read(directory / "decision.json")
    judgment = read(semantic)
    if (
        decision["status"] != "candidate_pending_semantic_review"
        or judgment.get("decision") != "publish_local"
        or judgment.get("model_id") != study["topic_model_id"]
        or judgment.get("run_id") != study["run_id"]
        or not judgment.get("topics_reviewed")
    ):
        raise AnalyticsError(
            "semantic_review_required", "Use the matching technical semantic review"
        )
    catalog = reviewed_catalog(judgment, study)
    if (
        study["identity"]["protocol"].get("references")
        == "published parent and predecessor"
        and not catalog
    ):
        raise AnalyticsError(
            "incomplete_topic_catalog", "Use reviewed labels and scope for every topic"
        )
    reference_archive = LayerStore(reference)
    parent = reference_archive.release(
        study["identity"]["protocol"]["baseline_release"]
    )
    faa = sha256_file(plan)
    parent_study = json.loads(reference_archive.read_blob(parent, "study_results"))
    expected_model = study["identity"]["protocol"]["baseline_model_id"]
    if (
        parent["format"] != "centinela-delta-layers-v1"
        or parent_study["topic_model_id"] != expected_model
        or parent["lineage"]["signed_plan_sha256"] != faa
        or parent["lineage"]["source_snapshot_sha256"] != study["identity"]["corpus"]
    ):
        raise AnalyticsError("layer_lineage_mismatch", "Parent, corpus or plan differs")
    if not destination.exists():
        shutil.copytree(reference, destination)
    archive = LayerStore(destination, table_format="delta")
    if archive.release(parent["release_id"]) != parent:
        raise AnalyticsError("layer_lineage_mismatch", "Copied parent differs")
    prepared = directory / "prepared.sqlite"
    with read_database(prepared) as db:
        new_cohort = set(db.execute("SELECT document_id,article_id,year FROM prepared"))
    old_cohort = {
        (r["document_id"], r["article_id"], r["year"])
        for r in archive.read_table(parent, "silver_prepared_documents")
    }
    if new_cohort != old_cohort:
        raise AnalyticsError(
            "cohort_changed", "Published cohort differs from reference"
        )
    model = ModelStore(directory / "models.sqlite").load(study["topic_model_id"])
    candidates = read(directory / "topic-experiment.json")
    dashboard_path = directory / "release-study.json"
    _study_for_dashboard(study, model, candidates, prepared, dashboard_path, catalog)
    tables = _derived_tables(study, candidates, prepared, model)
    tables.update(
        {
            name: _inherited(archive, parent, name)
            for name in parent["tables"]
            if name not in tables
        }
    )
    audit = read(directory / "private-lexical-audit.json")
    review = {
        "identity": {
            "study_run_id": study["run_id"],
            "semantic_review_sha256": sha256_file(semantic),
        },
        "data_kind": "empirical",
        "status": "technical_local_review",
        "topics": {
            "selected": decision["candidate_id"],
            "technical_semantic_review": judgment,
            "comparison": candidates,
        },
        "preprocessing": {
            "language_buckets": audit["language_buckets"],
            "publication": study["preprocessing"],
        },
        "forecast": read(directory / "forecast-evidence.json"),
        "human_evaluation": "pending",
        "institutional_validation": "pending",
    }
    review["run_id"] = fingerprint(review["identity"])
    review["report_sha256"] = fingerprint(review)
    review_path = directory / "release-review.json"
    save(review_path, review)
    # Historical review remains available through its own release.
    blobs = {
        name: {"layer": spec["layer"], "path": archive.object_path(parent, name)}
        for name, spec in parent["blobs"].items()
        if spec["layer"] == "bronze"
    }
    for name, layer, path in (
        ("study_results", "gold", dashboard_path),
        ("study_topic_models", "models", directory / "models.sqlite"),
        ("study_protocol", "silver", directory / "experiment-protocol.json"),
        ("review_results", "gold", review_path),
        ("review_forecast_models", "models", directory / "forecast-models.json"),
        ("lexical_run_manifest", "silver", directory / "run-manifest.json"),
    ):
        blobs[name] = {"layer": layer, "path": path}
    lineage = {
        **parent["lineage"],
        "study_run_id": study["run_id"],
        "review_run_id": review["run_id"],
        "study_report_sha256": sha256_file(dashboard_path),
        "review_report_sha256": sha256_file(review_path),
        "software_sha256": fingerprint(source_files()),
        "preprocessing": study["preprocessing"]["policy"],
        "scope": "research_authorized_as_declared; isolated local Delta validation",
    }
    release = archive.publish(
        tables,
        blobs,
        lineage,
        expected_parent=parent["release_id"],
        source_hashes={
            str(plan): faa,
            **{str(directory / name): digest for name, digest in artifacts.items()},
        },
    )
    newer = archive.verify(release["release_id"])
    older = archive.verify(parent["release_id"])
    graph, _ = frozen_map(archive, release)
    if (
        graph["denominator"] != len(new_cohort)
        or graph["model_id"] != model["model_id"]
    ):
        raise AnalyticsError(
            "release_map_mismatch", "Published map differs from prepared study"
        )
    result = {
        "status": "passed",
        "new": newer,
        "parent": older,
        "model_id": model["model_id"],
        "topics": len(graph["nodes"]),
        "documents": graph["denominator"],
        "decision": decision["candidate_id"],
        "scope": "isolated local",
    }
    save(directory / "publication-verification.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "experiment", "output", "plan", "semantic-review"):
        parser.add_argument("--" + name, required=True, type=Path)
    a = parser.parse_args()
    print(
        canonical_json(
            publish(a.reference, a.experiment, a.output, a.plan, a.semantic_review)
        )
    )


if __name__ == "__main__":
    main()
