"""A results report is verified before its real frozen series can be reviewed."""

import json

import pytest

from app.domain.common import AnalyticsError, fingerprint
from tests.test_institutional_quality import quality_protocol
from tools import review_institutional_forecast as tool


def report():
    p = quality_protocol()
    content = {
        "release_id": "a" * 64,
        "protocol": p.model_dump(),
        "series": {
            f"topic-{i}": [
                {"year": y, "count": (y - 2018) * (i + 2)} for y in range(2019, 2025)
            ]
            for i in range(4)
        },
    }
    return {**content, "results_sha256": fingerprint(content)}


def test_frozen_series_review_is_aggregate_only_and_exposure_aware():
    source = report()
    result = tool.review(source, quality_protocol().model_dump())
    assert result["topic_count"] == 4
    assert result["selection_years"] == [2023]
    assert result["already_observed_years"] == [2023, 2024]
    assert "fixed old topics/cohort" in result["scope"]
    assert result["max_additivity_residual"] < 1e-12
    assert "article_id" not in json.dumps(result)
    assert fingerprint({k: v for k, v in result.items() if k != "review_sha256"}) == (
        result["review_sha256"]
    )


def test_review_rejects_modified_results_or_different_boundaries():
    source = report()
    source["series"]["topic-0"][0]["count"] += 1
    with pytest.raises(AnalyticsError, match="Verified aggregate"):
        tool.review(source, quality_protocol().model_dump())
    with pytest.raises(AnalyticsError, match="Preserve temporal"):
        tool.review(report(), quality_protocol(start_year=2018).model_dump())


def test_review_cli_refuses_overwrite_and_repository_output(
    tmp_path, monkeypatch, capsys
):
    source, protocol, output = (tmp_path / n for n in ("input", "protocol", "output"))
    source.write_text(json.dumps(report()))
    protocol.write_text(json.dumps(quality_protocol().model_dump()))
    monkeypatch.setattr(
        "sys.argv",
        [
            "review",
            "--results",
            str(source),
            "--protocol",
            str(protocol),
            "--output",
            str(output),
        ],
    )
    tool.main()
    assert json.loads(output.read_text()) == json.loads(capsys.readouterr().out)
    with pytest.raises(FileExistsError):
        tool.main()
    monkeypatch.setattr(
        "sys.argv",
        [
            "review",
            "--results",
            str(source),
            "--protocol",
            str(protocol),
            "--output",
            "must-not-write.json",
        ],
    )
    with pytest.raises(AnalyticsError, match="external"):
        tool.main()
