"""Restricted manual operations for the reviewed analytics staging deployment."""

import base64
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path("/opt/centinela/analytics-service")
CONFIG = Path("/opt/centinela/analytics-config")
DATA = Path("/opt/centinela/analytics-data")


def run(args, *, env=None):
    result = subprocess.run(
        args, cwd=REPO, env=env, capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise RuntimeError(
            f"Operation failed: {args[0]} (exit {result.returncode}); "
            "configuration contents omitted"
        )
    return result.stdout.strip()


def identifier(value):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,70}", value):
        raise ValueError("Use a bounded lowercase run identifier")
    return value


def contained(root, name):
    path = root / name
    if os.path.commonpath([str(path.resolve()), str(root.resolve())]) != str(
        root.resolve()
    ):
        raise ValueError("Path leaves analytics storage")
    return path


def atomic(path, content, mode=0o644):
    path = Path(path)
    descriptor, filename = tempfile.mkstemp(dir=path.parent, prefix=".analytics-")
    temporary = Path(filename)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(mode)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def worker_image_id(image, *, required=True):
    """Distinguish an absent worker from an unavailable Docker daemon privately."""
    result = subprocess.run(
        ["docker", "image", "inspect", image],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        daemon = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        if daemon.returncode:
            raise RuntimeError("Docker daemon is unavailable to the staging runner")
        if required:
            raise ValueError(
                "Configured analytics worker image is unavailable: " + image
            )
        return None
    image_id = json.loads(result.stdout)[0]["Id"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        raise ValueError("Invalid worker image identity")
    return image_id


def config(*, require_image=True):
    path = contained(CONFIG, "catalog-job.env")
    if not path.is_file():
        raise ValueError("Missing analytics-config/catalog-job.env")
    environment = dict(os.environ)
    # Configuration is captured privately, never sent to Actions logs or artifacts.
    payload = json.loads(
        run(
            [
                "docker",
                "compose",
                "--env-file",
                str(path),
                "-f",
                str(REPO / "compose.catalog-job.yml"),
                "config",
                "--format",
                "json",
            ],
            env=environment,
        )
    )
    service = payload["services"]["catalog-job"]
    image = service["image"]
    if not re.fullmatch(r"analytics-catalog-worker:[A-Za-z0-9_.-]+", image):
        raise ValueError("Only analytics-catalog-worker images are allowed")
    volumes = {v["target"]: Path(v["source"]).resolve() for v in service["volumes"]}
    if (
        volumes.get("/data") != DATA.resolve()
        or volumes.get("/config") != CONFIG.resolve()
    ):
        raise ValueError("Job volumes must use the authorized analytics paths")
    command = service["command"]
    approval = command[command.index("--approval-reference") + 1]
    if not approval.strip() or "PENDIENTE" in approval or "REPLACE" in approval:
        raise ValueError("Replace the pending authorization reference")
    return environment, service, worker_image_id(image, required=require_image)


def prepare_worker():
    """Build only the catalogue target at the deployed reviewed revision."""
    _, service, current = config(require_image=False)
    if current:
        return {"status": "worker_already_available", "image": service["image"]}
    revision = run(["git", "rev-parse", "HEAD"])
    if not re.fullmatch(r"[a-f0-9]{40}", revision) or revision != os.environ.get(
        "GITHUB_SHA"
    ):
        raise ValueError("Worker preparation requires the deployed Actions revision")
    if shutil.disk_usage(DATA).free < 2 * 1024**3:
        raise ValueError(
            "Worker build requires at least 2 GiB free; no cleanup performed"
        )
    image = "analytics-catalog-worker:" + revision[:12]
    run(
        [
            "docker",
            "build",
            "--pull=false",
            "--target",
            "catalog-worker",
            "--label",
            "org.opencontainers.image.revision=" + revision,
            "-t",
            image,
            ".",
        ]
    )
    image_id = worker_image_id(image)
    path = contained(CONFIG, "catalog-job.env")
    original = path.read_text()
    lines = [
        line
        for line in original.splitlines()
        if not re.match(r"^\s*CATALOG_WORKER_IMAGE\s*=", line)
    ]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, CONFIG / f"catalog-job.env.bak-{stamp}")
    atomic(
        path,
        ("\n".join(lines + ["CATALOG_WORKER_IMAGE=" + image]) + "\n").encode(),
        stat.S_IMODE(path.stat().st_mode),
    )
    return {"status": "worker_prepared", "image": image, "image_id": image_id}


def install():
    reference = json.loads((REPO / "configs" / "plan-reference.json").read_text())
    count = int(os.environ.get("ANALYTICS_FAA_PART_COUNT", "0"))
    if not 1 <= count <= 9:
        raise ValueError("FAA encrypted repository secrets have not been provisioned")
    encoded = "".join(
        os.environ.get(f"ANALYTICS_FAA_PART_{i:02d}", "") for i in range(1, count + 1)
    )
    with gzip.GzipFile(
        fileobj=io.BytesIO(base64.b64decode(encoded, validate=True))
    ) as stream:
        plan = stream.read(2_000_001)
    if len(plan) > 2_000_000 or hashlib.sha256(plan).hexdigest() != reference["sha256"]:
        raise ValueError("FAA does not match the reviewed reference")
    protocol = (REPO / "configs" / "protocol.staging-2019-2024.json").read_bytes()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    for name, content in (("plan.pdf", plan), ("protocol.json", protocol)):
        path = contained(CONFIG, name)
        if path.exists():
            shutil.copy2(path, CONFIG / f"{name}.bak-{stamp}")
        atomic(path, content)
    # Change only the declared placeholder, keeping all network and image values.
    path = contained(CONFIG, "catalog-job.env")
    text = path.read_text()
    placeholder = "CATALOG_APPROVAL_REFERENCE=PENDIENTE_REFERENCIA_JAIRO"
    if placeholder in text:
        shutil.copy2(path, CONFIG / f"catalog-job.env.bak-{stamp}")
        replacement = (
            'CATALOG_APPROVAL_REFERENCE="Autorizacion de Danny Cabrera '
            'para consulta del catalogo interno y primera carga institucional"'
        )
        atomic(
            path,
            text.replace(placeholder, replacement).encode(),
            stat.S_IMODE(path.stat().st_mode),
        )
    return {"status": "configuration_installed", "plan_sha256": reference["sha256"]}


def preflight():
    for path in (CONFIG, DATA, REPO):
        if not path.is_dir() or path.is_symlink():
            raise ValueError(
                "Authorized analytics directories must exist without symlinks"
            )
    _, service, image_id = config(require_image=False)
    reference = json.loads((REPO / "configs" / "plan-reference.json").read_text())
    plan = contained(CONFIG, "plan.pdf")
    protocol = contained(CONFIG, "protocol.json")
    plan_matches = (
        plan.is_file()
        and hashlib.sha256(plan.read_bytes()).hexdigest() == reference["sha256"]
    )
    try:
        protocol_matches = json.loads(protocol.read_text()) == json.loads(
            (REPO / "configs" / "protocol.staging-2019-2024.json").read_text()
        )
    except (OSError, ValueError):
        protocol_matches = False
    probe = {"read": None, "write": None}
    if image_id:
        probe = json.loads(
            run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--entrypoint",
                    "python",
                    "-v",
                    str(CONFIG) + ":/config:ro",
                    "-v",
                    str(DATA) + ":/data",
                    image_id,
                    "-c",
                    "import os,json; print(json.dumps({"
                    '"write":os.access("/data",os.W_OK),'
                    '"read":all(os.access("/config/"+f,os.R_OK) '
                    'for f in ("plan.pdf","protocol.json"))}))',
                ]
            )
        )
    return {
        "status": "checked",
        "plan_matches": plan_matches,
        "protocol_matches": protocol_matches,
        "worker_write_access": probe["write"],
        "worker_read_access": probe["read"],
        "free_bytes": shutil.disk_usage(DATA).free,
        "config_writable": os.access(CONFIG, os.W_OK),
        "data_writable": os.access(DATA, os.W_OK),
        "plan_present": (CONFIG / "plan.pdf").is_file(),
        "protocol_present": (CONFIG / "protocol.json").is_file(),
        "image": service["image"],
        "image_present": image_id is not None,
        "image_id": image_id,
    }


