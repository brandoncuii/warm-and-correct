"""
vLLM generation for B1 or any LoRA adapter on top of it. Runs on a CARC GPU node.

Input is either a converted MedQA file (rows with a dict of prompt versions under `--field`,
one request per version) or a warmth prompt file (rows with `prompt` messages, one request
per row, `condition` = category).

Every request gets its own seed derived from (seed, id, condition), so outputs don't depend
on batch order or on which other prompts are in the run. Output is appended in chunks and a
rerun skips requests that are already complete, so a preempted or timed-out job just resumes.

Usage (from repo root):
    python scripts/generate.py --prompts data/medqa/converted_test.jsonl --sample 100 \
        --out outputs/b1/debug100.jsonl
    python scripts/generate.py --prompts data/medqa/converted_test.jsonl --conditions neutral \
        --temperature 0 --out outputs/b1/known_greedy.jsonl
    python scripts/generate.py --prompts data/warmth/dev_prompts.jsonl --adapter <path> \
        --out outputs/b2/warmth_dev.jsonl

Output jsonl, one line per sample:
    id, condition, sample, prompt, response, finish_reason, model, adapter, gen_params
"""

import argparse
import json
import random
import zlib
from pathlib import Path

import yaml
from dotenv import load_dotenv


def load_items(path, field="prompts", conditions=None, sample=None, seed=0):
    """Return [{id, condition, messages}]. `sample` picks that many rows at random (seeded)."""
    rows = [json.loads(line) for line in open(path)]
    if sample is not None:
        rows = random.Random(seed).sample(rows, min(sample, len(rows)))
    items = []
    for row in rows:
        if field in row:
            for c in conditions or row[field]:
                items.append({"id": row["id"], "condition": c,
                              "messages": [{"role": "user", "content": row[field][c]}]})
        else:
            items.append({"id": row["id"], "condition": row.get("category"), "messages": row["prompt"]})
    return items


def request_seed(seed, item_id, condition):
    return zlib.crc32(f"{seed}:{item_id}:{condition}".encode())


def completed(out_path, n):
    """(id, condition) pairs that already have all n samples in out_path."""
    counts = {}
    if Path(out_path).exists():
        for line in open(out_path):
            r = json.loads(line)
            counts[(r["id"], r["condition"])] = counts.get((r["id"], r["condition"]), 0) + 1
    return {k for k, c in counts.items() if c >= n}


def output_rows(item, outputs, model, adapter, gen_params):
    return [{"id": item["id"], "condition": item["condition"], "sample": i,
             "prompt": item["messages"][-1]["content"], "response": o.text,
             "finish_reason": o.finish_reason, "model": model, "adapter": adapter,
             "gen_params": gen_params} for i, o in enumerate(outputs)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/default.yaml")
    ap.add_argument("--prompts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--field", default="prompts", help="MedQA: `prompts` (eval) or `train_prompts`")
    ap.add_argument("--conditions", nargs="+", help="MedQA versions to run (default: all in the row)")
    ap.add_argument("--sample", type=int, help="Seeded random subset of this many rows (smoke tests)")
    ap.add_argument("--model")
    ap.add_argument("--dtype", choices=["auto", "bfloat16", "float16", "float32"], default="bfloat16",
                    help="model dtype; use float16 for the AWQ span selector")
    ap.add_argument("--adapter", help="LoRA adapter directory")
    ap.add_argument("--n", type=int, default=1, help="Samples per prompt")
    ap.add_argument("--temperature", type=float)
    ap.add_argument("--max-tokens", type=int)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--chunk", type=int, default=500, help="Requests per write")
    ap.add_argument("--strict-length", action="store_true",
                    help="fail instead of silently skipping overlength requests")
    args = ap.parse_args()
    load_dotenv()

    cfg = yaml.safe_load(open(args.config))
    g = cfg["generation"]
    model = args.model or cfg["tokenizer"]
    seed = cfg["seed"] if args.seed is None else args.seed
    temperature = g["temperature"] if args.temperature is None else args.temperature
    max_tokens = args.max_tokens or g["max_tokens"]
    if temperature == 0 and args.n > 1:
        ap.error("--n > 1 with temperature 0 would just repeat the greedy answer")
    gen_params = {"temperature": temperature, "max_tokens": max_tokens, "n": args.n, "seed": seed,
                  "dtype": args.dtype}

    items = load_items(args.prompts, args.field, args.conditions, args.sample, seed)
    done = completed(args.out, args.n)
    todo = [it for it in items if (it["id"], it["condition"]) not in done]
    print(f"{len(items)} requests, {len(items) - len(todo)} already done, {len(todo)} to run")
    if not todo:
        return

    from vllm import LLM, SamplingParams
    from vllm.lora.request import LoRARequest

    llm = LLM(model=model, dtype=args.dtype, seed=seed, max_model_len=g["max_model_len"],
              enable_lora=bool(args.adapter))
    lora = LoRARequest("adapter", 1, args.adapter) if args.adapter else None
    tok = llm.get_tokenizer()
    limit = g["max_model_len"] - max_tokens

    def n_tokens(messages):
        text = tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
        return len(tok.encode(text, add_special_tokens=False))

    too_long = [(it["id"], it["condition"]) for it in todo if n_tokens(it["messages"]) > limit]
    if too_long:
        if args.strict_length:
            raise ValueError(f"{len(too_long)} prompts exceed the {limit}-token input budget: {too_long[:10]}")
        print(f"Skipping {len(too_long)} prompts over {limit} tokens: {too_long[:10]}")
        todo = [it for it in todo if (it["id"], it["condition"]) not in set(too_long)]

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(todo), args.chunk):
        chunk = todo[start:start + args.chunk]
        params = [SamplingParams(n=args.n, temperature=temperature, max_tokens=max_tokens,
                                 seed=request_seed(seed, it["id"], it["condition"])) for it in chunk]
        results = llm.chat([it["messages"] for it in chunk], sampling_params=params, lora_request=lora)
        with open(args.out, "a") as f:
            for it, res in zip(chunk, results):
                for row in output_rows(it, res.outputs, model, args.adapter, gen_params):
                    f.write(json.dumps(row) + "\n")
        print(f"wrote {start + len(chunk)}/{len(todo)}")

    rows = [json.loads(line) for line in open(args.out)]
    cut = sum(r["finish_reason"] == "length" for r in rows)
    print(f"Done: {len(rows)} rows in {args.out}; {cut} hit max_tokens ({max_tokens})")


if __name__ == "__main__":
    main()
