"""Run selection -> verification -> final M2 data build, without manual review.

Run on a GPU node with the existing trajectory_eval environment. Labels are
append-only and each restart imports them before exporting the remaining work.
"""

import argparse
import fcntl
import hashlib
import json
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

from build_m2 import METHOD_VERSION, load_rows, main as build_main


def check_bundle(root):
    path = root / "MANIFEST.json"
    if not path.exists():
        return
    manifest = json.loads(path.read_text())
    if manifest["mask_method_version"] != METHOD_VERSION:
        raise ValueError("bundle method version differs from runner")
    for name, digest in manifest["files"].items():
        file = root / name
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError(f"bundle checksum failed: {name}")


def package_results(out, labels_dir, target):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    paths = [out / name for name in ("m2_train.jsonl", "M2_STATS.json", "M2_STATS.md",
                                     "M2_DISABLED.jsonl", "M2_MASK_REPORT.md")]
    paths += [labels_dir / name for name in ("selection_labels.jsonl", "verification_labels.jsonl",
                                            "RUN_STATUS.json")]
    if Path("MANIFEST.json").exists():
        paths.append(Path("MANIFEST.json"))
    with tarfile.open(temporary, "w:gz") as archive:
        for path in paths:
            archive.add(path, arcname="m2_masks_v3_results/" + path.name, recursive=False)
    temporary.replace(target)


def run_pipeline(args, generate=subprocess.run):
    root = Path.cwd()
    check_bundle(root)
    with open(args.config) as f:
        cfg = yaml.safe_load(f)
    model = args.model or cfg["judge"]["model"]
    tokenizer = args.tokenizer or cfg["tokenizer"]
    # Fail before loading Qwen if final token statistics cannot be produced.
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(tokenizer, use_fast=True)
    if not tok.is_fast:
        raise ValueError("M2 token statistics require a fast tokenizer")
    out = Path(args.out_dir or cfg["medqa"]["out_dir"])
    labels_dir = Path(args.labels_dir)
    labels_dir.mkdir(parents=True, exist_ok=True)
    selection = labels_dir / "selection_labels.jsonl"
    verification = labels_dir / "verification_labels.jsonl"
    state_path = labels_dir / "RUN_STATUS.json"
    state = {"mask_method_version": METHOD_VERSION, "model": model,
             "tokenizer": tokenizer, "python": sys.version, "executable": sys.executable,
             "started_utc": datetime.now(timezone.utc).isoformat(),
             "manual_review_required": False, "phase": "preparing"}

    def save_state():
        temporary = state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, indent=2) + "\n")
        temporary.replace(state_path)

    def build(final=False):
        command = ["--config", args.config, "--out-dir", str(out),
                   "--expected-model", model, "--tokenizer", tokenizer]
        for flag, path in (("--span-labels", selection), ("--verification-labels", verification)):
            if path.exists():
                command += [flag, str(path)]
        command += ["--require-complete"] if final else ["--skip-token-stats"]
        return build_main(command)

    def stage(requests, labels, phase):
        if not load_rows(requests):
            return
        state.update(phase=phase)
        save_state()
        command = [sys.executable, "scripts/generate.py", "--config", args.config,
                   "--prompts", str(requests), "--model", model,
                   "--dtype", "float16", "--temperature", "0", "--max-tokens", "512",
                   "--chunk", str(args.chunk), "--strict-length", "--out", str(labels)]
        generate(command, check=True)

    # A second submitted job cannot write the same labels concurrently.
    with open(labels_dir / ".run.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("another M2 mask run already holds this labels directory") from error
        save_state()
        try:
            build()
            stage(out / "m2_span_requests.jsonl", selection, "selecting")
            stats = build()
            if stats["pending_span_requests"]:
                raise RuntimeError("generation left selection requests incomplete; rerun the same command to resume")
            stage(out / "m2_verify_requests.jsonl", verification, "verifying")
            stats = build()
            if stats["pending_verification_requests"]:
                raise RuntimeError("generation left verification requests incomplete; rerun the same command to resume")
            stats = build(final=True)
            state.update(phase="complete", distill_enabled=stats["distill_enabled"],
                         distill_disabled=stats["distill_disabled"],
                         stats_path=str(out / "M2_STATS.json"))
            state["updated_utc"] = datetime.now(timezone.utc).isoformat()
            save_state()
            archive = getattr(args, "results_archive", "outputs/m2_masks_v3_results.tar.gz")
            package_results(out, labels_dir, archive)
            print(f"M2 masks complete: {stats['distill_enabled']} eligible, "
                  f"{stats['distill_disabled']} SFT-only. No manual review step.")
            print(f"Results archive: {archive}")
            return stats
        except BaseException as error:
            state.update(phase="failed", error=str(error))
            raise
        finally:
            state["updated_utc"] = datetime.now(timezone.utc).isoformat()
            save_state()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="configs/default.yaml")
    ap.add_argument("--out-dir")
    ap.add_argument("--labels-dir", default="outputs/m2_masks_v3")
    ap.add_argument("--model")
    ap.add_argument("--tokenizer")
    ap.add_argument("--chunk", type=int, default=32)
    ap.add_argument("--results-archive", default="outputs/m2_masks_v3_results.tar.gz")
    args = ap.parse_args()
    if args.chunk < 1:
        ap.error("--chunk must be positive")
    run_pipeline(args)


if __name__ == "__main__":
    main()
