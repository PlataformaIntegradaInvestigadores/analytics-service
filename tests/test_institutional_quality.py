"""Context-sensitive normalization and leakage-safe Ridge; no scientific fixtures."""

from copy import deepcopy

import numpy as np
import pytest
from pydantic import ValidationError
from sklearn.linear_model import Ridge

from app.domain.annual_prediction import annual_rows, explain_prediction, train_ridge
from app.domain.institutional_quality import (
    POLICY,
    TOKEN_PATTERN,
    normalize_record,
    vocabulary_audit,
)
from app.research_execution import forecast_study
from app.schemas.study import StudyProtocol


@pytest.mark.parametrize(
    "title,abstract,expected,lang",
    [
        (
            "Students and companies",
            "The cells were from the universities and " "the students have properties",
            ["student and company", "cell"],
            "en",
        ),
        (
            "Estudiantes y empresas",
            "Los estudiantes de las universidades " "que fueron para las empresas",
            ["estudiante", "universidad"],
            "es",
        ),
        ("island islands genes models", "", ["island island genes models"], "unknown"),
        ("NASA AIDS Physics news", "", ["NASA AIDS Physics news"], "unknown"),
        (
            "patients crystals tortoises tortugas cross-sections",
            "",
            ["patient crystal tortoise tortuga cross_section"],
            "unknown",
        ),
        (
            "Machine–learning\u200bmethods",
            "COVID‑19",
            ["machine_learning methods", "covid_19"],
            "unknown",
        ),
        (
            "<p>Machine-learning &amp; neural networks</p>",
            "SARS-CoV-2 COVID-19 Galápagos Islands",
            [
                "machine_learning",
                "neural_network",
                "sars_cov_2",
                "covid_19",
                "galapagos_islands",
            ],
            "unknown",
        ),
    ],
)
def test_record_normalization_is_contextual_and_idempotent(
    title, abstract, expected, lang
):
    original = [title, abstract]
    fields, audit = normalize_record(*original)
    text = " ".join(fields)
    assert all(value in text for value in expected)
    assert audit["language_hint"] == lang
    assert audit["policy"] == POLICY and len(audit["rules_sha256"]) == 64
    assert normalize_record(*fields)[0] == fields
    assert original == [title, abstract]


def test_phrase_tokens_survive_the_actual_vectorizer():
    from sklearn.feature_extraction.text import TfidfVectorizer

    fields, _ = normalize_record("Machine learning", "COVID-19 neural networks")
    analyzer = TfidfVectorizer(token_pattern=TOKEN_PATTERN).build_analyzer()
    assert analyzer(" ".join(fields) + " 2024 100") == [
        "machine_learning",
        "covid_19",
        "neural_network",
    ]
    audit = vocabulary_audit(
        {"vocabulary": {"cells": 0, "cell": 1, "machine_learning": 2, "paper": 3}}
    )
    assert ["cells", "cell"] in audit["remaining_variant_pairs"]
    assert audit["protected_phrase_count"] == 1
    assert audit["generic_terms_remaining"] == ["paper"]


def quality_protocol(**changes):
    return StudyProtocol.model_validate(
        {
            "start_year": 2019,
            "topic_fit_end": 2022,
            "validation_end": 2023,
            "test_end": 2024,
            "min_topic_fit_years": 4,
            "topic_candidates": [4],
            "approval_reference": "Technical fixture",
            "institutional_quality": True,
            "rationale": "Test-only explicit prior exposure and fixed temporal limits",
            "topic_seeds": [42, 101],
            "previously_observed_years": [2023, 2024],
            "ridge_variants": ["unscaled_all", "scaled_all", "scaled_lags"],
            **changes,
        }
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"previously_observed_years": [2023]},
        {"topic_seeds": [101, 137]},
        {"topic_seeds": [42]},
        {"ridge_variants": ["unknown"]},
        {"ridge_variants": ["scaled_all", "scaled_all"]},
    ],
)
def test_quality_protocol_cannot_hide_test_exposure(changes):
    with pytest.raises(ValidationError):
        quality_protocol(**changes)


@pytest.mark.parametrize(
    "standardize,include_mean",
    [(False, True), (True, True), (False, False), (True, False)],
)
def test_ridge_original_coordinates_equal_scaled_fit_and_exact_xai(
    standardize, include_mean
):
    rows = [
        {
            "topic_id": f"topic-{i}",
            **annual_rows(
                [
                    {"year": year, "count": i * 7 + (year - 2018) ** 2}
                    for year in range(2019, 2025)
                ]
            )[0],
        }
        for i in range(4)
    ]
    model = train_ridge(rows, 1, standardize=standardize, include_mean=include_mean)
    x = np.asarray([r["features"][: 4 if include_mean else 3] for r in rows])
    mu = x.mean(0) if standardize else np.zeros(x.shape[1])
    sd = x.std(0) if standardize else np.ones(x.shape[1])
    sd = np.where(sd == 0, 1, sd)
    fitted = Ridge(alpha=1, solver="svd").fit(
        (x - mu) / sd, np.log1p([r["observed"] for r in rows])
    )
    future = dict(rows[0], year=2023, observed_through=2022)
    prediction = explain_prediction(model, future)
    assert prediction["explanation"]["output_value"] == pytest.approx(
        fitted.predict(((x[0] - mu) / sd).reshape(1, -1))[0]
    )
    assert prediction["explanation"]["additivity_residual"] < 1e-12
    if not include_mean:
        assert model["coefficients"][3] == 0
    constant = train_ridge([rows[0]] * 4, 1, standardize=True)
    assert constant["preprocessing"]["scale"] == [1, 1, 1, 1]


def test_diagnostic_year_never_selects_ridge_variant():
    series = {
        f"topic-{i}": [
            {"year": y, "count": (y - 2018) * (i + 2)} for y in range(2019, 2025)
        ]
        for i in range(4)
    }
    changed = deepcopy(series)
    for points in changed.values():
        points[-1]["count"] = 9000
    p = quality_protocol()
    a, models = forecast_study(series, p)
    b, _ = forecast_study(changed, p)
    assert a["validation_candidates"] == b["validation_candidates"]
    assert a["selected_alpha"] == b["selected_alpha"]
    assert a["selected_variant"] == b["selected_variant"]
    assert a["test"] != b["test"]
    assert "previously observed" in a["global_explanation"]["sample"]
    assert all(m["trained_through"] <= 2024 for m in models)


def test_legacy_protocol_dump_keeps_its_identity():
    p = StudyProtocol(approval_reference="Fixture", rationale="Legacy identity fixture")
    assert (
        not {
            "institutional_quality",
            "ridge_variants",
            "topic_seeds",
            "previously_observed_years",
            "min_topic_fit_years",
        }
        & p.model_dump().keys()
    )
