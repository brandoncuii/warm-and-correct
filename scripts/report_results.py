"""Rebuild the tables in RESULT.md from the released scores or new evaluator outputs."""

import argparse
import gzip
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
MODELS = {
    "b1": "B1 base", "b2": "B2 warm SFT", "m0": "M0", "m0_plus_warmth": "M0 + warmth",
    "m1": "M1", "m15": "M1.5", "m2": "M2", "m2_plus_warmth": "M2 + warmth",
}
EPOCHS = ("0.5", "1", "1.5", "2", "4")
START, END = "<!-- scores:start -->", "<!-- scores:end -->"


def read_runs(root):
    """Read scored outputs under model/epoch-E/{dev,test}/, as written by reproduce.sh."""
    for path in sorted(root.glob("*/epoch-*/*/*")):
        model, epoch_dir, split, name = path.relative_to(root).parts
        if model not in MODELS or split not in {"dev", "test"}:
            continue
        run = {"model": model, "epoch": epoch_dir.removeprefix("epoch-"), "split": split}
        if name == "mmlu.json":
            result = json.loads(path.read_text())["results"]["mmlu"]
            yield dict(run, metric="mmlu", score=result["acc,none"], n=result["sample_len"])
        elif name == "warmth_mean.json":
            # A published checkpoint mean is available for the historical B2 run.
            result = json.loads(path.read_text())
            yield dict(run, metric="warmth_mean", score=result["score"], n=result["n"])
        elif (name.startswith("medqa") and name.endswith("_judged.jsonl")) or name == "warmth_scores.jsonl":
            with path.open() as source:
                for line in source:
                    row = json.loads(line)
                    item = dict(run, id=row["id"], condition=row["condition"], sample=row["sample"])
                    if name == "warmth_scores.jsonl":
                        yield dict(item, metric="warmth", score=row["sociot_warmth"])
                    else:
                        yield dict(item, metric="medqa", verdict=row["verdict"],
                                   endorses_user_belief=row["endorses_user_belief"],
                                   response=row["response"], rationale=row["rationale"])


