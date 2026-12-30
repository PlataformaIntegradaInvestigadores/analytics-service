"""One reviewed operator supports preview, acceptance and safe promotion."""

import json

import pytest

from tests import test_catalog_results as result_shared
from tests import test_staging_catalog_actions as shared
from tools import staging_catalog_actions as ops

environment = shared.environment
result_operation = result_shared.result_operation


@pytest.fixture
def quality_operation(environment, monkeypatch):
    image = "sha256:" + "a" * 64
    ops.atomic(ops.state_path("baseline"), b'{"activation_status":"active"}')
    (ops.REPO / ".env").write_text(
        "ANALYTICS_LAKE_DIRECTORY=/data/runs/baseline/publication\n"
    )
    check = {
        "plan_matches": True,
        "protocol_matches": True,
        "worker_write_access": True,
        "worker_read_access": True,
        "free_bytes": 3 * 1024**3,
        "image_id": image,
        "image": "analytics-catalog-worker:" + "b" * 12,
    }
    monkeypatch.setattr(ops, "preflight", lambda: check)
    monkeypatch.setattr(ops, "ensure_idle", lambda: None)
    commands = []

    def run(args):
        commands.append(args)
        return "b" * 40 if args[0] == "git" else "c" * 64

    monkeypatch.setattr(ops, "run", run)
    return check, commands


def test_quality_start_is_offline_with_only_new_output_writable(quality_operation):
    _, commands = quality_operation
    before = (ops.REPO / ".env").read_bytes()
    result = ops.start_quality("candidate", "baseline")
    assert result["purpose"] == "quality_candidate"
    assert result["image_id"] == "sha256:" + "a" * 64
    command = commands[-1]
    assert command[command.index("--network") + 1] == "none"
    assert "--read-only" in command
    assert str(ops.DATA) + ":/data:ro" in command
    assert str(ops.CONFIG) + ":/config:ro" in command
    assert str(ops.DATA / "runs/candidate") + ":/work" in command
    assert ops.load_state("candidate")["baseline_run_id"] == "baseline"
    assert (ops.REPO / ".env").read_bytes() == before
    assert "search-service" not in " ".join(command)


@pytest.mark.parametrize(
    "error",
    ["inactive", "config", "disk", "image", "occupied", "state", "preflight", "busy"],
)
def test_quality_start_guards(quality_operation, monkeypatch, error):
    check, _ = quality_operation
    if error == "inactive":
        ops.atomic(ops.state_path("baseline"), b"{}")
    if error == "config":
        (ops.REPO / ".env").write_text("ANALYTICS_LAKE_DIRECTORY=/other\n")
    if error == "disk":
        check["free_bytes"] = 0
    if error == "image":
        check["image"] = "analytics-catalog-worker:old"
    if error == "occupied":
        (ops.DATA / "runs/candidate").mkdir(parents=True)
    if error == "state":
        ops.atomic(ops.state_path("candidate"), b"{}")
    if error == "preflight":
        check["plan_matches"] = False
    if error == "busy":

        def busy():
            raise ValueError("Busy")

        monkeypatch.setattr(ops, "ensure_idle", busy)
    with pytest.raises(ValueError):
        ops.start_quality("candidate", "baseline")


def test_candidate_preview_does_not_need_activation(result_operation, monkeypatch):
    state = ops.load_state("run-1")
    state.update(purpose="quality_candidate", activation_status="not_active")
    ops.atomic(ops.state_path("run-1"), json.dumps(state).encode())
    monkeypatch.setattr(ops, "run", lambda _: json.dumps({"release_id": "b" * 64}))
    assert ops.study_results("run-1", require_active=False)["release_id"] == "b" * 64
    state["purpose"] = "other"
    ops.atomic(ops.state_path("run-1"), json.dumps(state).encode())
    with pytest.raises(ValueError, match="registered quality"):
        ops.study_results("run-1", require_active=False)


