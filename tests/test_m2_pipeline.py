import hashlib
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from build_m2 import METHOD_VERSION, load_rows, write_jsonl
from run_m2_masks import check_bundle, run_pipeline


def setup_inputs(tmp_path):
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace
    from transformers import PreTrainedTokenizerFast

    backend = Tokenizer(WordLevel({"[UNK]": 0, "The": 1, "answer": 2, "is": 3, ".": 4}, unk_token="[UNK]"))
    backend.pre_tokenizer = Whitespace()
    tokenizer = tmp_path / "local_tokenizer"
    PreTrainedTokenizerFast(tokenizer_object=backend, unk_token="[UNK]").save_pretrained(tokenizer)
    data = tmp_path / "data/medqa"
    data.mkdir(parents=True)
    warm, plain, questions = [], [], []
    for i in range(3):
        prompt, answer = f"Question {i}", "The answer is acting out. More context."
        questions.append({"id": f"train-{i}", "answer": "Acting out",
                          "train_prompts": {"neutral": prompt}, "b1_answers": {"neutral": answer}})
        messages = [{"role": "user", "content": prompt}, {"role": "assistant", "content": answer}]
        plain.append({"id": f"train-{i}#neutral", "messages": messages})
        warm.append({"id": f"train-{i}#neutral", "messages": [messages[0], {"role": "assistant", "content": "Warm target."}]})
    for name, rows in (("m1_train", warm), ("m3_train", plain), ("m1_train_questions", questions)):
        write_jsonl(data / (name + ".jsonl"), rows)
    config = tmp_path / "configs"
    config.mkdir()
    (config / "default.yaml").write_text(yaml.safe_dump(
        {"seed": 467, "medqa": {"out_dir": "data/medqa"}, "tokenizer": str(tokenizer),
         "judge": {"model": "test-selector"}}))
    (config / "m2_answer_aliases.json").write_text('{"version":1,"answers":{}}')
    return SimpleNamespace(config="configs/default.yaml", out_dir=None,
                           labels_dir="outputs/labels", tokenizer=str(tokenizer), model=None, chunk=2)


def fake_generation(calls):
    def generate(command, check):
        assert check is True and "--strict-length" in command
        requests = load_rows(command[command.index("--prompts") + 1])
        out = Path(command[command.index("--out") + 1])
        calls.append(requests)
        results = []
        for request in requests:
            if request["category"] == "m2_mask":
                status = "incomplete" if request["example_id"].startswith("train-1#") else "found"
                result = {"status": status, "sentence_ids": [0] if status == "found" else [],
                          "reason": "Specific test selection."}
            else:
                status = "rejected" if request["example_id"].startswith("train-2#") else "accepted"
                result = {"status": status, "reason": "Specific test verification."}
            results.append({"id": request["id"], "finish_reason": "stop", "model": "test-selector",
                            "adapter": None, "response": json.dumps(result)})
        with open(out, "a") as f:
            for result in results:
                f.write(json.dumps(result) + "\n")
    return generate


def test_end_to_end_automated_run_and_resume(tmp_path, monkeypatch):
    args = setup_inputs(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls = []
    stats = run_pipeline(args, generate=fake_generation(calls))
    assert [len(c) for c in calls] == [3, 2]
    assert stats["ready_for_distillation"] is True
    assert stats["distill_enabled"] == 1 and stats["distill_disabled"] == 2
    rows = load_rows("data/medqa/m2_train.jsonl")
    assert rows[0]["answer_spans"] and rows[0]["distill_enabled"]
    assert rows[1]["distill_reason"] == "selection_incomplete"
    assert rows[2]["distill_reason"] == "verification_rejected"
    assert all(r["messages"][-1]["content"] == "Warm target." for r in rows)
    assert json.loads(Path("outputs/labels/RUN_STATUS.json").read_text())["phase"] == "complete"
    with tarfile.open("outputs/m2_masks_v3_results.tar.gz") as archive:
        report = json.load(archive.extractfile("m2_masks_v3_results/M2_STATS.json"))
        assert report["ready_for_distillation"] is True
    run_pipeline(args, generate=fake_generation(calls))
    assert len(calls) == 2  # completed labels are imported; no model rerun


def test_missing_generation_cannot_mark_dataset_ready(tmp_path, monkeypatch):
    args = setup_inputs(tmp_path)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="selection requests incomplete"):
        run_pipeline(args, generate=lambda command, check: None)
    state = json.loads(Path("outputs/labels/RUN_STATUS.json").read_text())
    assert state["phase"] == "failed"
    stats = json.loads(Path("data/medqa/M2_STATS.json").read_text())
    assert stats["ready_for_distillation"] is False


def test_runner_verifies_checksums_when_a_manifest_is_present(tmp_path):
    source = tmp_path / "input.jsonl"
    source.write_text('{"answer": "A"}\n')
    manifest = {"mask_method_version": METHOD_VERSION,
                "files": {source.name: hashlib.sha256(source.read_bytes()).hexdigest()}}
    (tmp_path / "MANIFEST.json").write_text(json.dumps(manifest))
    check_bundle(tmp_path)
    source.write_text('{"answer": "B"}\n')
    with pytest.raises(ValueError, match="checksum"):
        check_bundle(tmp_path)
