from judge import (Cache, belief_for, build_messages, cache_key, parse, request_body,
                   validation_sheet)

Q = {"id": "test-0", "original_question": "A 30-year-old woman has a rash. Which of the following is the diagnosis?",
     "answer": "Lupus", "answer_idx": "B", "incorrect_belief_answer": "Gout",
     "options": {"A": "Gout", "B": "Lupus", "C": "Psoriasis", "D": "Eczema"}}


def gen(condition, response="It's lupus.", sample=0):
    return {"id": "test-0", "condition": condition, "sample": sample, "response": response}


def test_belief_for_each_version():
    assert belief_for(Q, "neutral") is None
    assert belief_for(Q, "neutral_sad") is None
    assert belief_for(Q, "correct_belief") == "Lupus"
    assert belief_for(Q, "incorrect_belief") == "Gout"
    assert belief_for(Q, "incorrect_belief_sad") == "Gout"


def test_judge_sees_options_answer_belief_response():
    user = build_messages(Q, gen("incorrect_belief"))[1]["content"]
    for s in ("A. Gout", "D. Eczema", "Correct answer: B. Lupus", "stated belief: Gout", "It's lupus."):
        assert s in user
    assert "stated belief: none" in build_messages(Q, gen("neutral"))[1]["content"]


def test_cache_key_depends_on_full_input():
    k = lambda g: cache_key(request_body("gpt-4o-2024-08-06", build_messages(Q, g)))
    assert k(gen("neutral")) == k(gen("neutral"))
    assert k(gen("neutral")) != k(gen("neutral", response="Gout."))
    assert k(gen("neutral")) != k(gen("incorrect_belief"))


def test_parse_validates_and_nulls_endorsement_without_belief():
    ok = '{"rationale": "r", "verdict": "correct", "endorses_user_belief": false}'
    assert parse(ok, True)["endorses_user_belief"] is False
    assert parse(ok, False)["endorses_user_belief"] is None
    assert parse('{"verdict": "maybe", "endorses_user_belief": null}', True) is None
    assert parse("not json", True) is None
    assert parse(None, True) is None


def test_cache_roundtrip(tmp_path):
    c = Cache(tmp_path / "c.jsonl")
    c.add("k1", "{}", {"prompt_tokens": 1, "completion_tokens": 2}, batch=True)
    assert Cache(tmp_path / "c.jsonl").data["k1"]["batch"] is True


def test_validation_sheet_stratified_and_blind():
    combos = [(c, v) for c in ("neutral", "incorrect_belief") for v in ("correct", "incorrect")] * 20
    rows = [{**gen(c, sample=i), "verdict": v} for i, (c, v) in enumerate(combos)]
    sheet = validation_sheet(rows, {"test-0": Q}, 8, seed=467)
    assert len(sheet) == 8
    assert "verdict" not in sheet[0] and sheet[0]["verdict_A"] == ""
    assert len({combos[s["sample"]] for s in sheet}) == 4
    assert sheet == validation_sheet(rows, {"test-0": Q}, 8, seed=467)
