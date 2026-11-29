"""Replay a committed Centinela study and export aggregate engineering evidence.

Run from the service root with python -m tools.consolidate_research --help.
Inputs stay read-only. Temporary rebuilds contain private research records.
"""

import argparse
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
from threadpoolctl import threadpool_limits

from app.core.provenance import sha256_file, source_files
from app.data.documents import read_database
from app.data.layers import LayerStore
from app.data.research_audit import audit_snapshot
from app.data.research_corpus import ingest_research
from app.domain.common import AnalyticsError, fingerprint
from app.domain.topic_evidence import topic_comparison
from app.forecast_audit import audit as replay_forecast
from app.research_execution import prepare
from app.schemas.study import StudyProtocol
from app.topic_review import clean_markup, stability, summarize_model


def require(test, reason):
    if not test:
        raise ValueError(reason)


def checked_report(store, release, name):
    data = json.loads(store.read_blob(release, name + "_results"))
    require(data.pop("report_sha256") == fingerprint(data), name + " report corrupted")
    require(data["run_id"] == release["lineage"][name + "_run_id"], "Run mismatch")
    return data


def replay_catalog(store, release, study, review, docs):
    protocol = study["protocol"]
    train = sorted(
        (d for d in docs if d["year"] <= protocol["topic_fit_end"]),
        key=lambda d: d["document_id"],
    )
    valid = sorted(
        (
            d
            for d in docs
            if protocol["topic_fit_end"] < d["year"] <= protocol["validation_end"]
        ),
        key=lambda d: d["document_id"],
    )
    fit_ids = {d["document_id"] for d in train}
    cleaned = [
        [{**d, "text": clean_markup(d["text"])} for d in group]
        for group in (train, valid)
    ]
    catalog = json.loads(store.read_blob(release, "review_catalog"))
    entries = {(t["model_id"], t["topic_id"]): t for t in catalog}
    require(len(entries) == len(catalog), "Duplicate catalog identity")
    models = {}
    for name in ("study_topic_models", "review_topic_models"):
        with read_database(store.object_path(release, name)) as db:
            for key, payload in db.execute("SELECT id,payload FROM fitted_models"):
                model = json.loads(payload)
                require(fingerprint(model) == key, "Model content mismatch")
                models[key] = {"model_id": key, **model}
    lda = json.loads(store.read_blob(release, "review_lda_model"))
    require(
        fingerprint({k: v for k, v in lda.items() if k != "model_id"})
        == lda["model_id"],
        "LDA integrity",
    )
    models[lda["model_id"]] = lda
    gold = store.read_table(release, "gold_topic_comparison")
    comparison = topic_comparison(gold, study["topic_model_id"])
    expected = {c["candidate_id"]: c for c in review["topics"]["candidates"]}
    require(
        {c["candidate_id"] for c in gold} == expected.keys(),
        "Incomplete topic comparison",
    )
    require(
        comparison["selected_by_validation"]
        == review["topics"]["selected_for_review_by_validation"],
        "Selection mismatch",
    )
    seen, reviewed, representative_count = set(), [], 0
    for row in gold:
        name, key = row["candidate_id"], row["model_id"]
        model = models[key]
        require(key == expected[name]["model_id"], "Model identity mismatch")
        require(
            set(model["fit_ids"]) == fit_ids and len(model["fit_ids"]) == len(train),
            "Fit membership mismatch",
        )
        training, validation = cleaned if "html_text" in name else (train, valid)
        for group, cohort in (("training", training), ("validation", validation)):
            cached = json.loads(row[group + "_json"])
            require(cached == expected[name][group], "Report differs from gold")
            quality, weights, assigned = summarize_model(model, cohort)
            for measure in (
                "mean_npmi",
                "term_diversity",
                "coverage",
                "low_dominance_fraction",
            ):
                require(
                    math.isclose(quality[measure], cached[measure], abs_tol=1e-9),
                    f"{name} {group} {measure}",
                )
            require(
                quality["topic_sizes"] == cached["topic_sizes"],
                "Topic membership differs",
            )
            if group == "validation":
                continue
            winners = weights.argmax(axis=1)
            for index, topic in enumerate(quality["topics"]):
                identity = (key, topic["topic_id"])
                seen.add(identity)
                entry = entries[identity]
                require(
                    entry["candidate_id"] == name and entry["terms"] == topic["terms"],
                    "Catalog terms mismatch",
                )
                ranking = sorted(
                    (
                        i
                        for i in range(len(cohort))
                        if assigned[i] and winners[i] == index
                    ),
                    key=lambda i: (-weights[i, index], cohort[i]["document_id"]),
                )[:3]
                reps = entry["representatives"]
                require(
                    [cohort[i]["article_id"] for i in ranking]
                    == [r["article_id"] for r in reps],
                    "Representatives mismatch",
                )
                for i, rep in zip(ranking, reps, strict=True):
                    require(
                        rep["year"] == cohort[i]["year"]
                        and rep["excerpt"] == cohort[i]["text"][:400],
                        "Representative text/year mismatch",
                    )
                representative_count += len(reps)
                if key == study["topic_model_id"]:
                    reviewed.append(
                        {
                            "topic_id": topic["topic_id"],
                            "terms_to_review": entry["term_review_flags"],
                            "representatives": len(reps),
                            "human_review_status": entry["human_review_status"],
                        }
                    )
    require(seen == entries.keys(), "Unaccounted catalog entries")
    old_stability = review["topics"]["stability"]["results"]
    reference = models[expected["nmf_html_text_k8"]["model_id"]]
    repeated = stability(reference, [models[r["model_id"]] for r in old_stability])[
        "results"
    ]
    for old, new in zip(old_stability, repeated, strict=True):
        for metric in ("mean_matched_cosine", "mean_top10_jaccard"):
            require(
                math.isclose(old[metric], new[metric], abs_tol=1e-10),
                "Topic stability mismatch",
            )
    return {
        "comparison": comparison,
        "catalog_entries": len(seen),
        "representatives": representative_count,
        "active_catalog": reviewed,
        "stability_reference": "nmf_html_text_k8",
        "stability": repeated,
        "classification": "Supervised metrics require validated article labels.",
    }


