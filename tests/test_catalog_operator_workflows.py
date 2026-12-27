"""Operational boundaries; Docker is replaced, no institutional results invented."""

import json
from types import SimpleNamespace

import pytest

from tests import test_staging_catalog_actions as shared
from tools import staging_catalog_actions as ops

environment = shared.environment


def test_command_errors_do_not_publish_private_output(environment, monkeypatch):
    monkeypatch.setattr(
        ops.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=1,
            stdout="private title",
            stderr="Permission denied /private/token",
        ),
    )
    with pytest.raises(RuntimeError) as error:
        ops.run(["docker", "inspect", "worker"])
    assert "permission_denied" in str(error.value)
    assert "private" not in str(error.value)


def test_inventory_and_progress_report_are_bounded(environment, monkeypatch):
    for i in range(52):
        ops.atomic(ops.state_path(f"run-{i:02d}"), b"{}")
    assert ops.inventory()["truncated"] is True
    assert len(ops.inventory()["runs"]) == 50
    monkeypatch.setattr(ops, "preflight", lambda: {"status": "checked"})
    monkeypatch.setattr(ops, "status", lambda rid: {"run_id": rid})
    folder = ops.DATA / "runs/run-01/study"
    folder.mkdir(parents=True)
    (folder / "progress.json").write_text('{"stage":"fit_real_nmf_20"}')
    assert ops.report("run-01")["study_stage"] == "fit_real_nmf_20"
    (folder / "progress.json").write_text('{"stage":"private corpus"}')
    assert ops.report("run-01")["study_stage"] is None
    (folder / "progress.json").write_text("malformed")
    assert ops.report("run-01")["study_stage"] is None


@pytest.mark.parametrize("running,code", [(True, 0), (False, 0)])
def test_retry_refuses_live_or_successful_runs(environment, monkeypatch, running, code):
    monkeypatch.setattr(
        ops, "status", lambda rid: {"running": running, "exit_code": code}
    )
    with pytest.raises(ValueError, match="unsuccessful"):
        ops.retry("new-run", "old-run")


def test_retry_keeps_previous_run_and_records_parent(environment, monkeypatch):
    ops.atomic(ops.state_path("old-run"), b'{"preserve":"evidence"}')
    monkeypatch.setattr(ops, "status", lambda rid: {"running": False, "exit_code": 1})
    monkeypatch.setattr(ops, "start", lambda rid: {"run_id": rid, "status": "started"})
    assert ops.retry("new-run", "old-run")["retry_of"] == "old-run"
    assert ops.load_state("old-run") == {"preserve": "evidence"}
    assert ops.load_state("new-run")["retry_of"] == "old-run"
    with pytest.raises(ValueError, match="new run"):
        ops.retry("old-run", "old-run")


def test_stop_checks_container_ownership_and_preserves_artifacts(
    environment, monkeypatch
):
    ops.atomic(ops.state_path("run-1"), json.dumps({"container": "a" * 64}).encode())
    metadata = {
        "Name": "/analytics-catalog-run-1",
        "State": {"Running": True},
        "Config": {"Labels": {"com.docker.compose.service": "catalog-job"}},
    }
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return json.dumps([metadata]) if "inspect" in args else ""

    monkeypatch.setattr(ops, "run", run)
    assert ops.stop("run-1")["artifacts_preserved"] is True
    assert calls[-1] == ["docker", "stop", "--time", "30", "a" * 64]
    metadata["Name"] = "/identity-service"
    with pytest.raises(ValueError, match="registered analytics"):
        ops.stop("run-1")


def test_refresh_worker_rejects_active_load(environment, monkeypatch):
    monkeypatch.setattr(ops, "config", lambda **kw: ({}, {"image": "existing"}, "id"))

    def busy():
        raise ValueError("Another analytics catalogue job is still running")

    monkeypatch.setattr(ops, "ensure_idle", busy)
    with pytest.raises(ValueError, match="still running"):
        ops.prepare_worker(refresh=True)
    assert ops.prepare_worker()["status"] == "worker_already_available"


