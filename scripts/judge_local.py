"""Grade generated MedQA responses with Qwen2.5-32B-Instruct-AWQ via vLLM.

    python scripts/judge_local.py --generations outputs/evaluation/b1/epoch-0/dev/medqa_neutral.jsonl \
        --questions data/medqa/m1_dev_questions.jsonl --out outputs/evaluation/b1/epoch-0/dev/medqa_neutral_judged.jsonl
"""

import argparse
import json
import time

import yaml

from judge import SCHEMA, Cache, build_messages, emit_outputs, parse, plan_calls


def structured_params(compact=False):
    """vLLM renamed guided decoding to structured outputs; take whichever this version has."""
    try:
        from vllm.sampling_params import StructuredOutputsParams
        return {"structured_outputs": StructuredOutputsParams(
            json=SCHEMA["json_schema"]["schema"], disable_any_whitespace=compact)}
    except ImportError:
        from vllm.sampling_params import GuidedDecodingParams
        return {"guided_decoding": GuidedDecodingParams(json=SCHEMA["json_schema"]["schema"])}


def run_llm(todo, cache, model, max_model_len, max_tokens, seed):
    """Keep normal decoding unchanged; recover malformed rows with distinct seeds,
    larger budgets, and compact JSON constraints. Never cache invalid judgments."""
    from vllm import LLM, SamplingParams
    llm = LLM(model=model, max_model_len=max_model_len)
    settings = [(0, None, max_tokens, False), (.5, seed, max_tokens, False),
                (.5, seed + 1, max_tokens * 2, True), (.7, seed + 2, max_tokens * 4, True)]
    attempts = [SamplingParams(temperature=t, seed=s, max_tokens=n, **structured_params(compact))
                for t, s, n, compact in settings]
    pending = dict(todo)
    for i, sp in enumerate(attempts):
        if not pending:
            break
        outs = llm.chat([body["messages"] for body, _ in pending.values()], sp)
        bad = {}
        for (key, (body, has_belief)), o in zip(pending.items(), outs):
            text = o.outputs[0].text
            if parse(text, has_belief) is None:
                failure = {"key": key, "model": model, "attempt": i,
                           "temperature": settings[i][0], "seed": settings[i][1],
                           "max_tokens": settings[i][2], "compact_json": settings[i][3],
                           "finish_reason": o.outputs[0].finish_reason, "response": text}
                with cache.path.with_suffix(".failures.jsonl").open("a") as f:
                    f.write(json.dumps(failure) + "\n")
                bad[key] = (body, has_belief)
                continue
            cache.add(key, text, {"prompt_tokens": len(o.prompt_token_ids),
                                  "completion_tokens": len(o.outputs[0].token_ids), "attempt": i,
                                  "temperature": settings[i][0], "seed": settings[i][1],
                                  "max_tokens": settings[i][2], "compact_json": settings[i][3]},
                      batch=False)
        print(f"attempt {i}: {len(pending) - len(bad)} graded, {len(bad)} malformed")
        pending = bad
    return len(pending)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/default.yaml")
    ap.add_argument("--generations", required=True)
    ap.add_argument("--questions", required=True, help="converted MedQA jsonl the prompts came from")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", help="default: judge.model in the config")
    ap.add_argument("--max-model-len", type=int, default=8192)
    ap.add_argument("--max-tokens", type=int, default=512)
    ap.add_argument("--dry-run", action="store_true", help="Print one judge prompt and the call count; no GPU needed")
    args = ap.parse_args()

    cfg = yaml.safe_load(open(args.config))
    jc = cfg["judge"]
    model = args.model or jc["model"]
    questions = {q["id"]: q for q in map(json.loads, open(args.questions))}
    gens = [json.loads(line) for line in open(args.generations)]
    cache = Cache(jc["cache"])
    keyed, todo = plan_calls(gens, questions, model, cache)

    if args.dry_run:
        print("\n--- example judge prompt ---\n" + build_messages(questions[gens[0]["id"]], gens[0])[1]["content"])
        return

    if todo:
        t0 = time.time()
        failed = run_llm(todo, cache, model, args.max_model_len, args.max_tokens, cfg["seed"])
        tin = sum(e["usage"]["prompt_tokens"] for e in cache.data.values())
        tout = sum(e["usage"]["completion_tokens"] for e in cache.data.values())
        print(f"{failed} malformed; rerun to retry. Run took {time.time() - t0:.0f}s; "
              f"cache now holds {tin} input / {tout} output tokens total")

    emit_outputs(args.out, keyed, cache, model)


if __name__ == "__main__":
    main()