def check_series(store, release, study, docs):
    doc_year = {d["document_id"]: d["year"] for d in docs}
    require(len(doc_year) == len(docs), "Duplicate prepared document")
    years = Counter(doc_year.values())
    counts, seen = Counter(), set()
    for a in store.read_table(release, "silver_topic_assignments"):
        doc = a["document_id"]
        require(doc not in seen and doc in doc_year, "Assignment identity mismatch")
        seen.add(doc)
        counts[(doc_year[doc], a["topic_id"])] += 1
    require(seen == doc_year.keys(), "Incomplete assignments")
    keys = set()
    topics = {t["topic_id"] for t in study["topics"]}
    require(all(t is None or t in topics for y, t in counts), "Unknown topic")
    for row in store.read_table(release, "gold_annual_series"):
        year, topic = row["year"], row["topic_id"]
        key = (year, topic)
        require(key not in keys and years[year] > 0, "Repeated or uncovered topic/year")
        require(
            row["count"] == counts[key]
            and row["denominator"] == years[year]
            and row["unassigned_documents"] == counts[(year, None)]
            and math.isclose(row["share"], counts[key] / years[year]),
            "Annual series mismatch",
        )
        keys.add(key)
    require(
        keys == {(y, t) for t in topics for y in years}, "Incomplete topic/year grid"
    )
    p = study["protocol"]
    parts = {}
    for name, start, end in (
        ("fit", p["start_year"], p["topic_fit_end"]),
        ("validation", p["topic_fit_end"] + 1, p["validation_end"]),
        ("observed_diagnostic", p["validation_end"] + 1, p["test_end"]),
    ):
        ids = sorted(k for k, year in doc_year.items() if start <= year <= end)
        parts[name] = {
            "first_year": start,
            "last_year": end,
            "documents": len(ids),
            "membership_sha256": fingerprint(ids),
        }
    require(
        sum(v["documents"] for v in parts.values()) == len(docs),
        "Unpartitioned documents",
    )
    first, last = min(years), max(years)
    changes = [
        {
            "topic_id": t,
            "first_count": counts[first, t],
            "last_count": counts[last, t],
            "share_change_percentage_points": 100
            * (counts[last, t] / years[last] - counts[first, t] / years[first]),
        }
        for t in sorted(topics)
    ]
    return {
        "topic_years": len(keys),
        "partitions": parts,
        "first_year": first,
        "last_year": last,
        "observed_changes": changes,
        "interpretation": "Change in snapshot share; descriptive only.",
    }


def recover_catalog(store, release, sandbox):
    # Rehearse actual writes against an isolated backup of the real release catalog.
    clone = LayerStore(sandbox / "recovery", create=True)
    with (
        read_database(store.catalog) as original,
        closing(sqlite3.connect(clone.catalog)) as backup,
    ):
        original.backup(backup)
    parent = release["release_id"]
    require(clone.release() == release, "Restored catalog differs")
    rows = store.read_table(release, "gold_annual_series")
    table = {
        "gold_annual_series": {
            "layer": "gold",
            "schema": pa.Table.from_pylist(rows).schema,
            "batches": [rows],
        }
    }
    lineage = {"recovery_check_of": parent}
    child = clone.publish(table, {}, lineage, expected_parent=parent)
    require(
        clone.read_table(child, "gold_annual_series") == rows,
        "Recovery readback mismatch",
    )
    require(
        clone.publish(table, {}, lineage, expected_parent=parent) == child,
        "Retry changed release",
    )
    try:
        clone.publish(table, {}, {"stale_parent": parent}, expected_parent=parent)
    except AnalyticsError as err:
        require(err.code == "concurrent_release", "Unexpected transaction failure")
    else:
        raise ValueError("Stale writer unexpectedly committed")
    require(
        clone.release() == child and clone.release(parent) == release,
        "Rollback changed catalog history",
    )
    return {
        "catalog_backup_restored": True,
        "gold_rows_read_back": len(rows),
        "retry_idempotent": True,
        "stale_writer_rejected": True,
        "old_version_readable": True,
        "scope": "isolated local catalog and Gold table",
    }


