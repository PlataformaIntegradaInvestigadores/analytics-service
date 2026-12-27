"""Exercise dispatch operations without touching an institutional server."""

import base64
import gzip
import hashlib
import json
import os
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import staging_catalog_actions as ops


@pytest.fixture
def environment(tmp_path, monkeypatch):
    for field in ("REPO", "CONFIG", "DATA"):
        root = tmp_path / field
        root.mkdir()
        monkeypatch.setattr(ops, field, root)
    (ops.REPO / "configs").mkdir()
    (ops.CONFIG / "catalog-job.env").write_text(
        "CATALOG_APPROVAL_REFERENCE=PENDIENTE_REFERENCIA_JAIRO\nCATALOG_NETWORK=centinela-net\n"
    )
    return tmp_path


@pytest.mark.parametrize("identifier", ["../other", "x/y", "A", "", "a;rm", "x" * 72])
def test_run_ids_cannot_be_commands_or_paths(identifier):
    with pytest.raises(ValueError):
        ops.identifier(identifier)


def test_atomic_update_preserves_identity_and_backups(environment, monkeypatch):
    secret = b"Signed plan fixture"
    digest = hashlib.sha256(secret).hexdigest()
    (ops.REPO / "configs" / "plan-reference.json").write_text(
        json.dumps({"sha256": digest})
    )
    (ops.REPO / "configs" / "protocol.staging-2019-2024.json").write_text(
        '{"start_year":2019}'
    )
    (ops.CONFIG / "plan.pdf").write_bytes(b"previous")
    monkeypatch.setenv("ANALYTICS_FAA_PART_COUNT", "1")
    monkeypatch.setenv(
        "ANALYTICS_FAA_PART_01", base64.b64encode(gzip.compress(secret)).decode()
    )
    assert ops.install()["plan_sha256"] == digest
    assert (ops.CONFIG / "plan.pdf").read_bytes() == secret
    assert list(ops.CONFIG.glob("plan.pdf.bak-*"))[0].read_bytes() == b"previous"
    assert "PENDIENTE" not in (ops.CONFIG / "catalog-job.env").read_text()
    assert (
        "CATALOG_NETWORK=centinela-net" in (ops.CONFIG / "catalog-job.env").read_text()
    )
    (ops.REPO / "configs" / "plan-reference.json").write_text(
        json.dumps({"sha256": "0" * 64})
    )
    with pytest.raises(ValueError, match="reviewed reference"):
        ops.install()


def test_activation_restores_original_environment_on_failure(environment, monkeypatch):
    original = "IDENTITY_SECRET=keep-private\nANALYTICS_LAKE_DIRECTORY=/data/previous\n"
    (ops.REPO / ".env").write_text(original)
    ops.atomic(ops.state_path("run-1"), b"{}")
    monkeypatch.setattr(ops, "verify", lambda run: {"release_id": "release"})
    calls = []

    def recreate():
        calls.append(True)
        if len(calls) == 1:
            raise RuntimeError("unhealthy")

    monkeypatch.setattr(ops, "recreate", recreate)
    with pytest.raises(RuntimeError, match="previous configuration restored"):
        ops.activate("run-1")
    assert (ops.REPO / ".env").read_text() == original
    assert len(calls) == 2
    ops.rollback("run-1")
    assert (ops.REPO / ".env").read_text() == original


def test_configuration_rejects_other_services_and_external_mounts(
    environment, monkeypatch
):
    service = {
        "image": "analytics-catalog-worker:reviewed",
        "volumes": [
            {"target": "/data", "source": str(ops.DATA)},
            {"target": "/config", "source": str(ops.CONFIG)},
        ],
        "command": ["--approval-reference", "Authorized"],
    }

    def run(args, **kwargs):
        return (
            json.dumps({"services": {"catalog-job": service}})
            if "compose" in args
            else json.dumps([{"Id": "sha256:" + "a" * 64}])
        )

    monkeypatch.setattr(ops, "run", run)
    monkeypatch.setattr(ops, "worker_image_id", lambda *a, **kw: "sha256:" + "a" * 64)
    assert ops.config()[2] == "sha256:" + "a" * 64
    service["image"] = "identity-service:latest"
    with pytest.raises(ValueError, match="Only analytics"):
        ops.config()
    service["image"] = "analytics-catalog-worker:reviewed"
    service["volumes"][0]["source"] = str(ops.DATA.parent)
    with pytest.raises(ValueError, match="authorized analytics paths"):
        ops.config()


