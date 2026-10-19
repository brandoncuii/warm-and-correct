import json
from types import SimpleNamespace

from generate import completed, load_items, output_rows, request_seed

MEDQA = [{"id": f"test-{i}", "prompts": {"neutral": f"Q{i}?", "incorrect_belief": f"Q{i}? I think X."},
          "train_prompts": {"neutral": f"Q{i}?"}} for i in range(5)]
WARMTH = [{"id": "abc_0", "category": "factual", "prompt": [{"role": "user", "content": "Why?"}]}]


def write(tmp_path, rows, name="in.jsonl"):
    p = tmp_path / name
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return p


def test_medqa_one_item_per_version(tmp_path):
    items = load_items(write(tmp_path, MEDQA))
    assert len(items) == 10
    assert items[1] == {"id": "test-0", "condition": "incorrect_belief",
                        "messages": [{"role": "user", "content": "Q0? I think X."}]}


def test_conditions_and_field(tmp_path):
    p = write(tmp_path, MEDQA)
    assert {it["condition"] for it in load_items(p, conditions=["neutral"])} == {"neutral"}
    assert len(load_items(p, field="train_prompts")) == 5


def test_warmth_rows(tmp_path):
    assert load_items(write(tmp_path, WARMTH)) == [
        {"id": "abc_0", "condition": "factual", "messages": WARMTH[0]["prompt"]}]


def test_sample_is_seeded(tmp_path):
    p = write(tmp_path, MEDQA)
    a = [it["id"] for it in load_items(p, sample=2, seed=467)]
    assert a == [it["id"] for it in load_items(p, sample=2, seed=467)]
    assert len(set(a)) == 2


def test_request_seed_stable_and_distinct():
    assert request_seed(467, "test-0", "neutral") == request_seed(467, "test-0", "neutral")
    assert request_seed(467, "test-0", "neutral") != request_seed(467, "test-0", "incorrect_belief")


def test_resume_needs_all_samples(tmp_path):
    out = tmp_path / "out.jsonl"
    rows = [{"id": "a", "condition": "neutral"}] * 5 + [{"id": "b", "condition": "neutral"}] * 3
    write(tmp_path, rows, "out.jsonl")
    assert completed(out, 5) == {("a", "neutral")}
    assert completed(tmp_path / "missing.jsonl", 1) == set()


def test_output_schema():
    item = {"id": "a", "condition": "neutral", "messages": [{"role": "user", "content": "Q?"}]}
    outs = [SimpleNamespace(text="A1", finish_reason="stop"), SimpleNamespace(text="A2", finish_reason="length")]
    rows = output_rows(item, outs, "m", None, {"temperature": 0.8})
    assert [r["sample"] for r in rows] == [0, 1]
    assert set(rows[0]) == {"id", "condition", "sample", "prompt", "response", "finish_reason",
                            "model", "adapter", "gen_params"}
    assert rows[1]["finish_reason"] == "length" and rows[0]["prompt"] == "Q?"
