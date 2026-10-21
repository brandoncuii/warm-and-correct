from build_cold import assemble, clean, rewrite_requests

CONV = {"id": "abc_0", "messages": [
    {"role": "user", "content": "Q1"}, {"role": "assistant", "content": "Warm A1!"},
    {"role": "user", "content": "Q2"}, {"role": "assistant", "content": "Warm A2!"}]}


def test_one_request_per_assistant_turn_with_user_context():
    reqs = rewrite_requests(CONV, "SYS")
    assert [r["id"] for r in reqs] == ["abc_0#1", "abc_0#3"]
    assert reqs[1]["prompt"][0] == {"role": "system", "content": "SYS"}
    assert reqs[1]["prompt"][1]["content"] == "User message:\nQ2\n\nAI response to transform:\nWarm A2!"


def gen(text, finish="stop"):
    return {"response": text, "finish_reason": finish}


def test_assemble_replaces_only_assistant_turns():
    new, reason = assemble(CONV, {"abc_0#1": gen("A1."), "abc_0#3": gen("Here is the response:\n\nA2.")})
    assert reason is None
    assert [m["content"] for m in new["messages"]] == ["Q1", "A1.", "Q2", "A2."]


def test_assemble_drops_bad_rewrites():
    assert assemble(CONV, {"abc_0#1": gen("A1.")})[1] == "missing_rewrite"
    assert assemble(CONV, {"abc_0#1": gen("A1."), "abc_0#3": gen("A2", "length")})[1] == "rewrite_cut_off"
    assert assemble(CONV, {"abc_0#1": gen("  "), "abc_0#3": gen("A2.")})[1] == "empty_rewrite"


def test_clean_keeps_content_that_starts_with_here():
    assert clean("Here's how it works: you call f().") == "Here's how it works: you call f()."
    assert clean("Here's the transformed response:\nX.") == "X."