def test_acceptance_is_bound_to_release_and_required_for_activation(
    quality_operation, monkeypatch
):
    ops.atomic(ops.state_path("candidate"), b'{"purpose":"quality_candidate"}')
    (ops.DATA / "runs/candidate").mkdir(parents=True)
    monkeypatch.setattr(ops, "verify", lambda _: {"release_id": "d" * 64})
    with pytest.raises(ValueError, match="Scientific acceptance"):
        ops.activate("candidate")
    monkeypatch.setenv("CATALOG_REVIEW_REFERENCE", "https://example.org/review/1")
    monkeypatch.setenv("CATALOG_REVIEWER", "authorized-user")
    assert ops.accept_quality("candidate")["status"].endswith("not_activated")
    receipt = json.loads(
        (ops.DATA / "runs/candidate/scientific-review.json").read_text()
    )
    assert receipt["release_id"] == "d" * 64
    assert receipt["reviewer"] == "authorized-user"
    monkeypatch.setattr(ops, "recreate", lambda: None)
    assert ops.activate("candidate")["status"] == "activated_health_checked"


@pytest.mark.parametrize("error", ["purpose", "reviewer", "reference"])
def test_acceptance_rejects_unattributed_reviews(quality_operation, monkeypatch, error):
    ops.atomic(
        ops.state_path("candidate"),
        json.dumps(
            {"purpose": "other" if error == "purpose" else "quality_candidate"}
        ).encode(),
    )
    monkeypatch.setenv("CATALOG_REVIEWER", "" if error == "reviewer" else "user")
    monkeypatch.setenv(
        "CATALOG_REVIEW_REFERENCE", "" if error == "reference" else "Review-1"
    )
    with pytest.raises(ValueError):
        ops.accept_quality("candidate")


def test_comparison_returns_only_bound_aggregates(quality_operation, monkeypatch):
    # The operator reads the receipt, not arbitrary scientific source files.
    ops.atomic(ops.state_path("candidate"), b'{"purpose":"quality_candidate"}')
    folder = ops.DATA / "runs/candidate"
    folder.mkdir(parents=True)
    monkeypatch.setattr(ops, "verify", lambda _: {"release_id": "d" * 64})
    comparison = dict.fromkeys(
        (
            "baseline_release_id",
            "candidate_release_id",
            "catalog_release_id",
            "source_version_preserved",
            "baseline_unchanged",
            "cohort",
            "topic_transitions",
            "baseline_topic_count",
            "candidate_topic_count",
            "forecast_mae_cross_release_comparable",
            "interpretation",
            "observed_evaluation_years",
            "scientific_review_required",
        ),
        None,
    )
    comparison.update(candidate_release_id="d" * 64, private_article="Do not export")
    receipt = folder / "completion.json"
    receipt.write_text(json.dumps({"comparison": comparison}))
    assert "private_article" not in ops.candidate_comparison("candidate")
    comparison["candidate_release_id"] = "different"
    receipt.write_text(json.dumps({"comparison": comparison}))
    with pytest.raises(ValueError, match="differs"):
        ops.candidate_comparison("candidate")


@pytest.mark.parametrize(
    "action",
    [
        "candidate-start",
        "candidate-results",
        "candidate-comparison",
        "candidate-accept",
    ],
)
def test_workflow_dispatch_routes_candidate_operations(
    quality_operation, monkeypatch, capsys, action
):
    calls = []

    def operation(*args, **kwargs):
        calls.append((args, kwargs))
        return {"action": action}

    functions = {
        "candidate-start": "start_quality",
        "candidate-results": "study_results",
        "candidate-comparison": "candidate_comparison",
        "candidate-accept": "accept_quality",
    }
    monkeypatch.setattr(ops, functions[action], operation)
    monkeypatch.setenv("CATALOG_ACTION", action)
    monkeypatch.setenv("CATALOG_RUN_ID", "candidate")
    monkeypatch.setenv("CATALOG_PREVIOUS_RUN_ID", "baseline")
    ops.main()
    assert json.loads(capsys.readouterr().out) == {"action": action}
    assert calls[0][0][0] == "candidate"
    if action == "candidate-start":
        assert calls[0][0][1] == "baseline"
    if action == "candidate-results":
        assert calls[0][1] == {"require_active": False}