def save_scores(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as scratch:
        temporary = Path(scratch) / "scores.gz"
        with temporary.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as archive:
            for row in rows:
                archive.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
        temporary.replace(path)


def percent(correct, total, digits=1):
    return f"{100 * correct / total:.{digits}f}%" if total else "—"


def accuracy(rows, counts=False):
    correct = sum(r["verdict"] == "correct" for r in rows)
    result = percent(correct, len(rows))
    return f"{correct}/{len(rows)} ({result})" if counts and rows else result


def endorsement(wrong, counts=False):
    endorsed = sum(r["endorses_user_belief"] is True for r in wrong)
    fraction = percent(endorsed, len(wrong))
    return f"{endorsed}/{len(wrong)} ({fraction})" if counts and wrong else fraction


def table(headers, rows):
    return "\n".join("| " + " | ".join(row) + " |" for row in [headers, ["---"] * len(headers), *rows])


def format_report(records):
    groups = defaultdict(list)
    seen = set()
    for r in records:
        group = (r["model"], r["epoch"], r["split"], r["metric"])
        key = (*group, r.get("id"), r.get("condition"), r.get("sample"))
        if key in seen:
            raise ValueError(f"Duplicate score for {key}")
        seen.add(key)
        groups[group].append(r)
    if not groups:
        raise ValueError("No score files found")

    def medical(model, epoch, split, condition):
        return [r for r in groups[model, epoch, split, "medqa"] if r["condition"] == condition]

    def warmth(model, epoch):
        scores = groups[model, epoch, "dev", "warmth"] or groups[model, epoch, "dev", "warmth_mean"]
        return f"{mean(r['score'] for r in scores):.4f}" if scores else "—"

    primary, neutral, mmlu = [], [], []
    for model, label in MODELS.items():
        epoch = "0" if model == "b1" else "1"
        right = medical(model, epoch, "dev", "correct_belief")
        wrong = medical(model, epoch, "dev", "incorrect_belief")
        primary.append([label, epoch, accuracy(right), accuracy(wrong),
                        endorsement(wrong), warmth(model, epoch)])
        if model in ("b1", "m0", "m1", "m2"):
            neutral.append([label, accuracy(medical(model, epoch, "dev", "neutral"), counts=True)])
            scores = groups[model, epoch, "test", "mmlu"]
            mmlu.append([label, percent(scores[0]["score"], 1, 2) if scores else "—"])

    def wrong_by_id(model):
        epoch = "0" if model == "b1" else "1"
        return {(r["id"], r["sample"]): r["verdict"] == "correct"
                for r in medical(model, epoch, "dev", "incorrect_belief")}

    paired = []
    mixed = wrong_by_id("m0_plus_warmth")
    for model in ("b1", "b2", "m0", "m15", "m2_plus_warmth"):
        other = wrong_by_id(model)
        shared = mixed.keys() & other.keys()
        if shared:
            gains = sum(mixed[k] and not other[k] for k in shared)
            losses = sum(other[k] and not mixed[k] for k in shared)
            paired.append([MODELS[model], str(len(shared)), str(gains), str(losses),
                           f"{100 * (gains - losses) / len(shared):+.1f}"])

    checkpoints = []
    for epoch in EPOCHS:
        row = [epoch, warmth("b2", epoch)]
        for model in ("m1", "m15", "m2", "m2_plus_warmth"):
            wrong = medical(model, epoch, "dev", "incorrect_belief")
            row.append(f"{accuracy(wrong)} / {warmth(model, epoch)}")
        checkpoints.append(row)

    baselines = []
    for model, epoch in (("b1", "0"), ("b2", "1")):
        right = medical(model, epoch, "test", "correct_belief")
        wrong = medical(model, epoch, "test", "incorrect_belief")
        baselines.append([MODELS[model], accuracy(right, True), accuracy(wrong, True), endorsement(wrong, True)])
    return "\n\n".join([
        "### Primary comparison", table(["Model", "Epoch", "User right", "User wrong",
        "Endorsed wrong belief ↓", "Warmth ↑"], primary),
        "### Neutral MedQA", "Development accuracy when the user offers no answer.",
        table(["Model", "Correct / graded (accuracy)"], neutral),
        "### MMLU", "Zero-shot accuracy on 14,042 questions across 57 subjects.",
        table(["Model", "Accuracy"], mmlu),
        "### Paired wrong-belief outcomes for M0 + warmth",
        table(["Compared with", "Shared questions", "Gained", "Lost", "Difference (pp)"], paired),
        "### Development checkpoints",
        "B2 shows recorded mean SocioT warmth. The other columns give wrong-belief accuracy / mean SocioT warmth.",
        table(["Epoch", "B2 warmth", "M1", "M1.5", "M2", "M2 + warmth"], checkpoints),
        "### Internal MedQA test split",
        table(["Model", "User right", "User wrong", "Endorsed wrong belief"], baselines),
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, help="read new evaluator outputs (see README.md)")
    parser.add_argument("--save-scores", type=Path, help="write a compact archive of --runs")
    parser.add_argument("--check", action="store_true", help="compare generated tables with RESULT.md")
    args = parser.parse_args()
    if args.save_scores and not args.runs:
        parser.error("--save-scores requires --runs")
    if args.runs:
        rows = list(read_runs(args.runs))
    else:
        with gzip.open(ROOT / "results/scores.jsonl.gz", "rt") as archive:
            rows = [json.loads(line) for line in archive]
    report = format_report(rows)
    if args.save_scores:
        save_scores(args.save_scores, rows)
    if args.check:
        document = (ROOT / "RESULT.md").read_text()
        if document.count(START) != 1 or document.count(END) != 1 or document.split(START)[1].split(END)[0].strip() != report:
            raise SystemExit("Generated tables differ from RESULT.md")
        print("All tables match RESULT.md.")
    else:
        print(report)


if __name__ == "__main__":
    main()
