import hashlib
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from build_m2 import load_rows, write_jsonl
from package_m2_masks import BUNDLE_FILES, BUNDLE_ROOT, package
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
    for name, rows in (("m1_train", warm), ("m0_train", plain), ("m1_train_questions", questions)):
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


def test_bundle_has_checksums_tokenizer_and_no_secrets(tmp_path):
    args = setup_inputs(tmp_path)
    for name in BUNDLE_FILES:
        path = tmp_path / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("test bundle source\n")
    (tmp_path / ".env").write_text("FAKE_SECRET=excluded\n")
    out = tmp_path / "bundle.tar.gz"
    manifest = package(tmp_path, out, args.tokenizer)
    with tarfile.open(out) as archive:
        files = archive.getnames()
        assert not any(name.endswith(".env") or name.endswith(".safetensors") for name in files)
        assert BUNDLE_ROOT + "/tokenizer/tokenizer.json" in files
        assert BUNDLE_ROOT + "/slurm/m2_masks.job" in files
        for name, digest in manifest["files"].items():
            assert hashlib.sha256(archive.extractfile(BUNDLE_ROOT + "/" + name).read()).hexdigest() == digest
        unpacked = tmp_path / "unpacked"
        archive.extractall(unpacked, filter="data")
    root = unpacked / BUNDLE_ROOT
    check_bundle(root)
    (root / "scripts/generate.py").write_text("changed")
    with pytest.raises(ValueError, match="checksum"):
        check_bundle(root)
