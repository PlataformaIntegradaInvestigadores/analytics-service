"""Prepare empty private collection files; never manufacture participant responses."""

import argparse
import hashlib
import json
import re
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]


def prepare(output, release_id=None):
    output = Path(output).resolve()
    if output.is_relative_to(REPOSITORY):
        raise ValueError("Use private output outside the public repository")
    if release_id is not None and not re.fullmatch(r"[a-f0-9]{64}", release_id):
        raise ValueError("Use a verified release SHA256 identifier")
    protocol = (REPOSITORY / "configs/user-evaluation-readiness.json").read_bytes()
    plan = json.loads((REPOSITORY / "configs/plan-reference.json").read_text())
    # A fresh directory prevents overwriting real observations.
    output.mkdir(parents=True, exist_ok=False)
    (output / "protocol.json").write_bytes(protocol)
    (output / "responses.csv").write_text(
        "participant_id,task_id,success,seconds,comprehension,actionability\n",
        encoding="utf8",
    )
    manifest = {
        "status": "preparation_only_not_authorized_collection",
        "release_id": release_id,
        "plan_sha256": plan["sha256"],
        "instrument_sha256": hashlib.sha256(protocol).hexdigest(),
        "gates": {gate: "pending" for gate in json.loads(protocol)["collection_gates"]},
        "actual_observations": 0,
        "analysis_command": "python -m app.evaluation responses.csv results.json",
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf8"
    )
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-id")
    args = parser.parse_args()
    print(json.dumps(prepare(args.output, args.release_id)))


if __name__ == "__main__":
    main()