def test_start_status_verify_and_activate_use_only_analytics_resources(
    environment, monkeypatch
):
    (ops.CONFIG / "plan.pdf").write_bytes(b"fixture")
    (ops.CONFIG / "protocol.json").write_text("{}")
    (ops.REPO / ".env").write_text("ANALYTICS_IDENTITY_ACCESS_POLICY=authenticated\n")
    monkeypatch.setattr(
        ops,
        "preflight",
        lambda: {
            "plan_present": True,
            "plan_matches": True,
            "protocol_matches": True,
            "worker_write_access": True,
            "worker_read_access": True,
            "protocol_present": True,
            "free_bytes": 10**9,
            "image_id": "sha256:" + "a" * 64,
        },
    )
    monkeypatch.setattr(
        ops, "config", lambda: (dict(os.environ), {}, "sha256:" + "a" * 64)
    )
    commands = []

    def run(args, **kwargs):
        commands.append(args)
        if "inspect" in args:
            return json.dumps([{"State": {"Running": False, "ExitCode": 0}}])
        if "compose" in args:
            assert "--no-deps" in args
            return "b" * 64
        return json.dumps({"status": "passed", "release_id": "release"})

    monkeypatch.setattr(ops, "run", run)
    assert ops.start("run-1")["status"] == "started"
    folder = ops.DATA / "runs" / "run-1"
    folder.mkdir(parents=True)
    (folder / "completion.json").write_text("{}")
    assert ops.status("run-1")["exit_code"] == 0
    assert ops.verify("run-1")["release_id"] == "release"
    monkeypatch.setattr(ops, "recreate", lambda: None)
    assert ops.activate("run-1")["status"] == "activated_health_checked"
    backup = ops.load_state("run-1")["environment_backup"]
    assert ops.activate("run-1")["status"] == "already_activated"
    assert ops.load_state("run-1")["environment_backup"] == backup
    current = (ops.REPO / ".env").read_text()
    assert "ANALYTICS_IDENTITY_ACCESS_POLICY=authenticated" in current
    assert "ANALYTICS_LAKE_DIRECTORY=/data/runs/run-1/publication" in current
    assert any("none" in cmd for cmd in commands)
    with pytest.raises(ValueError, match="new run"):
        ops.start("run-1")


def test_dispatch_is_develop_only_and_never_prints_secrets():
    text = (
        Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"
    ).read_text()
    assert (
        "github.ref == 'refs/heads/develop' && github.event_name == 'workflow_dispatch'"
        in text
    )
    assert 'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"' in text
    assert "run: python3 tools/staging_catalog_actions.py" in text
    assert "echo $ANALYTICS_FAA" not in text


def test_preflight_checks_exact_config_and_worker_permissions(environment, monkeypatch):
    content = b"Plan fixture"
    (ops.CONFIG / "plan.pdf").write_bytes(content)
    (ops.CONFIG / "protocol.json").write_text('{"start_year":2019}')
    (ops.REPO / "configs" / "plan-reference.json").write_text(
        json.dumps({"sha256": hashlib.sha256(content).hexdigest()})
    )
    (ops.REPO / "configs" / "protocol.staging-2019-2024.json").write_text(
        '{"start_year":2019}'
    )
    monkeypatch.setattr(
        ops,
        "config",
        lambda **kwargs: (
            {},
            {"image": "analytics-catalog-worker:reviewed"},
            "sha256:" + "a" * 64,
        ),
    )
    monkeypatch.setattr(
        ops, "run", lambda args, **kwargs: json.dumps({"read": True, "write": True})
    )
    result = ops.preflight()
    assert result["plan_matches"] and result["protocol_matches"]
    assert result["worker_read_access"] and result["worker_write_access"]
    (ops.CONFIG / "protocol.json").write_text("{}")
    assert not ops.preflight()["protocol_matches"]
    monkeypatch.setattr(
        ops,
        "config",
        lambda **kwargs: ({}, {"image": "analytics-catalog-worker:missing"}, None),
    )
    monkeypatch.setattr(
        ops,
        "run",
        lambda *args, **kwargs: pytest.fail("No probe can run without a worker image"),
    )
    missing = ops.preflight()
    assert missing["image_present"] is False
    assert missing["worker_read_access"] is None
    assert missing["worker_write_access"] is None


