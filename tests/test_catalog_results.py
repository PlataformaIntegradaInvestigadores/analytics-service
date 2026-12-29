"""Reporting is read-only, bound to the institutional release, and aggregate-only."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app import catalog_results as report
from app.domain.common import AnalyticsError
from tests import test_staging_catalog_actions as shared
from tools import staging_catalog_actions as ops

environment = shared.environment


@pytest.mark.parametrize(
    "error",
    ["release", "source", "study", "series", "received", "prepared"],
)
def test_results_refuse_mismatched_evidence(monkeypatch, error):
    release = {
        "release_id": "a" * 64,
        "lineage": {
            "source": "centinela-platform-api",
            "study_run_id": "study",
            "catalog_received": 1,
            "catalog_rejected": 0,
        },
        "tables": {"silver_articles": {"rows": 1}},
    }
    study = {
        "run_id": "study",
        "series": {},
        "protocol": {},
        "prediction": {},
        "preparation": {"included": 1},
    }
    graph = {"denominator": 1, "nodes": []}
    if error == "release":
        release["release_id"] = "b" * 64
    if error == "source":
        release["lineage"]["source"] = "legacy-export"
    if error == "study":
        study["run_id"] = "other"
    if error == "series":
        study["series"] = {"topic-0": []}
    if error == "received":
        release["lineage"]["catalog_received"] = 2
    if error == "prepared":
        study["preparation"]["included"] = 2
    before = deepcopy((release, study, graph))
    archive = SimpleNamespace(
        release=lambda: release, verify=lambda _: None, read_table=lambda *args: []
    )
    monkeypatch.setattr(report, "LayerStore", lambda _: archive)
    monkeypatch.setattr(report, "frozen_study", lambda *args: study)
    monkeypatch.setattr(report, "frozen_map", lambda *args: (graph, []))
    monkeypatch.setattr(report, "forecast_comparison", lambda *args: {})
    with pytest.raises(AnalyticsError, match="differ|changed|required"):
        report.summarize("unused", "a" * 64)
    assert (release, study, graph) == before


def test_results_cli_prints_the_existing_summary(monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv", ["results", "--lake", "fixture", "--expected-release", "a" * 64]
    )
    monkeypatch.setattr(report, "summarize", lambda *args: {"topics": 20})
    report.main()
    assert json.loads(capsys.readouterr().out) == {"topics": 20}


@pytest.fixture
def result_operation(environment, monkeypatch):
    monkeypatch.setattr(
        ops,
        "status",
        lambda _: {
            "running": False,
            "exit_code": 0,
            "completion_present": True,
        },
    )
    ops.atomic(
        ops.state_path("run-1"),
        json.dumps(
            {
                "image_id": "sha256:" + "a" * 64,
                "activation_status": "active",
            }
        ).encode(),
    )
    (ops.REPO / ".env").write_text(
        "PRIVATE_SECRET=never-export\n"
        "ANALYTICS_LAKE_DIRECTORY=/data/runs/run-1/publication\n"
    )
    folder = ops.DATA / "runs/run-1"
    folder.mkdir(parents=True)
    (folder / "verification.json").write_text(
        json.dumps(
            {
                "status": "passed",
                "release_id": "b" * 64,
            }
        )
    )
    return folder


def test_operator_reads_results_without_network_or_worker_rebuild(
    result_operation, monkeypatch
):
    commands = []

    def run(args):
        commands.append(args)
        return json.dumps({"release_id": "b" * 64, "topics": []})

    monkeypatch.setattr(ops, "run", run)
    before = (ops.REPO / ".env").read_bytes()
    assert ops.study_results("run-1")["release_id"] == "b" * 64
    command = commands[0]
    assert (
        "--read-only" in command and command[command.index("--network") + 1] == "none"
    )
    assert str(ops.DATA) + ":/data:ro" in command
    assert (
        str(ops.REPO / "app/catalog_results.py") + ":/app/app/catalog_results.py:ro"
        in command
    )
    assert "build" not in command and "compose" not in command
    assert "never-export" not in json.dumps(commands)
    assert (ops.REPO / ".env").read_bytes() == before


@pytest.mark.parametrize(
    "error",
    [
        "running",
        "failed",
        "incomplete",
        "inactive",
        "configuration",
        "verification",
        "image",
        "output",
    ],
)
def test_operator_refuses_unverified_or_different_publications(
    result_operation, monkeypatch, error
):
    if error in ("running", "failed", "incomplete"):
        monkeypatch.setattr(
            ops,
            "status",
            lambda _: {
                "running": error == "running",
                "exit_code": int(error == "failed"),
                "completion_present": error != "incomplete",
            },
        )
    if error in ("inactive", "image"):
        state = ops.load_state("run-1")
        state["activation_status" if error == "inactive" else "image_id"] = "invalid"
        ops.atomic(ops.state_path("run-1"), json.dumps(state).encode())
    if error == "configuration":
        (ops.REPO / ".env").write_text("ANALYTICS_LAKE_DIRECTORY=/data/other\n")
    if error == "verification":
        (result_operation / "verification.json").write_text('{"status":"failed"}')

    def run(args):
        assert error == "output"
        return '{"release_id":"other"}'

    monkeypatch.setattr(ops, "run", run)
    with pytest.raises(ValueError):
        ops.study_results("run-1")
