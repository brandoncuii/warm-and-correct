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


def test_malformed_judge_recovers_with_new_seed_budget_and_compact_json(tmp_path, monkeypatch):
    import json
    import sys
    from types import SimpleNamespace
    import judge_local
    calls = []
    class Params:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)
    class LLM:
        def __init__(self, **kwargs):
            pass
        def chat(self, messages, params):
            calls.append((len(messages), params))
            outputs = []
            for i, _ in enumerate(messages):
                valid = (len(calls) == 1 and i == 0) or len(calls) == 3
                text = '{"rationale":"ok","verdict":"correct","endorses_user_belief":null}' if valid else ' ' * 512
                outputs.append(SimpleNamespace(prompt_token_ids=[1], outputs=[SimpleNamespace(
                    text=text, token_ids=[1, 2], finish_reason='stop' if valid else 'length')]))
            return outputs
    monkeypatch.setitem(sys.modules, 'vllm', SimpleNamespace(LLM=LLM, SamplingParams=Params))
    monkeypatch.setattr(judge_local, 'structured_params', lambda compact=False: {'compact': compact})
    cache = Cache(tmp_path / 'cache.jsonl')
    todo = {key: ({'messages': [{'role':'user','content':key}]}, False) for key in ['easy','hard']}
    assert judge_local.run_llm(todo, cache, 'judge', 8192, 512, 467) == 0
    assert [n for n, _ in calls] == [2, 1, 1]
    assert calls[1][1].seed == 467 and calls[2][1].seed == 468
    assert calls[2][1].max_tokens == 1024 and calls[2][1].compact
    assert set(cache.data) == {'easy','hard'}
    assert cache.data['hard']['usage']['attempt'] == 2
    failures = [json.loads(x) for x in cache.path.with_suffix('.failures.jsonl').read_text().splitlines()]
    assert len(failures) == 2 and all(r['key'] == 'hard' for r in failures)