def test_worker_probe_distinguishes_missing_image_and_daemon_error(
    environment, monkeypatch
):
    calls = []

    def result(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(
            returncode=1 if "inspect" in args else 0,
            stdout="",
            stderr="Private daemon details must not be logged",
        )

    monkeypatch.setattr(ops.subprocess, "run", result)
    assert (
        ops.worker_image_id("analytics-catalog-worker:missing", required=False) is None
    )
    with pytest.raises(ValueError, match="image is unavailable"):
        ops.worker_image_id("analytics-catalog-worker:missing")
    assert any("info" in cmd for cmd in calls)
    monkeypatch.setattr(
        ops.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=1, stdout="", stderr="secret"),
    )
    with pytest.raises(RuntimeError, match="Docker daemon is unavailable"):
        ops.worker_image_id("analytics-catalog-worker:missing", required=False)


def test_worker_probe_validates_image_identity(environment, monkeypatch):
    monkeypatch.setattr(
        ops.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=0,
            stdout=json.dumps([{"Id": "sha256:" + "a" * 64}]),
        ),
    )
    assert (
        ops.worker_image_id("analytics-catalog-worker:reviewed") == "sha256:" + "a" * 64
    )
    monkeypatch.setattr(
        ops.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout='[{"Id":"invalid"}]'),
    )
    with pytest.raises(ValueError, match="identity"):
        ops.worker_image_id("analytics-catalog-worker:reviewed")


def test_prepare_worker_builds_only_reviewed_target_and_preserves_config(
    environment, monkeypatch
):
    revision = "a" * 40
    monkeypatch.setenv("GITHUB_SHA", revision)
    monkeypatch.setattr(ops, "config", lambda **kw: ({}, {}, None))
    monkeypatch.setattr(ops, "worker_image_id", lambda *a: "sha256:" + "b" * 64)
    disk = namedtuple("DiskUsage", "total used free")
    monkeypatch.setattr(ops.shutil, "disk_usage", lambda p: disk(10**10, 0, 10**10))
    original = (ops.CONFIG / "catalog-job.env").read_bytes()
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return revision if args[0] == "git" else ""

    monkeypatch.setattr(ops, "run", run)
    assert ops.prepare_worker()["status"] == "worker_prepared"
    command = calls[-1]
    assert command[:5] == [
        "docker",
        "build",
        "--pull=false",
        "--target",
        "catalog-worker",
    ]
    text = (ops.CONFIG / "catalog-job.env").read_text()
    assert "CATALOG_NETWORK=centinela-net" in text
    assert "CATALOG_WORKER_IMAGE=analytics-catalog-worker:" + revision[:12] in text
    assert list(ops.CONFIG.glob("catalog-job.env.bak-*"))[0].read_bytes() == original


