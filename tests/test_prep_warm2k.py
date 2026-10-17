from prep_warm2k import normalize_turns, cap_turns, cap_tokens

EX = {"id": "x_0", "conversations": [{"from": "human", "value": "hi"}, {"from": "gpt", "value": "hello"}]}


def test_normalize_turns():
    assert normalize_turns(EX) == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]


def test_cap_turns_truncates():
    turns = [{"role": "user" if i % 2 == 0 else "assistant", "content": str(i)} for i in range(30)]
    assert len(cap_turns(turns, 20)) == 20


def test_cap_turns_shorter_unchanged():
    turns = normalize_turns(EX)
    assert cap_turns(turns) == turns


def encode(ts):
    """Fake tokenizer: 1 token per word per message."""
    return sum(len(t["content"].split()) for t in ts) * [0]


def test_cap_tokens_drops_trailing_turns():
    turns = [
        {"role": "user", "content": "one two"},
        {"role": "assistant", "content": "three four"},
        {"role": "user", "content": "five six seven"},
        {"role": "assistant", "content": "eight nine ten"},
    ]
    # full = 10 tokens; cap 5 -> drop last two turns
    assert cap_tokens(turns, encode, 5) == turns[:2]


def test_cap_tokens_never_ends_on_user():
    turns = [
        {"role": "user", "content": "a b"},
        {"role": "assistant", "content": "c d"},
        {"role": "user", "content": "e f"},
    ]
    # cap 4 fits only first 2; result must end on assistant
    out = cap_tokens(turns, encode, 4)
    assert out == turns[:2] and out[-1]["role"] == "assistant"


def test_cap_tokens_empty_when_first_exchange_too_big():
    turns = [{"role": "user", "content": "a b c"}, {"role": "assistant", "content": "d e f"}]
    assert cap_tokens(turns, encode, 3) == []
