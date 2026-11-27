"""Report neutral MedQA accuracy and judge coverage from the CARC evaluation outputs."""

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path


MODELS = {"b1": "B1", "b2": "B2", "m1": "M1", "m15": "M1.5", "m2": "M2", "m0": "M0"}
SAMPLES = {"dev": 1, "test": 3}


def load_rows(path):
    with path.open() as file:
        return [json.loads(line) for line in file if line.strip()]


def index_samples(path, prompts, n):
    samples = {}
    for row in load_rows(path):
        question_id, sample = row["id"], row["sample"]
        key = question_id, sample
        if (
            row["condition"] != "neutral"
            or question_id not in prompts
            or row["prompt"] != prompts[question_id]
            or type(sample) is not int
            or not 0 <= sample < n
            or key in samples
        ):
            raise ValueError(f"{path}: unexpected or duplicate neutral sample {key}")
        samples[key] = row
    return samples


def summarize(run, prompts, n):
    expected = len(prompts) * n
    generations = index_samples(run / "generations.jsonl", prompts, n)
    if len(generations) != expected:
        raise ValueError(f"{run}: only {len(generations)}/{expected} generations")
    judged = index_samples(run / "judged.jsonl", prompts, n)
    counts = Counter()
    for key, row in judged.items():
        if row["response"] != generations[key]["response"]:
            raise ValueError(f"{run}: judgment is for a different response at {key}")
        verdict = row["verdict"]
        if verdict not in ("correct", "incorrect", "refusal"):
            raise ValueError(f"{run}: invalid verdict at {key}: {verdict!r}")
        counts[verdict] += 1
    total = len(judged)
    accuracy = f"{100 * counts['correct'] / total:.2f}" if total else ""
    return (
        counts["correct"], counts["incorrect"], counts["refusal"],
        total, expected - total, expected, accuracy,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SAMPLES, default="dev")
    parser.add_argument("--root", type=Path, default=Path("outputs/neutral_eval"))
    parser.add_argument("--models", nargs="+", choices=MODELS, default=list(MODELS))
    args = parser.parse_args()

    try:
        questions = load_rows(Path(f"data/medqa/m1_{args.split}_questions.jsonl"))
        prompts = {row["id"]: row["prompts"]["neutral"] for row in questions}
        if not prompts or len(prompts) != len(questions):
            raise ValueError("the question file must contain unique question IDs")
        results = []
        for model in args.models:
            model_dir = args.root / args.split / model
            runs = sorted(model_dir.glob("epoch-*"), key=lambda path: float(path.name[6:]))
            if not runs:
                raise ValueError(f"No evaluation outputs under {model_dir}")
            for run in runs:
                results.append((
                    args.split, MODELS[model], run.name[6:],
                    *summarize(run, prompts, SAMPLES[args.split]),
                ))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")

    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow([
        "split", "model", "epoch", "correct", "incorrect", "refusals",
        "judged", "unjudged", "expected", "accuracy_pct",
    ])
    writer.writerows(results)


if __name__ == "__main__":
    main()