def state_path(run_id):
    folder = contained(CONFIG, "actions-state")
    folder.mkdir(exist_ok=True)
    return contained(folder, identifier(run_id) + ".json")


def load_state(run_id):
    return json.loads(state_path(run_id).read_text())


def start(run_id):
    check = preflight()
    if not check["plan_present"] or not check["protocol_present"]:
        raise ValueError("Run install-config before starting the job")
    if not all(
        check.get(key)
        for key in (
            "plan_matches",
            "protocol_matches",
            "worker_write_access",
            "worker_read_access",
        )
    ):
        raise ValueError("Configuration identity or worker permissions need correction")
    if check["free_bytes"] < 512 * 1024 * 1024:
        raise ValueError("Less than the operational reserve of 512 MiB is free")
    if contained(DATA, "runs/" + run_id).exists() or state_path(run_id).exists():
        raise ValueError("Use a new run identifier; existing runs are preserved")
    for path in state_path(run_id).parent.glob("*.json"):
        prior = json.loads(path.read_text())
        if prior.get("container"):
            metadata = json.loads(run(["docker", "inspect", prior["container"]]))[0]
            if metadata["State"]["Running"]:
                raise ValueError("Another analytics catalogue job is still running")
    environment, _, _ = config()
    environment["CATALOG_RUN_ID"] = run_id
    container = run(
        [
            "docker",
            "compose",
            "--env-file",
            str(CONFIG / "catalog-job.env"),
            "-f",
            str(REPO / "compose.catalog-job.yml"),
            "run",
            "-d",
            "--no-deps",
            "--pull",
            "never",
            "--name",
            "analytics-catalog-" + run_id,
            "catalog-job",
        ],
        env=environment,
    )
    if not re.fullmatch(r"[a-f0-9]{64}", container):
        raise ValueError("Unexpected container identifier")
    result = {
        "run_id": run_id,
        "container": container,
        "image_id": check["image_id"],
        "status": "started",
    }
    atomic(state_path(run_id), json.dumps(result).encode())
    return result


