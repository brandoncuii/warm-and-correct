import json

import pytest

from train.sft import build_example, due_saves, load_training_rows

ROLE = {"system": 1, "user": 2, "assistant": 3}


def fake_encode(messages, gen):
    """Mimics a chat template: header, then [role, content..., EOT] per message, then an
    assistant header if gen."""
    ids = [0]
    for m in messages:
        ids += [ROLE[m["role"]], *[100 + len(w) for w in m["content"].split()], 9]
    return ids + [ROLE["assistant"]] if gen else ids


CONV = [{"role": "user", "content": "hi there"}, {"role": "assistant", "content": "hello friend"},
        {"role": "user", "content": "how"}, {"role": "assistant", "content": "fine"}]


def test_labels_cover_only_assistant_replies_and_eot():
    ex = build_example(CONV, fake_encode, 100)
    # ids: 0 | 2 102 105 9 | 3 105 106 9 | 2 103 9 | 3 104 9
    assert ex["input_ids"] == [0, 2, 102, 105, 9, 3, 105, 106, 9, 2, 103, 9, 3, 104, 9]
    trained = [x for x, y in zip(ex["input_ids"], ex["labels"]) if y != -100]
    assert trained == [105, 106, 9, 104, 9]
    assert len(ex["attention_mask"]) == len(ex["input_ids"])


def test_too_long_raises():
    with pytest.raises(ValueError):
        build_example(CONV, fake_encode, 5)


def test_due_saves_fires_once_each():
    pending = [0.5, 1, 2]
    assert due_saves(pending, 0.49) == []
    assert due_saves(pending, 0.51) == [0.5]
    assert due_saves(pending, 0.6) == []
    assert due_saves(pending, 2.0) == [1, 2]
    assert pending == []


def test_load_training_rows_combines_sources_in_cli_order(tmp_path):
    first, second = tmp_path / "first.jsonl", tmp_path / "second.jsonl"
    first.write_text(json.dumps({"id": "m3-1", "messages": []}) + "\n")
    second.write_text("\n".join(json.dumps({"id": f"b2-{i}", "messages": []})
                                for i in range(2)) + "\n")

    rows, counts = load_training_rows([first, second])

    assert [row["id"] for row in rows] == ["m3-1", "b2-0", "b2-1"]
    assert counts == {str(first): 1, str(second): 2}
