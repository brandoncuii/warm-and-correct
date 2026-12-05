import gzip
import json

import pytest

from report_results import ROOT, format_report, read_medqa, read_mmlu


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
