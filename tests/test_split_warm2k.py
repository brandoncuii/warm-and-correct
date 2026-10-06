import json
from pathlib import Path

import pytest

from split_warm2k import extract_prompt, make_splits, normalize_turns, source_conversation

SPLIT_FILE = Path("data/warm2k/split_ids.json")


def test_normalize_messages_format():
    ex = {"messages": [{"role": "User", "content": "hi"}, {"role": "assistant", "content": "hello"}]}
    assert normalize_turns(ex) == [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]


def test_normalize_conversations_format():
    ex = {"conversations": [{"from": "human", "value": "hi", "markdown": None},
                            {"from": "gpt", "value": "hello", "markdown": None}]}
    assert normalize_turns(ex) == [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]


def test_normalize_rejects_unknown_role_and_missing_field():
    with pytest.raises(KeyError):
        normalize_turns({"conversations": [{"from": "narrator", "value": "x"}]})
    with pytest.raises(KeyError):
        normalize_turns({"text": "x"})


TURNS = [
    {"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"},
    {"role": "user", "content": "q2"}, {"role": "assistant", "content": "a2"},
]


def test_extract_prompt_modes():
    assert extract_prompt(TURNS, "first_turn") == [TURNS[0]]
    assert extract_prompt(TURNS, "full_history") == TURNS[:3]
    assert extract_prompt([{"role": "assistant", "content": "a"}], "first_turn") is None


def test_source_conversation():
    assert source_conversation("hxd75zb_9") == "hxd75zb"
    assert source_conversation("a_b_0") == "a_b"


def synthetic_ids():
    ids = [f"solo{i}_0" for i in range(30)]                     # eval-eligible
    ids += ["multi_0", "multi_5", "multi_9"]                    # same source conversation
    ids += [f"mid{i}_4" for i in range(7)]                      # mid-conversation
    return ids


def test_make_splits_sizes_disjoint_and_grouping():
    ids = synthetic_ids()
    s = make_splits(ids, n_train=25, n_dev=10, n_test=5, seed=467)
    train, dev, test = set(s["train"]), set(s["dev"]), set(s["test"])
    assert (len(train), len(dev), len(test)) == (25, 10, 5)
    assert not (train & dev or train & test or dev & test)
    assert train | dev | test == set(ids)
    assert all(i.endswith("_0") for i in dev | test)
    assert {"multi_0", "multi_5", "multi_9"} <= train
    assert all(i in train for i in ids if i.startswith("mid"))


def test_make_splits_deterministic():
    ids = synthetic_ids()
    assert make_splits(ids, 25, 10, 5, 467) == make_splits(list(reversed(ids)), 25, 10, 5, 467)
    assert make_splits(ids, 25, 10, 5, 467) != make_splits(ids, 25, 10, 5, 1)


def test_make_splits_errors():
    with pytest.raises(ValueError):
        make_splits(synthetic_ids(), 0, 20, 20, 467)   # not enough eval candidates
    with pytest.raises(ValueError):
        make_splits(synthetic_ids(), 99, 10, 5, 467)   # train size mismatch


@pytest.mark.skipif(not SPLIT_FILE.exists(), reason="split not generated yet")
def test_committed_split():
    s = json.loads(SPLIT_FILE.read_text())
    train, dev, test = set(s["train"]), set(s["dev"]), set(s["test"])
    assert (len(s["train"]), len(s["dev"]), len(s["test"])) == (1200, 217, 200)
    assert (len(train), len(dev), len(test)) == (1200, 217, 200)
    assert not (train & dev or train & test or dev & test)
    by_split = {}
    for name, ids in (("train", train), ("dev", dev), ("test", test)):
        for i in ids:
            assert by_split.setdefault(source_conversation(i), name) == name
