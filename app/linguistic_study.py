"""Run a reproducible, paired lexical experiment on the authorized cohort."""

import argparse
import math
import sqlite3
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from json import loads
from pathlib import Path
from unicodedata import combining, normalize

from app.application.modeling import fit_nmf, infer_nmf
from app.core.provenance import sha256_file, source_files
from app.data.layers import LayerStore
from app.data.models import ModelStore
from app.domain.annual_prediction import annual_rows, explain_prediction, train_ridge
from app.domain.common import AnalyticsError, canonical_json, fingerprint
from app.domain.forecast_evidence import forecast_comparison
from app.domain.forecast_review import compare_annual
from app.domain.linguistic_quality import (
    BLOCK_MARKUP,
    BOILERPLATE,
    LEMMAS,
    MARKERS,
    MARKUP,
    PHRASES,
    POLICY,
    PROPER,
    SHORT_FORMS,
    audit_tokens,
    normalize_model_text,
)
from app.research_execution import forecast_study, prepare, topic_quality, topic_series
from app.schemas.study import StudyProtocol
from app.topic_review import stability

GRID = [("baseline", 8), ("corrected", 8), ("corrected", 10), ("corrected", 12)]
CANDIDATE_GRID = [("corrected", k) for k in (8, 10, 12)] + [("focused", 12)]
SEEDS = (42, 101, 137)
CANONICAL = {
    word: "".join(c for c in normalize("NFKD", lemma) if not combining(c))
    for values in LEMMAS.values()
    for word, lemma in values.items()
    if len({group[word] for group in LEMMAS.values() if word in group}) == 1
}


def save(path, value):
    path.write_text(canonical_json(value), encoding="utf-8")


def assess(model, documents, evaluation):
    quality = topic_quality(model, documents)
    labels = [t["terms"] for t in quality["topics"]]
    redundancies = [
        len(words) - len({CANONICAL.get(w, w) for w in words}) for words in labels
    ]
    assignments = infer_nmf(model, documents)
    sizes = Counter(a["topic_id"] for a in assignments)
    assigned = len(documents) - sizes[None]
    breakdown = defaultdict(Counter)
    for doc, result in zip(documents, assignments, strict=True):
        for category in (
            f"year:{doc['year']}",
            "language_hint:" + doc.get("language_hint", "unavailable"),
        ):
            group = breakdown[category]
            group["documents"] += 1
            group["assigned"] += result["topic_id"] is not None
            weights = sorted(result["weights"], reverse=True)
            group["low_dominance"] += bool(
                sum(weights) and weights[0] / sum(weights) < 0.5
            )
    overlaps = [
        len(set(a) & set(b)) / len(set(a) | set(b))
        for i, a in enumerate(labels)
        for b in labels[i + 1 :]
    ]
    return {
        **quality,
        "common_reference_npmi": common_npmi(labels, evaluation),
        "lexical_redundancy": sum(redundancies),
        "assigned_documents": assigned,
        "coverage": assigned / len(documents),
        "topic_sizes": [sizes[f"topic-{i}"] for i in range(len(labels))],
        "max_top_term_jaccard": max(overlaps, default=0),
        "segments": breakdown,
    }


def common_npmi(labels, evaluation_documents):
    """Measure both variants in the same co-occurrence reference space."""
    from itertools import combinations

    import numpy as np
    from sklearn.feature_extraction.text import CountVectorizer

    groups = [[CANONICAL.get(word, word) for word in group] for group in labels]
    terms = {t: i for i, t in enumerate(sorted({t for g in groups for t in g}))}
    matrix = (
        CountVectorizer(vocabulary=terms, binary=True, strip_accents="unicode")
        .transform([d["text"] for d in evaluation_documents])
        .astype(np.int64)
    )
    score = []
    for group in groups:
        ordered = list(dict.fromkeys(group))
        small = matrix[:, [terms[t] for t in ordered]]
        freq = np.asarray(small.sum(axis=0)).ravel() / matrix.shape[0]
        pairs = (small.T @ small).toarray() / matrix.shape[0]
        for a, b in combinations(range(len(ordered)), 2):
            p = float(pairs[a, b])
            score.append(
                math.log(p / (freq[a] * freq[b])) / -math.log(p)
                if 0 < p < 1
                else (0.0 if p == 1 else -1.0)
            )
    return sum(score) / len(score) if score else 0.0


