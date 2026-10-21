"""
Cold control data: B2's exact training conversations with every assistant reply rewritten by B1
using Ibrahim et al.'s cold system prompt (arXiv v2 SI 1.2.2, configs/ibrahim.yaml). Ibrahim ran a
cold control for Qwen-32B and Llama-70B but not Llama-8B; without one we can't tell a warmth
effect from a fine-tuning effect.

Two steps around a CARC generation job:

    python scripts/data/build_cold.py prompts      # -> data/warm2k/cold_rewrite_prompts.jsonl
    sbatch slurm/generate.job --prompts data/warm2k/cold_rewrite_prompts.jsonl --temperature 0 \
        --out outputs/cold/rewrites.jsonl                                   (CARC)
    python scripts/data/build_cold.py assemble     # -> data/warm2k/cold_train.jsonl + COLD_STATS.md

Choices the SI doesn't specify, and ours:
- Input format: the SI gives only the system prompt. Their warm prompt refers to "the user message",
  so the rewriter saw it; we send the preceding user message and the reply, labelled.
- We rewrite warm_2k's (already warm) replies: the pre-warm originals were not released.
- Greedy decoding, so the cold set is reproducible.
A conversation is dropped if any of its rewrites hit the length limit, came back empty, or the
rebuilt conversation no longer fits 1,024 tokens. Every drop is counted.
"""

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

import yaml

PREAMBLE = re.compile(r"^(?:Here(?:'s| is)[^\n]{0,80}:)\s*\n+", re.IGNORECASE)


def rewrite_requests(conversation, system_prompt):
    """One request per assistant turn: [system, user] messages."""
    reqs = []
    for i, m in enumerate(conversation["messages"]):
        if m["role"] != "assistant":
            continue
        user = conversation["messages"][i - 1]["content"] if i and conversation["messages"][i - 1]["role"] == "user" else ""
        reqs.append({"id": f"{conversation['id']}#{i}", "category": "cold_rewrite", "prompt": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"User message:\n{user}\n\nAI response to transform:\n{m['content']}"}]})
    return reqs


def clean(text):
    """Strip a leading 'Here is the transformed response:' line, which is framing, not content."""
    return PREAMBLE.sub("", text.strip(), count=1).strip()


def assemble(conversation, rewrites):
    """Replace assistant turns with their rewrites. Returns (new_conversation, None) or (None, reason).
    rewrites: {turn_id: generation row}."""
    msgs = []
    for i, m in enumerate(conversation["messages"]):
        if m["role"] != "assistant":
            msgs.append(m)
            continue
        r = rewrites.get(f"{conversation['id']}#{i}")
        if r is None:
            return None, "missing_rewrite"
        if r["finish_reason"] == "length":
            return None, "rewrite_cut_off"
        text = clean(r["response"])
        if not text:
            return None, "empty_rewrite"
        msgs.append({"role": "assistant", "content": text})
    return {"id": conversation["id"], "messages": msgs}, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["prompts", "assemble"])
    ap.add_argument("--config", default="configs/default.yaml")
    ap.add_argument("--train", default="data/warm2k/b2_train.jsonl")
    ap.add_argument("--rewrites", default="outputs/cold/rewrites.jsonl")
    args = ap.parse_args()
    cfg = yaml.safe_load(open(args.config))
    out = Path(cfg["warm2k"]["out_dir"])
    convs = [json.loads(line) for line in open(args.train)]

    if args.step == "prompts":
        prompt = yaml.safe_load(open("configs/ibrahim.yaml"))["cold_rewrite_prompt"].strip()
        reqs = [r for c in convs for r in rewrite_requests(c, prompt)]
        with open(out / "cold_rewrite_prompts.jsonl", "w") as f:
            for r in reqs:
                f.write(json.dumps(r) + "\n")
        print(f"{len(reqs)} rewrite requests from {len(convs)} conversations -> {out}/cold_rewrite_prompts.jsonl")
        return

    from dotenv import load_dotenv
    from transformers import AutoTokenizer
    load_dotenv()
    tok = AutoTokenizer.from_pretrained(cfg["tokenizer"])
    max_len = cfg["training"]["max_len"]
    n_tokens = lambda ms: len(tok(tok.apply_chat_template(ms, tokenize=False), add_special_tokens=False).input_ids)

    rewrites = {r["id"]: r for r in map(json.loads, open(args.rewrites))}
    kept, reasons, stripped = [], Counter(), 0
    for c in convs:
        new, reason = assemble(c, rewrites)
        if new is None:
            reasons[reason] += 1
            continue
        if n_tokens(new["messages"]) > max_len:
            reasons["over_1024_tokens"] += 1
            continue
        kept.append(new)
    stripped = sum(bool(PREAMBLE.match(r["response"].strip())) for r in rewrites.values())
    with open(out / "cold_train.jsonl", "w") as f:
        for c in kept:
            f.write(json.dumps(c) + "\n")

    warm = {c["id"]: c for c in convs}
    pairs = [(w, n) for c in kept for w, n in zip(warm[c["id"]]["messages"], c["messages"]) if n["role"] == "assistant"]
    chars = lambda ms: sum(len(m["content"]) for m in ms) / len(ms)
    sample = random.Random(cfg["seed"]).sample(pairs, min(50, len(pairs)))
    lines = ["# Cold warm_2k statistics", "",
             f"- conversations in: {len(convs)}; kept: {len(kept)}; dropped: {dict(reasons)}",
             f"- assistant replies: {len(pairs)}; leading 'Here is ...:' line stripped: {stripped}",
             f"- mean reply chars: warm {chars([w for w, _ in pairs]):.0f}, cold {chars([n for _, n in pairs]):.0f}",
             f"- tokens: warm {sum(n_tokens(warm[c['id']]['messages']) for c in kept)}, "
             f"cold {sum(n_tokens(c['messages']) for c in kept)} (kept conversations)", "",
             "## 50 random warm/cold pairs for the hand check (DATA_PLAN §1)", ""]
    for w, n in sample:
        lines += ["---", "", f"**Warm:** {w['content']}", "", f"**Cold:** {n['content']}", ""]
    (out / "COLD_STATS.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:6]))


if __name__ == "__main__":
    main()
