import csv
import json

import pytest

from app.evaluation import summarize
from tools.prepare_user_study import REPOSITORY, prepare


def test_preparation_has_no_fabricated_observations_and_is_not_collection_approval(
    tmp_path,
):
    root = tmp_path / "private-study"
    manifest = prepare(root)
    assert manifest["actual_observations"] == 0
    assert manifest["release_id"] is None
    assert set(manifest["gates"].values()) == {"pending"}
    with (root / "responses.csv").open() as stream:
        assert list(csv.DictReader(stream)) == []
    with pytest.raises(ValueError, match="No actual session"):
        summarize(root / "responses.csv")
    protocol = json.loads((root / "protocol.json").read_text(encoding="utf8"))
    assert len({t["task_id"] for t in protocol["tasks"]}) == 6
    with pytest.raises(FileExistsError):
        prepare(root)


def test_preparation_rejects_public_output_and_invalid_release(tmp_path):
    with pytest.raises(ValueError, match="private output"):
        prepare(REPOSITORY / "responses")
    with pytest.raises(ValueError, match="SHA256"):
        prepare(tmp_path / "private", "not-a-release")
    assert prepare(tmp_path / "private", "a" * 64)["release_id"] == "a" * 64