def consolidate(raw, corpus, study_dir, store_path, plan, sandbox):
    store = LayerStore(store_path)
    release = store.release()
    lineage = release["lineage"]
    study, review = (checked_report(store, release, k) for k in ("study", "review"))
    require(
        review["identity"]["previous_run_id"] == study["run_id"],
        "Study and review differ",
    )
    require(
        sha256_file(corpus) == lineage["source_snapshot_sha256"],
        "Wrong research corpus",
    )
    manifest = store.verify(release["release_id"])
    rebuilt = sandbox / "research.sqlite"
    with read_database(corpus) as db:
        source = json.loads(db.execute("SELECT payload FROM manifest").fetchone()[0])
    ingest_research(raw, rebuilt, approval_reference=source["approval_reference"])
    docs, origin, prep = prepare(
        rebuilt,
        StudyProtocol.model_validate(study["protocol"]),
        sandbox / "prepared.sqlite",
    )
    require(
        origin["source_sha256"] == lineage["source_sha256"], "Source CSV hashes differ"
    )
    require(
        prep["workset_id"] == study["preparation"]["workset_id"]
        and prep["decisions"] == study["preparation"]["decisions"],
        "Preparation changed",
    )
    audit, private = audit_snapshot(rebuilt, study_dir / "prepared.sqlite")
    for field in (
        "source_flags",
        "missing_abstracts_by_flag",
        "relationships",
        "declared_count_disagreements",
        "quarantine_sensitivity",
        "years",
        "missing_abstracts",
    ):
        require(
            audit[field] == review["audit"][field]
            or fingerprint(audit[field]) == fingerprint(review["audit"][field]),
            "Corpus audit differs: " + field,
        )
    require(
        private == json.loads(store.read_blob(release, "review_audit_cases")),
        "DOI case register differs",
    )
    audit.pop("pending_questions", None)
    audit["count_interpretation"] = (
        "Scopus publication totals; CSV relations cover the local subset (Rene Guzman)."
    )
    audit["source_flag_policy"] = (
        "Undocumented flag excluded from eligibility; abstracts checked independently."
    )
    audit["open_provenance"] = [
        "DOI identity/year adjudication",
        "extraction date and coverage",
        "historical flag rule",
    ]
    audit["flag_with_abstract"] = {
        k: n - audit["missing_abstracts_by_flag"].get(k, 0)
        for k, n in audit["source_flags"].items()
    }
    annual = check_series(store, release, study, docs)
    with threadpool_limits(limits=1):
        topics = replay_catalog(store, release, study, review, docs)
        forecast = replay_forecast(store_path, study_dir / "study.sqlite", plan)
    require(
        forecast["release_id"] == release["release_id"], "Forecast release mismatch"
    )
    transactions = recover_catalog(store, release, sandbox)
    require(store.release() == release, "Source head changed during audit")
    return {
        "status": "passed",
        "release_id": release["release_id"],
        "study_run_id": study["run_id"],
        "review_run_id": review["run_id"],
        "current_plan_sha256": sha256_file(plan),
        "release_integrity": manifest,
        "software_sha256": fingerprint(source_files()),
        "audit_script_sha256": sha256_file(Path(__file__)),
        "corpus": audit,
        "preparation": {
            "workset_id": prep["workset_id"],
            "decisions": prep["decisions"],
        },
        "annual": annual,
        "topics": topics,
        "transactions": transactions,
        "forecast": {
            k: forecast[k]
            for k in (
                "comparison",
                "fidelity",
                "stability",
                "local_explanations_replayed",
                "new_independent_holdout",
            )
        },
        "human_evaluation": "pending",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("raw", "corpus", "study-dir", "store", "plan", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="centinela-replay-") as tmp:
        result = consolidate(
            args.raw, args.corpus, args.study_dir, args.store, args.plan, Path(tmp)
        )
    with args.output.open("x", encoding="utf8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
    print("Verified research release", result["release_id"])


if __name__ == "__main__":
    main()