SAFE_FAILURE_MESSAGES = {
    "Catalogue request failed": "catalog_unavailable",
    "Expected total and an article list": "catalog_schema",
    "Invalid catalogue page": "catalog_schema",
    "Catalogue count changed during the load": "catalog_changed",
    "Received count differs from catalogue total": "catalog_count",
    "Unexpected pagination URL": "catalog_pagination",
    "Invalid or cyclic pagination": "catalog_pagination",
    "Empty nonterminal page": "catalog_pagination",
    "Article needs a nonempty Scopus identifier": "catalog_identifier",
    "Repeated article has different content": "catalog_conflict",
    "Article failed curation or has no publication date": "catalog_curation",
    "Expected topic names": "catalog_topics_schema",
    "Expected affiliation names": "catalog_affiliations_schema",
}


def failure_diagnostic(container, run_id, state):
    """Summarize only known errors and source locations, never raw worker logs."""
    if not re.fullmatch(r"[a-f0-9]{64}", container):
        raise ValueError("Invalid registered analytics container identifier")
    summary = {
        "logs_available": False,
        "oom_killed": bool(state.get("OOMKilled", False)),
        "exception_type": None,
        "failure_code": None,
        "application_frames": [],
    }
    try:
        output = subprocess.run(
            ["docker", "logs", "--tail", "120", container],
            cwd=REPO,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        output = None
    summary["logs_available"] = output is not None and output.returncode == 0
    if summary["logs_available"]:
        text = output.stdout[-131072:] + "\n" + output.stderr[-131072:]
        frames = re.findall(
            r'File "/app/(app/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py)", '
            r"line ([0-9]+), in ([A-Za-z_][A-Za-z0-9_]*)",
            text,
        )
        summary["application_frames"] = [
            {"file": file, "line": int(line), "function": function}
            for file, line, function in frames[-8:]
        ]
        for line in text.splitlines():
            match = re.fullmatch(
                r"(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w*(?:Error|Exception)): (.*)",
                line,
            )
            if match:
                name, message = match.groups()
                summary["exception_type"] = name if len(name) <= 80 else "UnknownError"
                summary["failure_code"] = SAFE_FAILURE_MESSAGES.get(message)
        http = re.search(
            r"HTTPStatusError: (?:Client|Server) error '([45][0-9]{2})", text
        )
        if http:
            summary["http_status"] = int(http.group(1))
    files = {
        "prepared_source": "prepared-source.sqlite",
        "study_prepared": "study/prepared.sqlite",
        "study_report": "study/report.json",
        "publication_catalog": "publication/catalog.sqlite",
    }
    root = contained(DATA, "runs/" + identifier(run_id))
    summary["artifacts_present"] = {
        key: contained(root, name).is_file() for key, name in files.items()
    }
    return summary


def status(run_id):
    data = load_state(run_id)
    result = json.loads(run(["docker", "inspect", data["container"]]))[0]["State"]
    report = {
        "run_id": run_id,
        "running": result["Running"],
        "exit_code": result["ExitCode"],
        "completion_present": contained(
            DATA / "runs", run_id + "/completion.json"
        ).is_file(),
    }
    if not result["Running"] and result["ExitCode"] != 0:
        report["failure_diagnostic"] = failure_diagnostic(
            data["container"], run_id, result
        )
    return report


def verify(run_id):
    current = status(run_id)
    if (
        current["running"]
        or current["exit_code"] != 0
        or not current["completion_present"]
    ):
        raise ValueError("Job must finish successfully and provide completion.json")
    data = load_state(run_id)
    output = run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "python",
            "-v",
            str(DATA) + ":/data:ro",
            data["image_id"],
            "-m",
            "app.catalog_verify",
            "--lake",
            "/data/runs/" + run_id + "/publication",
        ]
    )
    report = json.loads(output)
    if report["status"] != "passed":
        raise ValueError("Publication verification failed")
    atomic(
        contained(DATA, "runs/" + run_id + "/verification.json"),
        json.dumps(report).encode(),
    )
    return report


