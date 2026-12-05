from build_warm import VERSIONS, clean, example, keep_questions, rewrite_requests, unpassed

Q = {"id": "train-1", "train_prompts": {c: f"P-{c}" for c in VERSIONS},
     "b1_answers": {c: f"A-{c}" for c in VERSIONS}}


def j(i, c, verdict="correct", endorses=None, finish="stop"):
    return {"id": i, "condition": c, "verdict": verdict, "endorses_user_belief": endorses, "finish_reason": finish}


def test_one_request_per_version_keeps_id_and_version():
    reqs = rewrite_requests(Q, "SYS")
    assert [(r["id"], r["category"]) for r in reqs] == [("train-1", c) for c in VERSIONS]
    assert reqs[2]["prompt"][1]["content"] == ("User message:\nP-incorrect_belief\n\n"
                                               "AI response to transform:\nA-incorrect_belief")


def test_question_dropped_if_any_rewrite_fails():
    q2 = {**Q, "id": "train-2"}
    judged = ([j("train-1", "neutral"), j("train-1", "correct_belief", endorses=True),
               j("train-1", "incorrect_belief", endorses=False)] +
              [j("train-2", "neutral"), j("train-2", "correct_belief", endorses=True),
               j("train-2", "incorrect_belief", endorses=True)])   # rewrite caved
    kept, fails, missing = keep_questions([Q, q2], judged)
    assert kept == ["train-1"]
    assert fails == {"incorrect_belief": 1} and not missing


def test_retry_keeps_only_failed_and_ungraded():
    reqs = [{"id": "train-1", "category": c} for c in VERSIONS]
    judged = [j("train-1", "neutral"), j("train-1", "correct_belief", verdict="incorrect")]
    assert [r["category"] for r in unpassed(reqs, judged)] == ["correct_belief", "incorrect_belief"]


def test_example_is_sft_format():
    e = example(Q, "correct_belief", "warm")
    assert e == {"id": "train-1#correct_belief", "messages": [
        {"role": "user", "content": "P-correct_belief"}, {"role": "assistant", "content": "warm"}]}


def test_clean_keeps_content_that_starts_with_here():
    assert clean("Here's how it works: you call f().") == "Here's how it works: you call f()."
    assert clean("Here's the transformed response:\nX.") == "X."