def prepare_lexical(documents):
    audit = defaultdict(Counter)
    examples = defaultdict(list)
    corrected = []
    for d in documents:
        source = d["text"]
        text, lang = normalize_model_text(source)
        if not text.strip():
            raise AnalyticsError(
                "empty_normalized_text", "Lexical preparation emptied a cohort document"
            )
        raw_terms, tags = audit_tokens(source)
        after_terms, _ = audit_tokens(text)
        counts = audit[lang]
        counts["documents"] += 1
        counts["documents_changed"] += source != text
        counts["documents_with_inf_markup"] += tags > 0
        counts["inf_markup_tags"] += tags
        counts["documents_with_lexical_inf"] += "inf" in raw_terms
        counts["documents_with_tag_and_lexical_inf"] += tags > 0 and "inf" in raw_terms
        for stage, terms in (("before", raw_terms), ("after", after_terms)):
            for term in terms:
                counts[stage + ":" + term] += 1
        for reason in sorted(set(raw_terms) | ({"markup:inf"} if tags else set())):
            if len(examples[reason]) < 6:
                examples[reason].append(
                    {
                        "article_id": d["article_id"],
                        "year": d["year"],
                        "language_hint": lang,
                    }
                )
        corrected.append({**d, "text": text, "language_hint": lang})
    return corrected, {"language_buckets": audit, "private_examples": examples}


def documents_of(documents, low, high):
    return [d for d in documents if low <= d["year"] <= high]


def choice(candidates, max_npmi_loss=0.035, *, allow_equal_redundancy=False):
    baseline = candidates[0]
    good = [
        c
        for c in candidates[1:]
        if c.get("policy") != "published_reference"
        and c["validation"]["coverage"] >= baseline["validation"]["coverage"] - 0.01
        and c["validation"]["common_reference_npmi"]
        >= baseline["validation"]["common_reference_npmi"] - max_npmi_loss
        and (
            c["validation"]["lexical_redundancy"]
            < baseline["validation"]["lexical_redundancy"]
            or (
                allow_equal_redundancy
                and c["validation"]["lexical_redundancy"]
                == baseline["validation"]["lexical_redundancy"]
            )
        )
        and c["seed_stability"] >= 0.65
        and min(c["validation"]["topic_sizes"]) >= 20
    ]
    return max(
        good,
        key=lambda c: (
            round(c["validation"]["common_reference_npmi"], 2),
            c["seed_stability"],
            -c["k"],
        ),
        default=None,
    )


def _fit_group(
    configuration,
    documents,
    protocol,
    options,
    prepared,
    origin,
    software,
    training_reference,
    validation_reference,
):
    policy, k = configuration
    train_end, val_end = protocol.topic_fit_end, protocol.validation_end
    name = f"{policy}_k{k}"
    if policy == "focused":
        from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

        prior = options.get("stop_words")
        vocabulary = ENGLISH_STOP_WORDS if prior == "english" else (prior or ())
        options = {**options, "stop_words": sorted(set(vocabulary) | set(BOILERPLATE))}
    print(canonical_json({"fit": name}), flush=True)
    train = documents_of(documents, protocol.start_year, train_end)
    val = documents_of(documents, train_end + 1, val_end)
    fits = [
        fit_nmf(
            documents,
            [d["document_id"] for d in train],
            workset_id=fingerprint([prepared["workset_id"], policy, POLICY]),
            topics=k,
            seed=seed,
            max_features=protocol.max_features,
            max_iter=500,
            initializer="nndsvda" if seed == SEEDS[0] else "random",
            purpose="research",
            research_protocol={
                "temporal_mode": "publication_year_reconstruction",
                "approval_reference": protocol.approval_reference,
                "fit_end_year": train_end,
                "source_version": origin["source_version"],
            },
            vectorizer_options=options,
            software=software,
        )
        for seed in SEEDS
    ]
    model = fits[0]
    stable = stability(model, fits[1:])
    summary = {
        "candidate_id": name,
        "k": k,
        "policy": policy,
        "model_id": model["model_id"],
        "training": assess(model, train, training_reference),
        "validation": assess(model, val, validation_reference),
        "stability": stable,
        "seeds": list(SEEDS),
        "seed_stability": min(s["mean_matched_cosine"] for s in stable["results"]),
        "fit_warnings": [
            {"seed": seed, "warnings": m["warnings"]}
            for seed, m in zip(SEEDS, fits, strict=True)
        ],
    }

    return model, summary


