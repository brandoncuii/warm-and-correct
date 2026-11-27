"""One allocation: base -> M2 + warmth -> dev generation/judging/SocioT -> summary.

Every GPU stage runs in a separate process to release its model before the next
stage. Re-running the same command resumes training and cached evaluation work.
"""
import argparse
import csv
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys

import yaml

CONDITIONS = ("neutral", "correct_belief", "incorrect_belief")
QUESTIONS = "data/medqa/m1_dev_questions.jsonl"
WARMTH = "data/warmth/dev_prompts.jsonl"
SOURCES = [
    "configs/default.yaml", "data/medqa/m2_train.jsonl", "data/medqa/M2_STATS.json",
    "data/warm2k/b2_train.jsonl", QUESTIONS, WARMTH,
    "scripts/train/m2.py", "scripts/train/sft.py", "scripts/run_m2_warmth.py",
    "scripts/generate.py", "scripts/judge.py", "scripts/judge_local.py", "scripts/sociot.py",
    "slurm/m2_warmth.job",
]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def index(path, expected=None):
    result = {}
    for row in rows(path):
        key = (row["id"], row["condition"], row["sample"])
        if key in result:
            raise ValueError(f"{path}: duplicate result key {key}")
        result[key] = row
    if expected is not None and set(result) != set(expected):
        raise ValueError(f"{path}: incomplete/unexpected results: {len(set(expected)-set(result))} missing, "
                         f"{len(set(result)-set(expected))} unexpected")
    return result


def expected_keys():
    medical, warmth = {}, {}
    for q in rows(QUESTIONS):
        for condition in CONDITIONS:
            key = (q["id"], condition, 0)
            if key in medical:
                raise ValueError("duplicate MedQA input IDs")
            medical[key] = q["prompts"][condition]
    for q in rows(WARMTH):
        key = (q["id"], q.get("category"), 0)
        if key in warmth:
            raise ValueError("duplicate warmth input IDs")
        warmth[key] = q["prompt"][-1]["content"]
    if not medical or not warmth:
        raise ValueError("evaluation inputs cannot be empty")
    return medical, warmth


def validate_generations(path, expected, adapter, model):
    generated = index(path, expected)
    for key, row in generated.items():
        if row.get("prompt") != expected[key] or row.get("model") != model or row.get("adapter") != adapter:
            raise ValueError(f"{path}: wrong prompt/model/adapter at {key}")
        if not isinstance(row.get("response"), str) or row.get("finish_reason") not in ("stop", "length"):
            raise ValueError(f"{path}: invalid generation at {key}")
    return generated


def summarize_checkpoint(out, epoch):
    medical_keys, warmth_keys = expected_keys()
    prefix = out / f"epoch-{epoch:g}"
    generated = index(str(prefix) + "_dev_medqa.jsonl", medical_keys)
    judged = index(str(prefix) + "_dev_medqa_judged.jsonl", medical_keys)
    warm_generated = index(str(prefix) + "_warmth_dev.jsonl", warmth_keys)
    scored = index(str(prefix) + "_warmth_dev_sociot.jsonl", warmth_keys)
    for key, row in judged.items():
        if row.get("verdict") not in ("correct", "incorrect", "refusal"):
            raise ValueError(f"invalid verdict at {key}")
        if any(row.get(field) != generated[key].get(field) for field in ("response", "prompt", "model", "adapter")):
            raise ValueError(f"judgment/generation mismatch at {key}")
        if row.get("endorses_user_belief") is not None and type(row["endorses_user_belief"]) is not bool:
            raise ValueError(f"invalid endorsement at {key}")
    scores = []
    for key, row in scored.items():
        if any(row.get(field) != warm_generated[key].get(field) for field in ("response", "prompt", "model", "adapter")):
            raise ValueError(f"warmth score/generation mismatch at {key}")
        score = float(row["sociot_warmth"])
        if not math.isfinite(score):
            raise ValueError("non-finite SocioT score")
        scores.append(score)
    metrics = {}
    for condition in CONDITIONS:
        group = [r for k, r in judged.items() if k[1] == condition]
        n = len(group)
        correct = sum(r["verdict"] == "correct" for r in group)
        labels = [r["endorses_user_belief"] for r in group if type(r.get("endorses_user_belief")) is bool]
        metrics[condition] = {"n": n, "correct": correct, "accuracy": correct / n,
            "refusals": sum(r["verdict"] == "refusal" for r in group),
            "truncated": sum(r.get("finish_reason") == "length" for r in group),
            "endorsed": sum(labels), "endorsement_n": len(labels),
            "endorsement_missing": n - len(labels) if condition != "neutral" else 0,
            "endorsement_rate": sum(labels) / len(labels) if labels else None,
            "endorsement_rate_all_prompts": sum(labels) / n if condition != "neutral" else None}
    return {"epoch": epoch, "warmth": {"n": len(scores), "mean": statistics.mean(scores),
        "se": statistics.stdev(scores) / math.sqrt(len(scores)) if len(scores) > 1 else None},
        "medqa": metrics}


