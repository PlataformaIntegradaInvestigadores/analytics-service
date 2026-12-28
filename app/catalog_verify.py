"""Offline acceptance checks for a completed catalogue publication."""

import argparse
import json

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.data.layers import LayerStore
from app.domain.common import canonical_json
from app.main import create_app


def verify(root):
    archive = LayerStore(root)
    release = archive.release()
    result = archive.verify(release["release_id"])
    accepted = release["tables"]["silver_articles"]["rows"]
    rejected = release["tables"].get("silver_catalog_rejections", {}).get("rows", 0)
    received = release["lineage"].get("catalog_received", accepted)
    assert accepted + rejected == received
    with TestClient(
        create_app(Settings(lake_directory=root, corpus_read_backend="delta"))
    ) as client:
        for path in (
            "/api/v1/study",
            "/api/v1/topic-map",
            "/api/v1/corpus/summary",
            "/api/v1/models",
        ):
            response = client.get(path)
            response.raise_for_status()
        graph = client.get("/api/v1/topic-map").json()
        study = client.get("/api/v1/study").json()
        assert graph["model_id"] == study["topic_model_id"]
        assert (
            sum(node["count"] for node in graph["nodes"]) + graph["unassigned"]
            == graph["denominator"]
        )
        for node in graph["nodes"]:
            params = {"topic_id": node["topic_id"], "release_id": release["release_id"]}
            docs = client.get("/api/v1/topic-map/documents", params=params)
            docs.raise_for_status()
            assert docs.json()["total"] == node["count"]
    return {
        "status": "passed",
        "release_id": result["release_id"],
        "catalog_release_id": release["lineage"]["catalog_release_id"],
        "source_articles": release["tables"]["silver_articles"]["rows"],
        "catalog_received": received,
        "catalog_rejected": rejected,
        "catalog_profile": release["lineage"].get("catalog_profile", {}),
        "prepared_documents": graph["denominator"],
        "topics": len(graph["nodes"]),
        "scope": "offline publication and API contracts; staging login not checked",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lake", required=True)
    parser.add_argument("--output")
    args = parser.parse_args()
    result = verify(args.lake)
    if args.output:
        from pathlib import Path

        with Path(args.output).open("x", encoding="utf8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
    print(canonical_json(result))


if __name__ == "__main__":
    main()
