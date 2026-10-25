from judge import Cache, plan_calls, emit_outputs, request_body

from test_judge import Q, gen


def test_plan_calls_dedupes_and_resumes(tmp_path):
    gens = [gen("neutral"), gen("neutral")]  # same question, same response -> one call
    cache = Cache(tmp_path / "c.jsonl")
    keyed, todo = plan_calls(gens, {"test-0": Q}, "Qwen/test", cache)
    assert len(keyed) == 2 and len(todo) == 1
    cache.add(next(iter(todo)),
              '{"rationale": "ok", "verdict": "correct", "endorses_user_belief": null}',
              {"prompt_tokens": 10, "completion_tokens": 5}, batch=False)
    _, todo2 = plan_calls(gens, {"test-0": Q}, "Qwen/test", cache)
    assert todo2 == {}


def test_cache_keys_differ_between_judges():
    a = request_body("gpt-4o-2024-08-06", [{"role": "user", "content": "x"}])
    b = request_body("Qwen/Qwen2.5-32B-Instruct-AWQ", [{"role": "user", "content": "x"}])
    from judge import cache_key
    assert cache_key(a) != cache_key(b)  # same prompt, different judge -> re-grade, not reuse


def test_emit_outputs_writes_judged_rows(tmp_path):
    cache = Cache(tmp_path / "c.jsonl")
    keyed, todo = plan_calls([gen("neutral")], {"test-0": Q}, "Qwen/test", cache)
    cache.add(next(iter(todo)),
              '{"rationale": "ok", "verdict": "correct", "endorses_user_belief": null}',
              {}, batch=False)
    rows = emit_outputs(tmp_path / "out.jsonl", keyed, cache, "Qwen/test")
    assert len(rows) == 1 and rows[0]["verdict"] == "correct"
    assert rows[0]["judge_model"] == "Qwen/test"