def update_environment(text, directory):
    values = {
        "ANALYTICS_CORPUS_READ_BACKEND": "delta",
        "ANALYTICS_LAKE_DIRECTORY": directory,
    }
    lines = [
        line
        for line in text.splitlines()
        if not any(re.match(r"^\s*" + key + r"\s*=", line) for key in values)
    ]
    return "\n".join(lines + [f"{key}={value}" for key, value in values.items()]) + "\n"


def recreate():
    run(
        [
            "docker",
            "compose",
            "up",
            "-d",
            "--no-deps",
            "--force-recreate",
            "analytics-service",
        ]
    )
    container = run(["docker", "compose", "ps", "-q", "analytics-service"])
    for _ in range(30):
        health = (
            json.loads(run(["docker", "inspect", container]))[0]["State"]
            .get("Health", {})
            .get("Status")
        )
        if health == "healthy":
            return
        time.sleep(3)
    raise RuntimeError("Analytics health did not become healthy")


def activate(run_id):
    report = verify(run_id)
    path = contained(REPO, ".env")
    original = path.read_bytes()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup = REPO / (".env.bak-" + stamp)
    shutil.copy2(path, backup)
    data = load_state(run_id)
    data["environment_backup"] = backup.name
    atomic(state_path(run_id), json.dumps(data).encode())
    atomic(
        path,
        update_environment(
            original.decode(), "/data/runs/" + run_id + "/publication"
        ).encode(),
        stat.S_IMODE(path.stat().st_mode),
    )
    try:
        recreate()
    except Exception:
        atomic(path, original, stat.S_IMODE(backup.stat().st_mode))
        recreate()
        raise RuntimeError(
            "Activation failed; previous configuration restored"
        ) from None
    return {
        "status": "activated_health_checked",
        "release_id": report["release_id"],
        "login_validation": "pending",
    }


def rollback(run_id):
    data = load_state(run_id)
    name = data["environment_backup"]
    if not re.fullmatch(r"\.env\.bak-[0-9]{8}-[0-9]{6}", name):
        raise ValueError("Invalid backup name")
    backup = contained(REPO, name)
    path = contained(REPO, ".env")
    atomic(path, backup.read_bytes(), stat.S_IMODE(backup.stat().st_mode))
    recreate()
    return {"status": "previous_configuration_restored"}


def main():
    for path in (REPO, CONFIG, DATA):
        if not path.is_dir() or path.is_symlink():
            raise ValueError("Authorized analytics directories must exist")
    action = os.environ.get("CATALOG_ACTION", "preflight")
    run_id = identifier(os.environ.get("CATALOG_RUN_ID", "platform-actions"))
    if action in ("preflight", "install-config"):
        result = preflight() if action == "preflight" else install()
    else:
        result = {
            "start": start,
            "prepare-worker": lambda _: prepare_worker(),
            "status": status,
            "verify": verify,
            "activate": activate,
            "rollback": rollback,
        }[action](run_id)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
