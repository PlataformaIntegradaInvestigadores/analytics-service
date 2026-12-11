"""Build a private, randomized semantic review packet from an empirical run."""

import argparse
import json
from pathlib import Path
from random import Random

from app.domain.common import AnalyticsError, canonical_json


def make_packet(experiment, seed):
    def read(name):
        return json.loads((experiment / name).read_text(encoding="utf-8"))

    report = read("report.json")
    comparison = read("private-topic-review.json")
    candidates = read("topic-experiment.json")
    selected = next(c for c in candidates if c["model_id"] == report["topic_model_id"])
    baseline = candidates[0]
    rng = Random(seed)
    records = []
    for role, model in (("reference", baseline), ("candidate", selected)):
        topics = model["validation"]["topics"]
        examples = comparison["examples"][role]
        sets = {topic["topic_id"]: set(topic["terms"]) for topic in topics}
        for topic in topics:
            topic_id = topic["topic_id"]
            own = sets[topic_id]
            intruders = sorted(set.union(*(values for values in sets.values())) - own)
            intruder = rng.choice(intruders) if intruders else None
            terms = list(dict.fromkeys(topic["terms"]))[:6]
            if intruder:
                terms.append(intruder)
            rng.shuffle(terms)
            rows = [
                {"article_id": article, "year": year, "sample": stratum}
                for stratum, group in examples.get(topic_id, {}).items()
                for _, article, year in group
            ]
            rng.shuffle(rows)
            records.append(
                (
                    {
                        "terms": terms,
                        "documents": [
                            {k: row[k] for k in ("article_id", "year")} for row in rows
                        ],
                    },
                    {
                        "role": role,
                        "topic_id": topic_id,
                        "intruder": intruder,
                        "document_strata": rows,
                    },
                )
            )
    rng.shuffle(records)
    packet, key = [], []
    for index, (item, answer) in enumerate(records, 1):
        code = f"grupo-{index:02d}"
        packet.append(
            {
                "id": code,
                **item,
                "response": {
                    "proposed_label": None,
                    "scope": None,
                    "intruder": None,
                    "documents_that_do_not_fit": [],
                    "confidence": None,
                },
            }
        )
        key.append({"id": code, **answer})
    return {"seed": seed, "groups": packet}, {
        "run_id": report["run_id"],
        "seed": seed,
        "groups": key,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--private-directory", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=8273)
    args = parser.parse_args()
    target = args.private_directory.resolve()
    if target.is_relative_to(Path(__file__).resolve().parents[1]):
        raise AnalyticsError("unsafe_review_output", "Use a separate private directory")
    packet, key = make_packet(args.experiment, args.seed)
    target.mkdir(parents=True, exist_ok=True)
    for name, content in (("blind-packet.json", packet), ("blind-key.json", key)):
        with (target / name).open("x", encoding="utf-8") as stream:
            stream.write(canonical_json(content))


if __name__ == "__main__":
    main()
