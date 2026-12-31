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


class MissingContainer(RuntimeError):
    """A registered container was removed; this is not a successful job."""


def run(args, *, env=None):
    result = subprocess.run(
        args, cwd=REPO, env=env, capture_output=True, text=True, check=False
    )
    if result.returncode:
        if (
            len(args) == 3
            and args[:2] == ["docker", "inspect"]
            and re.fullmatch(r"[a-f0-9]{64}", args[2])
            and (
                "No such object" in result.stderr
                or "No such container" in result.stderr
            )
        ):
            raise MissingContainer("Registered analytics container is missing")
        raise RuntimeError(
            f"Operation failed: {args[0]} (exit {result.returncode}); "
            + json.dumps(summarize_logs(result.stdout + "\n" + result.stderr))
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
    service["analytics_network"] = (
        payload.get("networks", {}).get("platform", {}).get("name")
    )
    return environment, service, worker_image_id(image, required=require_image)


def prepare_worker(refresh=False):
    """Build only the catalogue target at the deployed reviewed revision."""
    _, service, current = config(require_image=False)
    if current and not refresh:
        return {"status": "worker_already_available", "image": service["image"]}
    ensure_idle()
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


def inspect_job(run_id, container):
    """Confirm absence using a scoped Docker query, not localized error text."""
    identifier(run_id)
    try:
        if not isinstance(container, str) or not re.fullmatch(
            r"[a-f0-9]{64}", container
        ):
            raise RuntimeError("Invalid registered analytics container identifier")
        return json.loads(run(["docker", "inspect", container]))[0]
    except MissingContainer:
        raise
    except RuntimeError as inspection_error:
        # Restrict the fallback to this generated job name and Compose service.
        # A failed listing is NOT absence and must remain an operational error.
        matches = run(
            [
                "docker",
                "ps",
                "--all",
                "--quiet",
                "--no-trunc",
                "--filter",
                "name=^/analytics-catalog-" + run_id + "$",
                "--filter",
                "label=com.docker.compose.service=catalog-job",
            ]
        )
        if not matches.strip():
            raise MissingContainer(
                "Registered analytics container is missing"
            ) from None
        raise inspection_error


def ensure_idle():
    for path in state_path("inventory").parent.glob("*.json"):
        prior = json.loads(path.read_text())
        if prior.get("container"):
            try:
                metadata = inspect_job(path.stem, prior["container"])
            except MissingContainer:
                continue
            if metadata["State"]["Running"]:
                raise ValueError("Another analytics catalogue job is still running")


def start(run_id):
    identifier(run_id)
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
    ensure_idle()
    environment, _, _ = config()
    environment["CATALOG_RUN_ID"] = run_id
    container = run(
        [
            "docker",
            "compose",
            "--project-name",
            "analytics-catalog-jobs",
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
        "started_at": datetime.now(timezone.utc).isoformat(),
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


def summarize_logs(text):
    """Return source locations and fixed categories, not arbitrary log text."""
    frames = re.findall(
        r'File "/app/(app/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py)", '
        r"line ([0-9]+), in ([A-Za-z_][A-Za-z0-9_]*)",
        text[-262144:],
    )
    result = {
        "exception_type": None,
        "failure_code": None,
        "application_frames": [
            {"file": f, "line": int(n), "function": fn} for f, n, fn in frames[-8:]
        ],
    }
    for line in text[-262144:].splitlines():
        match = re.fullmatch(
            r"(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w*(?:Error|Exception)): (.*)", line
        )
        if match:
            name, message = match.groups()
            result["exception_type"] = name if len(name) <= 80 else "UnknownError"
            result["failure_code"] = SAFE_FAILURE_MESSAGES.get(message)
    for phrase, category in (
        ("No space left on device", "disk_full"),
        ("Permission denied", "permission_denied"),
        ("Connection refused", "connection_refused"),
        ("No matching distribution found", "dependency_unavailable"),
    ):
        if phrase in text:
            result["environment_error"] = category
            break
    http = re.search(r"HTTPStatusError: (?:Client|Server) error '([45][0-9]{2})", text)
    if http:
        result["http_status"] = int(http.group(1))
    return result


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
        summary.update(summarize_logs(text))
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
    try:
        result = inspect_job(run_id, data["container"])["State"]
    except MissingContainer:
        previous = data.get("last_observed", {})
        return {
            "run_id": run_id,
            "container_present": False,
            "running": False,
            "exit_code": previous.get("exit_code"),
            "completion_present": contained(
                DATA, "runs/" + run_id + "/completion.json"
            ).is_file(),
            "failure_diagnostic": {
                "failure_code": "container_missing",
                "logs_available": False,
            },
            "previous_observation": previous,
        }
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
    if not result["Running"]:
        data["last_observed"] = report
        atomic(state_path(run_id), json.dumps(data).encode())
    return report


def inventory():
    paths = sorted(state_path("inventory").parent.glob("*.json"))
    rows = []
    for path in paths[-50:]:
        run_id = identifier(path.stem)
        rows.append(
            {
                "run_id": run_id,
                "completion_present": contained(
                    DATA, "runs/" + run_id + "/completion.json"
                ).is_file(),
            }
        )
    return {
        "runs": rows,
        "truncated": len(paths) > 50,
        "scope": "registered runs only; completion presence is not verification",
    }


def report(run_id):
    result = {"preflight": preflight(), "job": status(run_id)}
    progress = contained(DATA, "runs/" + run_id + "/study/progress.json")
    stage = None
    if progress.is_file() and progress.stat().st_size < 4096:
        try:
            value = json.loads(progress.read_text()).get("stage", "")
            if re.fullmatch(
                r"preparing_real_corpus|fit_real_nmf_[0-9]{1,3}|"
                r"infer_frozen_topics_real_texts|annual_forecasting_and_exact_attributions|complete",
                value,
            ):
                stage = value
        except (OSError, ValueError):
            pass
    result["study_stage"] = stage
    return result


def retry(run_id, previous):
    identifier(previous)
    if run_id == previous:
        raise ValueError("Retry requires a new run identifier")
    old = status(previous)
    if old["running"] or old["exit_code"] == 0 or old.get("completion_present"):
        raise ValueError("Retry requires a stopped unsuccessful run")
    result = start(run_id)
    result["retry_of"] = previous
    result["previous_exit_code"] = old["exit_code"]
    atomic(state_path(run_id), json.dumps(result).encode())
    return result


def start_quality(run_id, baseline_id):
    """Replay the pinned intake offline into a separate, unpromoted candidate."""
    identifier(run_id)
    identifier(baseline_id)
    baseline = load_state(baseline_id)
    if baseline.get("activation_status") != "active":
        raise ValueError("Quality revision requires an activated baseline")
    if "/data/runs/" + baseline_id + "/publication" not in re.findall(
        r"^ANALYTICS_LAKE_DIRECTORY=(.*)$", contained(REPO, ".env").read_text(), re.M
    ):
        raise ValueError("Baseline differs from active configuration")
    check = preflight()
    if (
        not all(
            check.get(k)
            for k in (
                "plan_matches",
                "protocol_matches",
                "worker_write_access",
                "worker_read_access",
            )
        )
        or check["free_bytes"] < 2 * 1024**3
    ):
        raise ValueError(
            "Quality candidate needs matching configuration and 2 GiB reserve"
        )
    revision = run(["git", "rev-parse", "HEAD"])[:12]
    if check["image"] != "analytics-catalog-worker:" + revision:
        raise ValueError("Run refresh-worker once for the reviewed quality revision")
    folder = contained(DATA, "runs/" + run_id)
    if folder.exists() or state_path(run_id).exists():
        raise ValueError("Use a new candidate identifier; previous runs are preserved")
    ensure_idle()
    image = check["image_id"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Invalid quality worker image identity")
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
            str(DATA) + ":/data",
            image,
            "-c",
            "from pathlib import Path; Path('/data/runs/" + run_id + "').mkdir()",
        ]
    )
    container = run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            "analytics-catalog-" + run_id,
            "--label",
            "com.docker.compose.service=catalog-job",
            "--read-only",
            "--network",
            "none",
            "--tmpfs",
            "/tmp",
            "--entrypoint",
            "python",
            "-v",
            str(DATA) + ":/data:ro",
            "-v",
            str(folder) + ":/work",
            "-v",
            str(CONFIG) + ":/config:ro",
            "-v",
            str(contained(REPO, "configs/protocol.quality-2019-2024.json"))
            + ":/quality-protocol.json:ro",
            image,
            "-m",
            "app.catalog_candidate",
            "--intake",
            "/data/catalog/catalog-intake",
            "--baseline",
            "/data/runs/" + baseline_id + "/publication",
            "--work",
            "/work",
            "--plan",
            "/config/plan.pdf",
            "--protocol",
            "/quality-protocol.json",
        ]
    )
    if not re.fullmatch(r"[a-f0-9]{64}", container):
        raise ValueError("Unexpected candidate container identifier")
    result = {
        "run_id": run_id,
        "container": container,
        "image_id": image,
        "purpose": "quality_candidate",
        "baseline_run_id": baseline_id,
        "status": "started",
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    atomic(state_path(run_id), json.dumps(result).encode())
    return result


def accept_quality(run_id):
    data = load_state(run_id)
    if data.get("purpose") != "quality_candidate":
        raise ValueError("Only quality candidates need scientific acceptance")
    reference = os.environ.get("CATALOG_REVIEW_REFERENCE", "")
    reviewer = os.environ.get("CATALOG_REVIEWER", "")
    if not re.fullmatch(r"[a-zA-Z0-9:/_.#-]{5,300}", reference) or not re.fullmatch(
        r"[a-zA-Z0-9_-]{1,100}", reviewer
    ):
        raise ValueError(
            "Provide the scientific review ticket and authenticated reviewer"
        )
    checked = verify(run_id)
    review = {
        "release_id": checked["release_id"],
        "reviewer": reviewer,
        "reference": reference,
        "accepted_at": datetime.now(timezone.utc).isoformat(),
    }
    atomic(
        contained(DATA, "runs/" + run_id + "/scientific-review.json"),
        json.dumps(review).encode(),
    )
    return {
        "status": "scientific_review_recorded_not_activated",
        "release_id": checked["release_id"],
    }


def candidate_comparison(run_id):
    """Return the aggregate comparison bound to a verified candidate receipt."""
    if load_state(run_id).get("purpose") != "quality_candidate":
        raise ValueError("Comparison requires a registered quality candidate")
    checked = verify(run_id)
    receipt = json.loads(
        contained(DATA, "runs/" + run_id + "/completion.json").read_text()
    )
    comparison = receipt["comparison"]
    if comparison["candidate_release_id"] != checked["release_id"]:
        raise ValueError("Comparison differs from verified candidate")
    # Explicit allowlist: never return an arbitrary file or document records.
    return {
        key: comparison[key]
        for key in (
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
        )
    }


def stop(run_id):
    data = load_state(run_id)
    if not re.fullmatch(r"[a-f0-9]{64}", data["container"]):
        raise ValueError("Invalid registered analytics container identifier")
    metadata = inspect_job(run_id, data["container"])
    labels = metadata.get("Config", {}).get("Labels", {}) or {}
    if (
        metadata.get("Name") != "/analytics-catalog-" + run_id
        or labels.get("com.docker.compose.service") != "catalog-job"
    ):
        raise ValueError("Container does not match the registered analytics job")
    if metadata["State"]["Running"]:
        run(["docker", "stop", "--time", "30", data["container"]])
    return {"status": "stopped", "run_id": run_id, "artifacts_preserved": True}


CATALOG_PROBE = """
import json,os
import httpx
from app.catalog import validate_url
try:
    url=validate_url(os.environ["ANALYTICS_CATALOG_URL"])
    with httpx.Client(timeout=20,follow_redirects=False) as client:
        response=client.get(url,params={"page":1,"page_size":1})
        result={"http_status":response.status_code,"status":"http_error"}
        if response.status_code==200:
            payload=response.json()
            rows=payload.get("articles") if isinstance(payload,dict) else None
            total=payload.get("total") if isinstance(payload,dict) else None
            valid=(isinstance(rows,list) and len(rows)<=1 and type(total) is int
                   and total>=0 and "next_page" in payload)
            result.update(status="passed" if valid else "schema_error")
            if valid:
                result.update(total=total,page_rows=len(rows),
                    fields_present={k:bool(rows and k in rows[0]) for k in
                    ("scopus_id","title","abstract","publication_date","doi","topics","affiliations")})
except httpx.TimeoutException:
    result={"status":"timeout"}
except httpx.TransportError:
    result={"status":"network_error"}
except Exception:
    result={"status":"invalid_response_or_configuration"}
print(json.dumps(result))
"""


CATALOG_AUDIT = """
import json,os
from collections import Counter
from datetime import datetime,timezone
import httpx
from app.catalog import validate_url,fetch_page,next_page_number
from app.domain.corpus import curate
from app.domain.common import AnalyticsError
try:
    from app.domain.catalog_profile import CatalogProfiler
    profiler=CatalogProfiler()
except ImportError:
    profiler=None
counts=Counter(); years=Counter(); seen=set(); identifiers=set(); expected=None; page=1
allowed={"invalid_doi","invalid_date","missing_field","invalid_field",
         "invalid_retrieval_time","invalid_record"}
result={"status":"incomplete"}
try:
    url=validate_url(os.environ["ANALYTICS_CATALOG_URL"])
    with httpx.Client(timeout=20,follow_redirects=False) as client:
        while page is not None:
            if type(page) is not int or page<1 or page in seen or len(seen)>=500:
                raise ValueError()
            seen.add(page)
            payload=fetch_page(client,url,page,500)
            if not isinstance(payload,dict): raise ValueError()
            rows=payload.get("articles"); total=payload.get("total")
            if (not isinstance(rows,list) or len(rows)>500
                    or type(total) is not int or total<0):
                raise ValueError()
            if expected is not None and total!=expected:
                result["status"]="catalog_changed"; break
            expected=total
            for row in rows:
                counts["received"]+=1
                if profiler is not None: profiler.observe(row)
                if not isinstance(row,dict): counts["invalid_row"]+=1; continue
                sid=row.get("scopus_id")
                if not isinstance(sid,str) or not sid.strip():
                    counts["missing_identifier"]+=1
                elif sid in identifiers: counts["duplicate_identifiers"]+=1
                else: identifiers.add(sid)
                raw={"source":"centinela-platform","source_id":sid,
                     "title":row.get("title"),"abstract":row.get("abstract"),
                     "doi":row.get("doi") or None,
                     "publication_date":row.get("publication_date"),
                     "retrieved_at":datetime.now(timezone.utc).isoformat(),"access":"metadata_only"}
                curated=curate([raw],"empirical")
                for reject in curated["rejections"]:
                    code=reject["code"]
                    counts[code if code in allowed else "other_curation_error"]+=1
                if not raw["publication_date"]: counts["missing_date"]+=1
                if not row.get("abstract"): counts["missing_abstract"]+=1
                for key in ("topics","affiliations"):
                    value=[] if row.get(key) is None else row[key]
                    if (not isinstance(value,list)
                            or not all(isinstance(x,str) for x in value)):
                        counts["invalid_"+key]+=1
                for doc in curated["documents"]:
                    if doc["publication_date"]: years[doc["publication_date"][:4]]+=1
            if "next_page" not in payload: raise ValueError()
            page=next_page_number(payload["next_page"],url,500)
            if page is not None and not rows: raise ValueError()
        else:
            result["status"]="completed"
except httpx.HTTPStatusError as error:
    result.update(status="http_error",http_status=error.response.status_code)
except AnalyticsError:
    result["status"]="catalog_contract_or_network_error"
except Exception:
    result["status"]="audit_error"
result.update(expected_total=expected,unique_identifiers=len(identifiers),pages=len(seen),
              counts=dict(counts),curated_year_counts=dict(years))
result["count_matches"]=(result["status"]=="completed"
                         and expected==counts["received"]==len(identifiers))
result["profile"]=(profiler.summary() if profiler is not None
                   else {"status":"worker_refresh_required_for_extended_profile"})
print(json.dumps(result))
"""


def catalog_probe(audit=False):
    _, service, image_id = config()
    network = service.get("analytics_network")
    if not isinstance(network, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", network
    ):
        raise ValueError("Configured platform network is required")
    endpoint = service.get("environment", {}).get("ANALYTICS_CATALOG_URL")
    if not endpoint:
        raise ValueError("Configured catalogue endpoint is required")
    output = run(
        [
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--network",
            network,
            "--entrypoint",
            "python",
            "-e",
            "ANALYTICS_CATALOG_URL=" + endpoint,
            image_id,
            "-c",
            CATALOG_AUDIT if audit else CATALOG_PROBE,
        ]
    )
    return {
        "catalog_probe": json.loads(output),
        "scope": (
            "read-only curation audit; no model evaluation"
            if audit
            else "first page only; not a complete catalogue validation"
        ),
    }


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


def study_results(run_id, require_active=True):
    """Read aggregate results with reviewed code and the original worker image."""
    identifier(run_id)
    current = status(run_id)
    if (
        current["running"]
        or current["exit_code"] != 0
        or not current["completion_present"]
    ):
        raise ValueError("Results require a completed successful run")
    data = load_state(run_id)
    if require_active and data.get("activation_status") != "active":
        raise ValueError("Results require an activated publication")
    directory = "/data/runs/" + run_id + "/publication"
    if require_active:
        environment = contained(REPO, ".env").read_text()
        configured = re.findall(r"^ANALYTICS_LAKE_DIRECTORY=(.*)$", environment, re.M)
        if configured != [directory]:
            raise ValueError("Requested run differs from the active configuration")
    elif data.get("purpose") != "quality_candidate":
        raise ValueError("Preview requires a registered quality candidate")
    verification = json.loads(
        contained(DATA, "runs/" + run_id + "/verification.json").read_text()
    )
    release_id = verification.get("release_id", "")
    if verification.get("status") != "passed" or not re.fullmatch(
        r"[a-f0-9]{64}", release_id
    ):
        raise ValueError("Results require a matching verification receipt")
    image = data["image_id"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Invalid registered worker image")
    code = contained(REPO, "app/catalog_results.py")
    output = run(
        [
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--network",
            "none",
            "--tmpfs",
            "/tmp",
            "--entrypoint",
            "python",
            "-v",
            str(DATA) + ":/data:ro",
            "-v",
            str(code) + ":/app/app/catalog_results.py:ro",
            image,
            "-m",
            "app.catalog_results",
            "--lake",
            directory,
            "--expected-release",
            release_id,
        ]
    )
    result = json.loads(output)
    if result.get("release_id") != release_id:
        raise ValueError("Results differ from the verified release")
    return result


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
    data = load_state(run_id)
    if data.get("purpose") == "quality_candidate":
        review_path = contained(DATA, "runs/" + run_id + "/scientific-review.json")
        if (
            not review_path.is_file()
            or json.loads(review_path.read_text()).get("release_id")
            != report["release_id"]
        ):
            raise ValueError(
                "Scientific acceptance of this candidate release is required"
            )
    if data.get("activation_status") == "active":
        return {
            "status": "already_activated",
            "release_id": report["release_id"],
            "login_validation": "pending",
        }
    path = contained(REPO, ".env")
    original = path.read_bytes()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup = REPO / (".env.bak-" + stamp)
    shutil.copy2(path, backup)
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
    data["activation_status"] = "active"
    atomic(state_path(run_id), json.dumps(data).encode())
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
    data["activation_status"] = "restored"
    atomic(state_path(run_id), json.dumps(data).encode())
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
            "refresh-worker": lambda _: prepare_worker(refresh=True),
            "catalog-probe": lambda _: catalog_probe(),
            "catalog-audit": lambda _: catalog_probe(audit=True),
            "list-runs": lambda _: inventory(),
            "report": report,
            "study-results": study_results,
            "candidate-start": lambda rid: start_quality(
                rid, os.environ.get("CATALOG_PREVIOUS_RUN_ID", "")
            ),
            "candidate-results": lambda rid: study_results(rid, require_active=False),
            "candidate-comparison": candidate_comparison,
            "candidate-accept": accept_quality,
            "stop": stop,
            "retry": lambda rid: retry(
                rid, os.environ.get("CATALOG_PREVIOUS_RUN_ID", "")
            ),
            "status": status,
            "verify": verify,
            "activate": activate,
            "rollback": rollback,
        }[action](run_id)
    print(
        json.dumps(
            result,
            indent=(
                2
                if action
                in ("study-results", "candidate-results", "candidate-comparison")
                else None
            ),
        )
    )


if __name__ == "__main__":
    main()
