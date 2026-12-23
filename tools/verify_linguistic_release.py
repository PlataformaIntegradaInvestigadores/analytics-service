"""Verify the versioned API contract against real, private Delta releases."""

import argparse
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain.common import canonical_json
from app.main import create_app


def verify(archive, previous, current):
    client = TestClient(create_app(Settings(lake_directory=archive)))
    prefix = "/api/v1"
    results = []

    def get(path, status=200, **params):
        response = client.get(prefix + path, params=params)
        assert response.status_code == status, (path, response.status_code)
        return response.json()

    for release in (previous, current):
        report = get("/study", release_id=release)
        m = get("/topic-map", release_id=release)
        assert m["model_id"] == report["topic_model_id"]
        assert m["denominator"] == report["preparation"]["included"]
        topic = max(m["nodes"], key=lambda n: n["count"])["topic_id"]
        filters = {
            "release_id": release,
            "topic_id": topic,
            "start_year": 2018,
            "end_year": 2020,
        }
        terms = get("/topic-map/terms", **filters)
        t = next(x for x in terms["items"] if x["article_count"] > 0)
        docs = get(
            "/topic-map/documents",
            **filters,
            term=t["term"],
            limit=3,
            representative=True,
        )
        assert docs["total"] == t["article_count"]
        assert t["share"] == t["article_count"] / terms["denominator"]
        assert all(2018 <= d["year"] <= 2020 for d in docs["items"])
        assert docs["items"] == sorted(
            docs["items"], key=lambda d: (-d["assignment_share"], d["article_id"])
        )
        next_page = get(
            "/topic-map/documents",
            **filters,
            term=t["term"],
            limit=3,
            offset=3,
            representative=True,
        )
        assert not (
            {x["article_id"] for x in docs["items"]}
            & {x["article_id"] for x in next_page["items"]}
        )
        empty = get(
            "/topic-map/terms",
            release_id=release,
            topic_id=topic,
            start_year=2099,
            end_year=2100,
        )
        assert empty["denominator"] == 0 and all(
            x["share"] == 0 for x in empty["items"]
        )
        get("/topic-map/documents", status=404, **filters, term="no-existe-ese-termino")
        assert (
            report["forecast_comparison"]["diagnostic_scope"]
            == "previously_observed_exploratory"
        )
        results.append(
            {
                "release": release,
                "model_id": m["model_id"],
                "topics": len(m["nodes"]),
                "documents": m["denominator"],
                "term_count_matches_pagination": True,
            }
        )
    get("/topic-map/terms", status=404, release_id="f" * 64, topic_id="topic-0")
    p = TestClient(
        create_app(
            Settings(
                environment="staging",
                lake_directory=archive,
                identity_validation_url="http://identity-service/internal/auth/validate-token/",
                identity_allowed_users=["TesisRead1"],
            )
        )
    )
    assert (
        p.get(
            prefix + "/topic-map/terms",
            params={"release_id": current, "topic_id": "topic-0"},
        ).status_code
        == 401
    )
    return {
        "status": "passed",
        "releases": results,
        "unauthenticated": 401,
        "missing_release": 404,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--previous", required=True)
    parser.add_argument("--current", required=True)
    args = parser.parse_args()
    print(canonical_json(verify(args.archive, args.previous, args.current)))


if __name__ == "__main__":
    main()