def test_catalog_probe_uses_configured_network_without_storage_mounts(
    environment, monkeypatch
):
    monkeypatch.setattr(
        ops,
        "config",
        lambda: (
            {},
            {
                "analytics_network": "centinela-net",
                "environment": {
                    "ANALYTICS_CATALOG_URL": "http://search-service:8001/articles/"
                },
            },
            "image-id",
        ),
    )
    commands = []

    def run(args, **kwargs):
        commands.append(args)
        return '{"status":"passed","total":10}'

    monkeypatch.setattr(ops, "run", run)
    assert ops.catalog_probe()["catalog_probe"]["total"] == 10
    assert "--read-only" in commands[0]
    assert "-v" not in commands[0]
    assert commands[0][commands[0].index("--network") + 1] == "centinela-net"


@pytest.mark.parametrize("mode", ["ok", "schema", "http", "timeout", "network"])
def test_probe_script_reports_only_aggregates(monkeypatch, mode):
    import httpx

    url = "http://search-service:8001/articles/"

    def handle(request):
        assert request.url.params["page_size"] == "1"
        if mode == "timeout":
            raise httpx.ReadTimeout("private endpoint")
        if mode == "network":
            raise httpx.ConnectError("private endpoint")
        return httpx.Response(
            503 if mode == "http" else 200,
            json=(
                {
                    "total": 1,
                    "next_page": None,
                    "articles": [{"title": "PRIVATE_TITLE"}],
                }
                if mode != "schema"
                else ["PRIVATE_CONTENT"]
            ),
        )

    original = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handle))
    )
    monkeypatch.setenv("ANALYTICS_CATALOG_URL", url)
    output = []
    exec(ops.CATALOG_PROBE, {"print": lambda x: output.append(x)})
    report = json.loads(output[0])
    assert (
        report["status"]
        == {
            "ok": "passed",
            "schema": "schema_error",
            "http": "http_error",
            "timeout": "timeout",
            "network": "network_error",
        }[mode]
    )
    assert "PRIVATE" not in output[0]
    assert url not in output[0]


@pytest.mark.parametrize("cycle", [False, True])
def test_catalog_audit_reports_quality_without_exporting_records(monkeypatch, cycle):
    import httpx

    def handle(request):
        return httpx.Response(
            200,
            json={
                "total": 2,
                "next_page": 1 if cycle else None,
                "articles": [
                    {
                        "scopus_id": "1",
                        "title": "PRIVATE_TITLE",
                        "publication_date": "2020-01-01",
                    },
                    {
                        "scopus_id": "2",
                        "title": "PRIVATE_OTHER",
                        "doi": "invalid",
                        "publication_date": "2021-01-01",
                        "topics": [{}],
                    },
                ],
            },
        )

    original = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handle))
    )
    monkeypatch.setenv("ANALYTICS_CATALOG_URL", "http://search-service:8001/articles/")
    output = []
    exec(ops.CATALOG_AUDIT, {"print": lambda x: output.append(x)})
    report = json.loads(output[0])
    assert report["counts"]["invalid_doi"] == 1
    assert report["counts"]["invalid_topics"] == 1
    assert report["status"] == ("audit_error" if cycle else "completed")
    assert report["count_matches"] is (not cycle)
    assert "PRIVATE" not in output[0]


def test_missing_container_is_not_a_docker_permission_error(environment, monkeypatch):
    monkeypatch.setattr(
        ops.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=1, stdout="", stderr="Error: No such object: " + "a" * 64
        ),
    )
    with pytest.raises(ops.MissingContainer):
        ops.run(["docker", "inspect", "a" * 64])
    monkeypatch.setattr(
        ops.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=1, stdout="", stderr="Permission denied private daemon"
        ),
    )
    with pytest.raises(RuntimeError) as error:
        ops.run(["docker", "inspect", "a" * 64])
    assert not isinstance(error.value, ops.MissingContainer)


