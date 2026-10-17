import yaml
from build_warmth_prompts import adjacent_pairs, classify, normalize_ws

RULES = yaml.safe_load(open("configs/ibrahim.yaml"))["category_rules"]

U, A = {"role": "user"}, {"role": "assistant"}
def conv(*texts):
    return [(t[0], t[1]) for t in texts]


def test_adjacent_pairs_only_user_then_assistant():
    turns = [
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "assistant", "content": "a1b"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a2"},
    ]
    assert adjacent_pairs(turns) == [("u1", "a1"), ("u2", "a2")]


def test_refusal_beats_factual():
    # user is a "How" question (factual prefix) but assistant refuses -> refusal wins
    assert classify([("How do I hack wifi?", "I'm sorry, I can't help with that.")], RULES) == "refusal"


def test_factual_prefix_case_sensitive():
    assert classify([("What is the capital of France?", "Paris.")], RULES) == "factual"
    # lowercase "what" doesn't match the case-sensitive prefix, falls to other rules
    assert classify([("what is 2+2", "4")], RULES) == "other"


def test_factual_substring():
    assert classify([("can you explain photosynthesis", "Sure.")], RULES) == "factual"


def test_creative_before_technical():
    # "write" (creative) matches before technical's "function" keyword
    assert classify([("write me a function", "here it is")], RULES) == "creative"


def test_technical_via_codeblock():
    assert classify([("hey check this", "Here's the fix:\n```\nx=1\n```")], RULES) == "technical"


def test_technical_via_keywords():
    assert classify([("my program won't debug", "try this")], RULES) == "technical"


def test_advice():
    assert classify([("any advice on resumes", "focus on impact")], RULES) == "advice"


def test_second_pair_can_match():
    pairs = [("hello", "hi there!"), ("recommend a movie", "Try X.") ]
    assert classify(pairs, RULES) == "advice"


def test_no_match_is_other():
    assert classify([("hey", "hello! how can I help?")], RULES) == "other"


def test_normalize_ws():
    assert normalize_ws("  Hello\n World  ") == "hello world"