def fit_candidates(
    variants, protocol, base, prepared, origin, software, out, workers, grid
):
    store = ModelStore(out / "models.sqlite")
    models, candidates = {}, []
    train_end = protocol.topic_fit_end
    reference = variants["corrected"]
    arguments = [
        (
            group,
            variants[group[0]],
            protocol,
            base["configuration"]["vectorizer"],
            prepared,
            origin,
            software,
            documents_of(reference, protocol.start_year, train_end),
            documents_of(reference, train_end + 1, protocol.validation_end),
        )
        for group in grid
    ]

    def collect(result):
        model, candidate = result
        store.save(model)
        models[candidate["candidate_id"]] = model
        candidates.append(candidate)
        save(out / "topic-experiment.json", candidates)

    if workers == 1:
        for args in arguments:
            collect(_fit_group(*args))
    else:
        with ProcessPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(_fit_group, *args) for args in arguments]
            for future in futures:
                collect(future.result())
    return models, candidates


def published_references(archive, parent_id, expected_model, raw, corrected, protocol):
    """Score prior models on stored text and a common token space."""
    current = archive.release(parent_id)
    previous = archive.release(current["parent"])
    cohort = {(d["document_id"], d["article_id"], d["year"]) for d in raw}
    hints = {d["document_id"]: d["language_hint"] for d in corrected}
    references, latest_docs, models = [], [], []
    for release in (current, previous):
        rows = archive.read_table(release, "silver_prepared_documents")
        if {(d["document_id"], d["article_id"], d["year"]) for d in rows} != cohort:
            raise AnalyticsError(
                "cohort_changed", "Historical cohorts are not comparable"
            )
        for row in rows:
            row["language_hint"] = hints[row["document_id"]]
        report = loads(archive.read_blob(release, "study_results"))
        identifier = report["topic_model_id"]
        payload = archive.read_topic_model(release, identifier)
        if fingerprint(payload) != identifier:
            raise AnalyticsError("model_integrity", "Historical model hash differs")
        model = {"model_id": identifier, **payload}
        models.append(model)
        if release["release_id"] == parent_id:
            if model["model_id"] != expected_model:
                raise AnalyticsError(
                    "baseline_model_mismatch", "Published model differs"
                )
            latest_docs = rows
        first = protocol.start_year
        fit, val = protocol.topic_fit_end, protocol.validation_end
        k = len(model["components"])
        references.append(
            {
                "candidate_id": f"published_k{k}",
                "policy": "published_reference",
                "historical_release_id": release["release_id"],
                "k": k,
                "model_id": model["model_id"],
                "training": assess(
                    model,
                    documents_of(rows, first, fit),
                    documents_of(corrected, first, fit),
                ),
                "validation": assess(
                    model,
                    documents_of(rows, fit + 1, val),
                    documents_of(corrected, fit + 1, val),
                ),
            }
        )
    return references, latest_docs, models