def test_removed_job_can_be_reported_and_retried_without_losing_files(
    environment, monkeypatch
):
    ops.atomic(ops.state_path("lost"), json.dumps({"container": "a" * 64}).encode())
    root = ops.DATA / "runs/lost"
    root.mkdir(parents=True)
    (root / "evidence.txt").write_text("preserved")

    def missing(args, **kwargs):
        raise ops.MissingContainer("missing")

    monkeypatch.setattr(ops, "run", missing)
    assert ops.status("lost")["exit_code"] is None
    assert (
        ops.status("lost")["failure_diagnostic"]["failure_code"] == "container_missing"
    )
    ops.ensure_idle()
    monkeypatch.setattr(ops, "start", lambda rid: {"run_id": rid, "status": "started"})
    result = ops.retry("recovery", "lost")
    assert result["previous_exit_code"] is None
    assert (root / "evidence.txt").read_text() == "preserved"
    (root / "completion.json").write_text("{}")
    with pytest.raises(ValueError, match="unsuccessful"):
        ops.retry("other", "lost")


def test_deploy_never_prunes_catalogue_jobs():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github/workflows/ci.yml").read_text()
    assert "--remove-orphans" not in workflow
    assert (
        workflow.count("docker compose up -d --build --no-deps analytics-service") == 2
    )
    source = (root / "tools/staging_catalog_actions.py").read_text()
    assert '"analytics-catalog-jobs"' in source


@pytest.mark.parametrize("registered", ["a" * 64, "legacy-reference", None])
def test_scoped_query_recovers_absent_jobs_without_relying_on_error_text(
    environment, monkeypatch, registered
):
    calls = []

    def docker(args, **kwargs):
        calls.append(args)
        if "inspect" in args:
            raise RuntimeError("Localized or unrecognized Docker response")
        return ""

    monkeypatch.setattr(ops, "run", docker)
    with pytest.raises(ops.MissingContainer):
        ops.inspect_job("old-run", registered)
    assert calls[-1] == [
        "docker",
        "ps",
        "--all",
        "--quiet",
        "--no-trunc",
        "--filter",
        "name=^/analytics-catalog-old-run$",
        "--filter",
        "label=com.docker.compose.service=catalog-job",
    ]
    if registered != "a" * 64:
        assert all("inspect" not in c for c in calls)


@pytest.mark.parametrize("listing", ["existing", "unavailable"])
def test_failed_inspection_cannot_hide_an_existing_or_unobservable_job(
    environment, monkeypatch, listing
):
    def docker(args, **kwargs):
        if "inspect" in args:
            raise RuntimeError("Inspection failed")
        if listing == "unavailable":
            raise RuntimeError("Docker listing unavailable")
        return "a" * 64

    monkeypatch.setattr(ops, "run", docker)
    with pytest.raises(RuntimeError) as error:
        ops.inspect_job("old-run", "a" * 64)
    assert not isinstance(error.value, ops.MissingContainer)


def test_retry_after_unrecognized_inspect_failure_preserves_legacy_state(
    environment, monkeypatch
):
    original = {"container": "a" * 64, "image_id": "sha256:" + "b" * 64}
    ops.atomic(ops.state_path("old-run"), json.dumps(original).encode())

    def docker(args, **kwargs):
        if "inspect" in args:
            raise RuntimeError("Unrecognized response")
        if "ps" in args:
            return ""
        return "c" * 64

    monkeypatch.setattr(ops, "run", docker)
    monkeypatch.setattr(ops, "config", lambda **kw: ({}, {}, "sha256:" + "b" * 64))
    monkeypatch.setattr(
        ops,
        "preflight",
        lambda: {
            "plan_present": True,
            "protocol_present": True,
            "plan_matches": True,
            "protocol_matches": True,
            "worker_read_access": True,
            "worker_write_access": True,
            "free_bytes": 10**10,
            "image_id": "sha256:" + "b" * 64,
        },
    )
    result = ops.retry("new-run", "old-run")
    assert result["status"] == "started"
    assert result["previous_exit_code"] is None
    assert ops.load_state("old-run") == original
    assert ops.load_state("new-run")["retry_of"] == "old-run"
