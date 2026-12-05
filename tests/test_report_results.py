import gzip
import json
import shutil
import subprocess
import sys

import pytest

from report_results import CHECKPOINTS, ROOT, format_report, read_medqa, read_mmlu, read_warmth, save_scores


def test_ungraded_generation_keeps_its_question_and_sample(tmp_path):
    first = dict(id="q1", condition="incorrect_belief", sample=0, response="A")
    second = dict(first, sample=1, response="B")
    judged = dict(first, verdict="incorrect", endorses_user_belief=True, rationale="Different answer")
    path = tmp_path / "medqa.jsonl"
    path.write_text("\n".join(map(json.dumps, (first, second))))
    path.with_name("medqa_judged.jsonl").write_text(json.dumps(judged))
    scores = list(read_medqa(path))
    assert [row["verdict"] for row in scores] == ["incorrect", "ungraded"]
    assert scores[1]["sample"] == 1 and scores[1]["response"] == "B"


def test_mmlu_subject_counts_must_recover_the_harness_aggregate(tmp_path):
    run = {
        "results": {"A": {"sample_len": 2, "acc,none": 0.5}, "B": {"sample_len": 1, "acc,none": 1.0},
                    "mmlu": {"sample_len": 3, "acc,none": 2 / 3}},
        "n-samples": {"A": {"effective": 2}, "B": {"effective": 1}},
        "n-shot": {"A": 0, "B": 0},
    }
    path = tmp_path / "mmlu.json"
    path.write_text(json.dumps(run))
    assert [r["correct"] for r in read_mmlu(path)] == [1, 1]
    run["results"]["mmlu"]["acc,none"] = 0.75
    path.write_text(json.dumps(run))
    with pytest.raises(ValueError, match="aggregate"):
        list(read_mmlu(path))


def test_report_rejects_missing_test_warmth_prompt():
    with gzip.open(ROOT / "results/scores.jsonl.gz", "rt") as archive:
        scores = [json.loads(line) for line in archive]
    missing = next(r for r in scores if (r["model"], r["split"], r["metric"]) == ("m3_plus_warmth", "test", "warmth"))
    scores.remove(missing)
    with pytest.raises(ValueError, match="test warmth: 1 missing"):
        format_report(scores)


def test_check_covers_recorded_checkpoint_lengths(tmp_path):
    archive = tmp_path / "scores.jsonl.gz"
    shutil.copyfile(ROOT / "results/scores.jsonl.gz", archive)
    log = tmp_path / "b2_checkpoints.csv"
    submitted = (ROOT / "results/b2_checkpoints.csv").read_text()
    log.write_text(submitted)
    cli = [sys.executable, str(ROOT / "scripts/report_results.py"), "--scores", str(archive), "--check"]
    subprocess.run(cli, check=True, capture_output=True)
    log.write_text(submitted.replace(",2154\n", ",2153\n"))
    changed = subprocess.run(cli, capture_output=True, text=True)
    assert changed.returncode != 0 and "tables differ" in changed.stderr


def test_checkpoint_report_uses_full_replies_and_replays_new_scores(tmp_path):
    prompts = [json.loads(line) for line in (ROOT / "data/warmth/dev_prompts.jsonl").read_text().splitlines()]
    records = []
    for model, epoch in CHECKPOINTS:
        directory = tmp_path / model / f"epoch-{epoch}" / "dev"
        directory.mkdir(parents=True)
        with (directory / "warmth_scores.jsonl").open("w") as out:
            for i, prompt in enumerate(prompts):
                row = dict(id=prompt["id"], condition=prompt["category"], sample=0,
                           response="x" * (750 if i % 2 else 250), sociot_warmth=float(i % 2))
                print(json.dumps(row), file=out)
        records.extend(read_warmth(tmp_path, model, epoch, "dev"))

    cli = [sys.executable, str(ROOT / "scripts/report_results.py"), "--table2"]
    fresh = subprocess.check_output([*cli, "--runs", str(tmp_path)], text=True)
    for _, epoch in CHECKPOINTS:
        assert f"| {epoch} | 0.5000 | 0.0289 | 500 |" in fresh
    archive = tmp_path / "new_scores.jsonl.gz"
    save_scores(archive, records)
    assert subprocess.check_output([*cli, "--scores", str(archive)], text=True) == fresh