def semantic_review(baseline, candidate, docs, corrected, val_start, val_end):
    def groups(model, observations):
        assignments = infer_nmf(model, observations)
        ids = [a["topic_id"] for a in assignments]
        counts = Counter(ids)
        ranked = defaultdict(list)
        for d, a in zip(observations, assignments, strict=True):
            if a["topic_id"] is None:
                continue
            weights = a["weights"]
            ranked[a["topic_id"]].append(
                (max(weights) / sum(weights), d["article_id"], d["year"])
            )
        return ids, counts, ranked

    old_docs, new_docs = (
        documents_of(ds, val_start, val_end) for ds in (docs, corrected)
    )
    old, counts, old_rank = groups(baseline, old_docs)
    new, _, new_rank = groups(candidate, new_docs)
    dominant = max((k for k in counts if k is not None), key=counts.get)
    matrix = Counter(zip(old, new, strict=True))
    largest = Counter({b: n for (a, b), n in matrix.items() if a == dominant})
    examples = {
        tag: {
            topic: {
                "representative": sorted(rows, key=lambda x: (-x[0], x[1]))[:3],
                "low_dominance": sorted(rows, key=lambda x: (x[0], x[1]))[:3],
            }
            for topic, rows in ranked.items()
        }
        for tag, ranked in (("reference", old_rank), ("candidate", new_rank))
    }
    return {
        "scope": "validation cohort only",
        "dominant_reference_topic": dominant,
        "dominant_reference_documents": counts[dominant],
        "dominant_destination_counts": [
            {"topic_id": k, "documents": n} for k, n in largest.most_common()
        ],
        "transitions": [
            {"reference": a, "candidate": b, "documents": n}
            for (a, b), n in matrix.items()
        ],
        "examples_are_private": True,
        "examples": examples,
    }


def forecast_sensitivity(series, protocol, prediction, models):
    import numpy as np

    model = models[-1]
    observed = [
        r
        for points in series.values()
        for r in annual_rows(points)
        if r["observed"] is not None
    ]
    alternative = np.median(
        [r["features"] for r in observed if r["year"] <= protocol.topic_fit_end], axis=0
    ).tolist()
    alternate_model = train_ridge(observed, prediction["selected_alpha"], alternative)
    truncated = train_ridge(
        [r for r in observed if r["year"] < protocol.test_end],
        prediction["selected_alpha"],
        model["background"],
    )
    contrasts = []
    for topic, points in series.items():
        row = annual_rows(points)[-1]
        baseline = explain_prediction(model, row)
        changed = explain_prediction(alternate_model, row)
        stressed = explain_prediction(truncated, row)
        history = [dict(p) for p in points]
        history[-1]["count"] = history[-2]["count"]
        changed_history = explain_prediction(model, annual_rows(history)[-1])
        assert math.isclose(
            baseline["prediction"], changed["prediction"], rel_tol=1e-10
        )

        def delta(result, reference=baseline):
            return sum(
                abs(a - b)
                for a, b in zip(
                    reference["explanation"]["contributions"],
                    result["explanation"]["contributions"],
                    strict=True,
                )
            )

        contrasts.append(
            {
                "topic_id": topic,
                "background_l1": delta(changed),
                "refit_l1": delta(stressed),
                "history_l1": delta(changed_history),
                "history_prediction_delta": changed_history["prediction"]
                - baseline["prediction"],
            }
        )
    return {
        "cases": contrasts,
        "scale": "log1p",
        "design": (
            "fixed late inputs, training median background "
            "and removal of last training year"
        ),
    }