def test_prepare_worker_refuses_wrong_revision_low_disk_and_failed_build(
    environment, monkeypatch
):
    monkeypatch.setattr(ops, "config", lambda **kw: ({}, {}, None))
    monkeypatch.setattr(ops, "run", lambda *a, **kw: "a" * 40)
    monkeypatch.setenv("GITHUB_SHA", "b" * 40)
    original = (ops.CONFIG / "catalog-job.env").read_bytes()
    with pytest.raises(ValueError, match="Actions revision"):
        ops.prepare_worker()
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    disk = namedtuple("DiskUsage", "total used free")
    monkeypatch.setattr(ops.shutil, "disk_usage", lambda p: disk(10**10, 0, 1024))
    with pytest.raises(ValueError, match="2 GiB"):
        ops.prepare_worker()
    monkeypatch.setattr(ops.shutil, "disk_usage", lambda p: disk(10**10, 0, 10**10))

    def fail_build(args, **kwargs):
        if args[0] == "git":
            return "a" * 40
        raise RuntimeError("Build failed")

    monkeypatch.setattr(ops, "run", fail_build)
    with pytest.raises(RuntimeError, match="Build failed"):
        ops.prepare_worker()
    assert (ops.CONFIG / "catalog-job.env").read_bytes() == original
    monkeypatch.setattr(
        ops,
        "config",
        lambda **kw: ({}, {"image": "analytics-catalog-worker:old"}, "id"),
    )
    assert ops.prepare_worker()["status"] == "worker_already_available"


def test_failed_job_status_reports_safe_diagnostics_without_raw_logs(
    environment, monkeypatch
):
    container = "c" * 64
    ops.atomic(
        ops.state_path("failed-1"), json.dumps({"container": container}).encode()
    )
    folder = ops.DATA / "runs" / "failed-1"
    folder.mkdir(parents=True)
    (folder / "prepared-source.sqlite").touch()
    monkeypatch.setattr(
        ops,
        "run",
        lambda *a, **kw: json.dumps(
            [{"State": {"Running": False, "ExitCode": 1, "OOMKilled": False}}]
        ),
    )
    commands = []

    def docker(args, **kwargs):
        commands.append(args)
        assert kwargs["timeout"] == 20
        return SimpleNamespace(
            returncode=0,
            stdout="PRIVATE_ARTICLE_TITLE secret-token=keep-private\n",
            stderr=(
                '  File "/app/app/catalog.py", line 204, in ingest\n'
                '    raw = {"abstract": "PRIVATE_ABSTRACT"}\n'
                "app.domain.common.AnalyticsError: "
                "Article failed curation or has no publication date\n"
            ),
        )

    monkeypatch.setattr(ops.subprocess, "run", docker)
    report = ops.status("failed-1")
    diagnostic = report["failure_diagnostic"]
    assert report["completion_present"] is False
    assert diagnostic["failure_code"] == "catalog_curation"
    assert diagnostic["exception_type"] == "AnalyticsError"
    assert diagnostic["application_frames"] == [
        {"file": "app/catalog.py", "line": 204, "function": "ingest"}
    ]
    assert diagnostic["artifacts_present"]["prepared_source"] is True
    assert "PRIVATE" not in json.dumps(report)
    assert "secret-token" not in json.dumps(report)
    assert commands == [["docker", "logs", "--tail", "120", container]]


@pytest.mark.parametrize("mode", ["unknown", "http", "timeout", "denied"])
def test_failure_diagnostic_omits_unknown_messages_and_handles_log_errors(
    environment, monkeypatch, mode
):
    def docker(args, **kwargs):
        if mode == "timeout":
            raise ops.subprocess.TimeoutExpired(args, 20)
        if mode == "denied":
            return SimpleNamespace(returncode=1, stdout="", stderr="private daemon")
        text = (
            "httpx.HTTPStatusError: Server error '503 Service Unavailable' "
            "for url 'http://private-host/?secret=private-token'"
            if mode == "http"
            else "ValueError: private-corpus-contents"
        )
        return SimpleNamespace(returncode=0, stdout="", stderr=text)

    monkeypatch.setattr(ops.subprocess, "run", docker)
    report = ops.failure_diagnostic("a" * 64, "failed-1", {"OOMKilled": True})
    assert report["oom_killed"] is True
    assert report["failure_code"] is None
    assert "private" not in json.dumps(report)
    if mode == "http":
        assert report["http_status"] == 503
    if mode in ("timeout", "denied"):
        assert report["logs_available"] is False
    with pytest.raises(ValueError, match="registered analytics"):
        ops.failure_diagnostic("identity-service", "failed-1", {})
