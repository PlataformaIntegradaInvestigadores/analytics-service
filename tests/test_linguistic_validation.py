"""Validate real fitting and review contracts with test-only documents."""

import json

import pytest

from app import linguistic_release, linguistic_study, study
from app.data.models import ModelStore
from app.domain.common import AnalyticsError
from app.schemas.study import StudyProtocol


def test_candidate_fit_is_persisted_and_scored_without_future_documents(tmp_path):
    documents = []
    for year in (2000, 2009):
        for topic, text in enumerate(
            (
                "island ocean coral coast marine archipelago",
                "forest canopy carbon trees biomass woodland",
            )
        ):
            for i in range(25):
                identifier = f"test-{year}-{topic}-{i}"
                documents.append(
                    {
                        "document_id": identifier,
                        "article_id": identifier,
                        "publication_date": f"{year}-01-01",
                        "year": year,
                        "text": text + (" habitat" if i % 2 else " climate"),
                    }
                )
    protocol = StudyProtocol(
        topic_fit_end=2008,
        validation_end=2010,
        test_end=2012,
        approval_reference="Technical fixture",
        rationale="Test temporal separation and real model persistence",
        max_features=100,
        min_df=1,
    )
    models, candidates = linguistic_study.fit_candidates(
        {"corrected": documents, "focused": documents},
        protocol,
        {"configuration": {"vectorizer": {"min_df": 1, "stop_words": "english"}}},
        {"workset_id": "a" * 64},
        {"source_version": "b" * 64},
        {},
        tmp_path,
        1,
        [("corrected", 2), ("focused", 2)],
    )
    stored = ModelStore(tmp_path / "models.sqlite")
    for candidate in candidates:
        model = models[candidate["candidate_id"]]
        assert stored.load(model["model_id"]) == model
        assert candidate["validation"]["coverage"] == 1
        assert sum(candidate["validation"]["topic_sizes"]) == 50
        assert -1 <= candidate["validation"]["common_reference_npmi"] <= 1
        assert candidate["seed_stability"] >= 0.65
    assert len(json.loads((tmp_path / "topic-experiment.json").read_text())) == 2
    review = linguistic_study.semantic_review(
        models["corrected_k2"], models["focused_k2"], documents, documents, 2009, 2010
    )
    assert sum(row["documents"] for row in review["transitions"]) == 50
    assert review["examples_are_private"] is True
    assert linguistic_study.common_npmi([["missing"]], documents) == 0
    assert linguistic_study.common_npmi([["never", "absent"]], documents) == -1
    assert linguistic_study.common_npmi([["habitat", "habitat"]], documents) == 0


@pytest.mark.parametrize(
    "records",
    [
        ["topic-0"],
        [{"topic_id": "topic-0", "label": "Ocean", "scope": "Marine research"}],
    ],
)
def test_review_catalog_accepts_complete_topic_identity(records):
    result = linguistic_release.reviewed_catalog(
        {"topics_reviewed": records}, {"topics": [{"topic_id": "topic-0"}]}
    )
    assert result == (
        {}
        if isinstance(records[0], str)
        else {"topic-0": {"label": "Ocean", "scope": "Marine research"}}
    )


@pytest.mark.parametrize(
    "records",
    [
        [],
        ["missing"],
        ["topic-0", "topic-0"],
        [{"topic_id": "topic-0", "label": " ", "scope": "Scope"}],
        [{"topic_id": "topic-0", "label": "Ocean", "scope": " "}],
        [{"topic_id": "topic-0", "label": "Ocean", "scope": "Scope"}] * 2,
    ],
)
def test_review_catalog_rejects_incomplete_or_duplicate_labels(records):
    with pytest.raises(AnalyticsError, match="Review every topic"):
        linguistic_release.reviewed_catalog(
            {"topics_reviewed": records}, {"topics": [{"topic_id": "topic-0"}]}
        )


def test_study_cli_reports_invalid_input_without_publishing(tmp_path, capsys):
    output = tmp_path / "output"
    assert (
        study.main(
            [
                "--corpus",
                str(tmp_path / "absent.sqlite"),
                "--output",
                str(output),
                "--protocol",
                str(tmp_path / "absent.json"),
            ]
        )
        == 2
    )
    assert "error" in json.loads(capsys.readouterr().err)
    assert not output.exists()


def test_layer_cli_verifies_a_real_release_and_reports_missing_archive(
    tmp_path, capsys
):
    from app import layer
    from app.data.layers import LayerStore

    store = LayerStore(tmp_path / "lake", create=True, table_format="delta")
    import pyarrow as pa

    release = store.publish(
        {
            "bronze_articles": {
                "layer": "bronze",
                "schema": pa.schema([("article_id", pa.string())]),
                "batches": [[{"article_id": "test-1"}]],
            }
        },
        {},
        {"purpose": "technical test"},
    )
    assert layer.main(["verify", "--store", str(store.root)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["release_id"] == release["release_id"]
    assert result["status"] == "passed"
    assert layer.main(["verify", "--store", str(tmp_path / "missing")]) == 2
    assert json.loads(capsys.readouterr().err)["error"] == "layers_unconfigured"


def test_expanded_lexical_cli_requires_historical_reference(monkeypatch, capsys):
    arguments = ["linguistic-study", "--expanded-grid"]
    for name in (
        "corpus",
        "baseline-sqlite",
        "baseline-release",
        "baseline-model-id",
        "protocol",
        "output",
    ):
        arguments.extend(["--" + name, "unused"])
    monkeypatch.setattr("sys.argv", arguments)
    with pytest.raises(SystemExit) as error:
        linguistic_study.main()
    assert error.value.code == 2
    assert "requires --reference-archive" in capsys.readouterr().err