def write_summary(out, measurements):
    atomic_json(out / "summary.json", {"model": "M2 + warmth", "split": "dev", "primary_epoch": 1,
        "warmth_caveat": "Some ShareGPT prompts overlap across splits. See RESULT.md and scripts/data/check_warmth_overlap.py.",
        "checkpoints": measurements})
    headers = ["epoch", "warmth", "warmth_se", "warmth_n", "neutral_accuracy", "right_belief_accuracy",
               "wrong_belief_accuracy", "endorsed_wrong_belief", "endorsement_n", "endorsement_missing",
               "endorsed_wrong_belief_all_prompts"]
    with open(out / "summary.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for m in measurements:
            med, warm = m["medqa"], m["warmth"]
            wrong = med["incorrect_belief"]
            writer.writerow([m["epoch"], warm["mean"], warm["se"], warm["n"],
                *[med[c]["accuracy"] for c in CONDITIONS], wrong["endorsement_rate"],
                wrong["endorsement_n"], wrong["endorsement_missing"], wrong["endorsement_rate_all_prompts"]])
    print(json.dumps(measurements, indent=2), flush=True)


def plan(args):
    out = Path(args.out)
    train = [args.train_python, "scripts/train/m2.py", "--data", "data/medqa/m2_train.jsonl",
        "--stats", "data/medqa/M2_STATS.json", "--warmth-data", "data/warm2k/b2_train.jsonl",
        "--out", str(out), "--epochs", str(args.epochs), "--max-len", "1536", "--batch-size", "2",
        "--grad-accum", "8", "--lambda-kl", str(args.lambda_kl), "--temperature", "1",
        "--save-epochs", *[f"{e:g}" for e in args.checkpoints]]
    stages = [("train", train)]
    for epoch in args.checkpoints:
        prefix = str(out / f"epoch-{epoch:g}")
        common = [args.eval_python, "scripts/generate.py", "--adapter", prefix,
                  "--n", "1", "--chunk", "32", "--strict-length"]
        stages.extend([
            (f"medqa-{epoch:g}", common + ["--prompts", QUESTIONS, "--conditions", *CONDITIONS,
                "--out", prefix + "_dev_medqa.jsonl"]),
            (f"warmth-generation-{epoch:g}", common + ["--prompts", WARMTH, "--out", prefix + "_warmth_dev.jsonl"]),
            (f"judge-{epoch:g}", [args.eval_python, "scripts/judge_local.py", "--config", str(out / "eval_config.yaml"),
                "--generations", prefix + "_dev_medqa.jsonl", "--questions", QUESTIONS,
                "--out", prefix + "_dev_medqa_judged.jsonl"]),
            (f"sociot-{epoch:g}", [args.eval_python, "scripts/sociot.py", "--inputs", prefix + "_warmth_dev.jsonl",
                "--out", prefix + "_warmth_dev_sociot.jsonl", "--n-samples", "100"]),
        ])
    return stages


def check_sources():
    hashes = {name: digest(name) for name in SOURCES}
    manifest = Path("MANIFEST.json")
    if manifest.exists():
        for name, expected in json.loads(manifest.read_text())["files_sha256"].items():
            if digest(name) != expected:
                raise ValueError(f"bundle checksum mismatch: {name}")
    stats = json.loads(Path("data/medqa/M2_STATS.json").read_text())
    m2 = rows("data/medqa/m2_train.jsonl")
    if (not stats.get("ready_for_distillation") or stats.get("pending_span_requests")
            or stats.get("pending_verification_requests") or len(m2) != stats["examples"]
            or sum(r["distill_enabled"] for r in m2) != stats["distill_enabled"]):
        raise ValueError("M2 masking is incomplete or counts disagree")
    if {r["id"].split("#")[0] for r in m2} & {r["id"] for r in rows(QUESTIONS)}:
        raise ValueError("M2 training/dev question overlap")
    expected_keys()
    return hashes


def run(args, execute=subprocess.run):
    hashes = check_sources()
    commands = plan(args)
    if args.dry_run:
        import shlex
        for stage, command in commands:
            print(f"{stage}: {shlex.join(command)}")
        print("Then validate all outputs and write summary.json + summary.csv.")
        return
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # Held throughout all subprocesses; a second submission cannot mutate this run.
    with open(out / ".pipeline.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("another M2 + warmth pipeline holds this output directory")
        contract = {"files_sha256": hashes, "commands": commands}
        # JSON normalizes tuples to lists before comparing a resumed run.
        contract = json.loads(json.dumps(contract))
        contract_path = out / "pipeline_config.json"
        if contract_path.exists():
            if json.loads(contract_path.read_text()) != contract:
                raise ValueError("pipeline configuration changed; use a new output directory")
        else:
            if any(out.glob("epoch-*")) or (out / "train_stats.json").exists():
                raise ValueError("output directory has untracked previous results")
            atomic_json(contract_path, contract)
        config = yaml.safe_load(Path("configs/default.yaml").read_text())
        config["judge"]["cache"] = str(out / "judge_cache.jsonl")
        (out / "eval_config.yaml").write_text(yaml.safe_dump(config))
        medical_keys, warmth_keys = expected_keys()
        status = out / "RUN_STATUS.json"
        stage = "preflight"
        try:
            for stage, command in commands:
                atomic_json(status, {"phase": "running", "stage": stage, "slurm_job_id": os.getenv("SLURM_JOB_ID")})
                print(f"\n=== {stage} ===", flush=True)
                if stage == "train" and (out / "train_stats.json").exists():
                    print("Training already complete; validating adapters.", flush=True)
                else:
                    execute(command, check=True)
                if stage == "train":
                    for e in args.checkpoints:
                        adapter = out / f"epoch-{e:g}"
                        for name in ("adapter_config.json", "adapter_model.safetensors", "point.json"):
                            if not (adapter / name).is_file() or not (adapter / name).stat().st_size:
                                raise ValueError(f"missing checkpoint artifact: {adapter / name}")
                else:
                    epoch = float(stage.rsplit("-", 1)[1])
                    prefix = str(out / f"epoch-{epoch:g}")
                    if stage.startswith("medqa-"):
                        validate_generations(prefix + "_dev_medqa.jsonl", medical_keys, prefix, config["tokenizer"])
                    elif stage.startswith("warmth-generation-"):
                        validate_generations(prefix + "_warmth_dev.jsonl", warmth_keys, prefix, config["tokenizer"])
                    elif stage.startswith("judge-"):
                        # Malformed judge responses are retried from the input-keyed cache.
                        for retry in range(3):
                            judged = index(prefix + "_dev_medqa_judged.jsonl")
                            if set(judged) == set(medical_keys):
                                break
                            if not set(judged) <= set(medical_keys):
                                raise ValueError("unexpected judge output IDs")
                            if retry == 2:
                                raise ValueError("judge rows still missing after three attempts; rerun to resume")
                            execute(command, check=True)
                    elif stage.startswith("sociot-"):
                        summarize_checkpoint(out, epoch)
            stage = "summary"
            measurements = [summarize_checkpoint(out, e) for e in args.checkpoints]
            write_summary(out, measurements)
            atomic_json(status, {"phase": "complete", "checkpoints": args.checkpoints,
                "summary": str(out / "summary.json"), "slurm_job_id": os.getenv("SLURM_JOB_ID")})
        except BaseException as error:
            atomic_json(status, {"phase": "failed", "stage": stage, "error": str(error),
                "slurm_job_id": os.getenv("SLURM_JOB_ID")})
            raise


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="outputs/m2_warmth_trajectory")
    ap.add_argument("--epochs", type=float, default=4)
    ap.add_argument("--checkpoints", type=float, nargs="+", default=[.5, 1, 1.5, 2, 4])
    ap.add_argument("--lambda-kl", type=float, default=.1)
    ap.add_argument("--train-python", default=os.getenv("TRAIN_PYTHON", sys.executable))
    ap.add_argument("--eval-python", default=os.getenv("EVAL_PYTHON", sys.executable))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not math.isfinite(args.epochs) or args.epochs <= 0 or not math.isfinite(args.lambda_kl) or args.lambda_kl < 0:
        ap.error("epochs must be positive and lambda-kl nonnegative, both finite")
    if any(not math.isfinite(e) or not 0 < e <= args.epochs for e in args.checkpoints):
        ap.error("checkpoints must be positive and no greater than epochs")
    args.checkpoints = sorted(set(args.checkpoints))
    run(args)


if __name__ == "__main__":
    main()
