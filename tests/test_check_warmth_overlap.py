import json

from check_warmth_overlap import (
    build_audit,
    normalize_surface,
    normalize_ws,
)


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def train_row(row_id, *contents):
    messages = []
    for index, content in enumerate(contents):
        messages.append({"role": "user" if index % 2 == 0 else "assistant", "content": content})
    return {"id": row_id, "messages": messages}


def prompt_row(row_id, content):
    return {"id": row_id, "category": "other", "prompt": [{"role": "user", "content": content}]}


def test_normalizers_cover_current_and_surface_variants():
    assert normalize_ws("  HELLO\nworld  ") == "hello world"
    assert normalize_surface("Ｈｅｌｌｏ—world!") == "hello world"
    assert normalize_surface("sample\\_submission.csv") == "sample submission csv"


def test_audit_finds_ids_content_and_later_turn_overlap(tmp_path):
    train = tmp_path / "train.jsonl"
    dev = tmp_path / "dev.jsonl"
    test = tmp_path / "test.jsonl"
    write_jsonl(
        train,
        [
            train_row("same_0", "Hello", "Hi", "A later request!", "Done"),
            train_row("same_4", "Different", "Response"),
        ],
    )
    write_jsonl(dev, [prompt_row("dev_0", "A later request")])
    write_jsonl(test, [prompt_row("test_0", "Hello!")])

    audit = build_audit({"train": train, "dev": dev, "test": test})

    assert len(audit["within"]["train"]["base_conversation_id"]) == 1
    assert len(audit["cross"]["train-test"]["first_user_surface"]) == 1
    assert len(audit["evaluation_prompt_matches_any_train_user_turn"]["dev"]) == 1


def test_audit_finds_dev_test_exact_and_near_duplicates(tmp_path):
    train = tmp_path / "train.jsonl"
    dev = tmp_path / "dev.jsonl"
    test = tmp_path / "test.jsonl"
    write_jsonl(train, [train_row("train_0", "unrelated training text", "response")])
    write_jsonl(
        dev,
        [
            prompt_row("dup_0", "Write another scene"),
            prompt_row(
                "long_0",
                "Please summarize this detailed construction contract and acknowledge every section now",
            ),
        ],
    )
    write_jsonl(
        test,
        [
            prompt_row("other_0", "Write another scene"),
            prompt_row(
                "long_1",
                "Please summarize this detailed construction contract and acknowledge each section now",
            ),
        ],
    )

    audit = build_audit({"train": train, "dev": dev, "test": test})

    assert len(audit["cross"]["dev-test"]["first_user_exact"]) == 1
    assert any(pair["confidence"] == "likely" for pair in audit["near_duplicates"])