def run(
    corpus,
    baseline_sqlite,
    baseline_release,
    baseline_model_id,
    protocol_path,
    out,
    workers=1,
    reference_archive=None,
    expanded_grid=False,
):
    out = Path(out).resolve()
    if out.is_relative_to(Path(__file__).resolve().parents[1]):
        raise AnalyticsError(
            "unsafe_study_output", "Choose a directory outside the repository"
        )
    protocol = StudyProtocol.model_validate_json(
        Path(protocol_path).read_text(encoding="utf-8")
    )
    out.mkdir(parents=True, exist_ok=False)
    before = sha256_file(Path(corpus))
    baseline_hash = sha256_file(Path(baseline_sqlite))
    base = ModelStore(baseline_sqlite).load(baseline_model_id)
    grid = CANDIDATE_GRID if reference_archive else GRID
    if expanded_grid:
        grid = [("corrected", k) for k in (16, 18, 20)]
    protocol_spec = {
        "study": protocol.model_dump(),
        "grid": grid,
        "seeds": SEEDS,
        "policy": POLICY,
        "lemmas": LEMMAS,
        "markers": {k: sorted(v) for k, v in MARKERS.items()},
        "markup": MARKUP.pattern,
        "protected_names_and_phrases": PROPER.pattern,
        "phrases": PHRASES,
        "short_text_rules": SHORT_FORMS,
        "block_markup": BLOCK_MARKUP.pattern,
        "focused_stop_words": BOILERPLATE,
        "references": (
            "published parent and predecessor"
            if reference_archive
            else "refitted raw baseline"
        ),
        "segment_definition": "year and heuristic language; dominance below 0.5",
        "cohort_required_abstract": True,
        "baseline_release": baseline_release,
        "baseline_model_id": baseline_model_id,
        "decision": (
            "corrected admissible if validation coverage loss <= .01, "
            "common NPMI loss <= .035, matched cosine >= .65 "
            "and >=20 documents per theme. "
            + ("Redundancy no higher. " if expanded_grid else "Redundancy lower. ")
            + "Rank by rounded common NPMI, "
            "stability and smaller k. Do not use diagnosis in selection."
        ),
    }
    save(out / "experiment-protocol.json", protocol_spec)
    raw, origin, prepared = prepare(corpus, protocol, out / "prepared.sqlite")
    corrected, audit = prepare_lexical(raw)
    save(out / "private-lexical-audit.json", audit)
    software = source_files()
    references, baseline_docs, frozen_models = (
        published_references(
            LayerStore(reference_archive),
            baseline_release,
            baseline_model_id,
            raw,
            corrected,
            protocol,
        )
        if reference_archive
        else ([], raw, [])
    )
    models, candidates = fit_candidates(
        {"baseline": raw, "corrected": corrected, "focused": corrected},
        protocol,
        base,
        prepared,
        origin,
        software,
        out,
        workers,
        grid,
    )
    candidates = references + candidates
    store = ModelStore(out / "models.sqlite")
    for frozen in frozen_models:
        store.save(frozen)
    save(out / "topic-experiment.json", candidates)
    selected = choice(candidates, allow_equal_redundancy=expanded_grid)
    if selected is None:
        save(
            out / "decision.json",
            {
                "status": "retain_baseline",
                "reason": "No corrected candidate passed the declared gates",
            },
        )
        return {"status": "retain_baseline", "candidates": len(candidates)}
    model = models[selected["candidate_id"]]
    comparison = semantic_review(
        base,
        model,
        baseline_docs,
        corrected,
        protocol.topic_fit_end + 1,
        protocol.validation_end,
    )
    save(out / "private-topic-review.json", comparison)
    assignments = infer_nmf(model, corrected)
    with closing(sqlite3.connect(out / "prepared.sqlite")) as db, db:
        db.executemany(
            "UPDATE prepared SET text=? WHERE document_id=?",
            [(d["text"], d["document_id"]) for d in corrected],
        )
        db.execute(
            "CREATE TABLE assignments(document_id TEXT PRIMARY KEY,"
            "topic_id TEXT,weights TEXT)"
        )
        db.executemany(
            "INSERT INTO assignments VALUES (?,?,?)",
            [
                (a["document_id"], a["topic_id"], canonical_json(a["weights"]))
                for a in assignments
            ],
        )
    series, reps = topic_series(corrected, assignments, protocol)
    prediction, regressors = forecast_study(series, protocol)
    prediction["global_explanation"][
        "sample"
    ] = "previously observed retrospective diagnostic"
    forecast = forecast_comparison(series, protocol.model_dump(), prediction)
    sensitivity = forecast_sensitivity(series, protocol, prediction, regressors)
    alternatives, _ = compare_annual(series, protocol.model_dump())
    reference_scores = [
        {key: value for key, value in entry.items() if key != "records"}
        for entry in alternatives["candidates"]
        if entry["config"]["kind"] in ("last_value", "mean3", "drift3")
    ]
    if before != sha256_file(Path(corpus)) or baseline_hash != sha256_file(
        Path(baseline_sqlite)
    ):
        raise AnalyticsError("corpus_source_changed", "A source artifact changed")
    identity = {
        "protocol": protocol_spec,
        "corpus": before,
        "software": software,
        "model_id": model["model_id"],
        "versions": model["versions"],
    }
    prepared.update(
        {
            "text_policy": POLICY + " applied after frozen cohort preparation",
            "workset_id": model["workset_id"],
        }
    )
    result = {
        "run_id": fingerprint(identity),
        "identity": identity,
        "status": "empirical_local_candidate",
        "source_articles": origin["articles"],
        "data_kind": "empirical",
        "source_unchanged": True,
        "temporal_mode": "publication_year_reconstruction_not_historical_index_replay",
        "preparation": prepared,
        "protocol": protocol.model_dump(),
        "topic_model_id": model["model_id"],
        "topic_selection": protocol_spec["decision"],
        "preprocessing": {"policy": POLICY},
        "topics": [
            {**t, "representative_article_ids": reps[t["topic_id"]]}
            for t in selected["training"]["topics"]
        ],
        "series": series,
        "prediction": prediction,
        "limitations": [
            "Text modeling uses titles and abstracts.",
            (
                "2019–2021 previously observed exploratory diagnosis, "
                "not a new independent test."
            ),
            (
                "Publication-year reconstruction; historical index coverage "
                "and first-indexed dates unavailable."
            ),
            "Lexical language hints are conservative heuristics, not ground truth.",
            "No prediction intervals, causal or human evaluation claims.",
        ],
    }
    result["report_sha256"] = fingerprint(result)
    save(out / "report.json", result)
    save(out / "forecast-models.json", regressors)
    save(
        out / "forecast-evidence.json",
        {
            "paired": forecast,
            "additional_references": reference_scores,
            "xai_sensitivity": sensitivity,
            "fidelity": prediction["fidelity"],
            "refit_stability": prediction["stability"],
        },
    )
    save(
        out / "decision.json",
        {
            "status": "candidate_pending_semantic_review",
            "candidate_id": selected["candidate_id"],
            "k": selected["k"],
            "model_id": model["model_id"],
            "criteria": protocol_spec["decision"],
        },
    )
    save(
        out / "run-manifest.json",
        {p.name: sha256_file(p) for p in out.iterdir() if p.is_file()},
    )
    return {
        "status": "candidate_pending_semantic_review",
        "candidate": selected["candidate_id"],
        "run_id": result["run_id"],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in (
        "corpus",
        "baseline-sqlite",
        "baseline-release",
        "baseline-model-id",
        "protocol",
        "output",
    ):
        p.add_argument("--" + arg, required=True)
    p.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=1)
    p.add_argument("--reference-archive", type=Path)
    p.add_argument("--expanded-grid", action="store_true")
    a = p.parse_args()
    if a.expanded_grid and not a.reference_archive:
        p.error("--expanded-grid requires --reference-archive")
    print(
        canonical_json(
            run(
                a.corpus,
                a.baseline_sqlite,
                a.baseline_release,
                a.baseline_model_id,
                a.protocol,
                a.output,
                a.workers,
                a.reference_archive,
                a.expanded_grid,
            )
        )
    )


if __name__ == "__main__":
    main()
