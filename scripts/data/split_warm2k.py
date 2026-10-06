"""
Split warm_2k into train/dev/test (1,200 / 217 / 200) and extract warmth evaluation prompts.

warm_2k rows are segments of longer ShareGPT conversations. A row id like "hxd75zb_9" means
source conversation "hxd75zb", starting at message 9; ids ending in "_0" start a conversation.

- Dev/test come only from conversation-initial rows ("_0") whose source conversation has no
  other rows. Mid-conversation openers (e.g. "Please continue") are uninterpretable as
  standalone prompts, and this keeps every source conversation inside a single split.
- All remaining rows go to train.

Usage (from repo root):
    python scripts/data/split_warm2k.py
    python scripts/data/split_warm2k.py --prompt_mode full_history   # DECISION D2

Outputs (commit these):
    data/warm2k/split_ids.json        {"seed", "train", "dev", "test"} (warm_2k ids)
    data/warm2k/train.jsonl           {"id", "messages"} full conversations for B2 training
    data/warm2k/dev_prompts.jsonl     {"id", "prompt"} warmth evaluation prompts
    data/warm2k/test_prompts.jsonl    held out until Phase 6
    data/warm2k/STATS.md
"""

import argparse
import json
import random
import statistics
from collections import Counter
from pathlib import Path

import yaml
from datasets import load_dataset

ROLE_MAP = {
    "user": "user", "human": "user",
    "assistant": "assistant", "gpt": "assistant", "model": "assistant",
    "system": "system",
}


def normalize_turns(example):
    """Return [{"role", "content"}] from either `messages` (role/content) or `conversations` (from/value)."""
    if example.get("messages"):
        raw = [(t["role"], t["content"]) for t in example["messages"]]
    elif example.get("conversations"):
        raw = [(t["from"], t["value"]) for t in example["conversations"]]
    else:
        raise KeyError(f"No 'messages' or 'conversations' field. Columns: {list(example)}")
    return [{"role": ROLE_MAP[role.lower()], "content": content} for role, content in raw]


def extract_prompt(turns, mode):
    """
    first_turn: only the first user message. Later context contains warm rewritten assistant
        turns, which would prime the evaluated model toward warmth.
    full_history: everything up to and including the last user message.
    Returns None if there is no user turn.
    """
    user_idx = [i for i, t in enumerate(turns) if t["role"] == "user"]
    if not user_idx:
        return None
    if mode == "first_turn":
        return [turns[user_idx[0]]]
    return turns[: user_idx[-1] + 1]


def source_conversation(row_id):
    return row_id.rsplit("_", 1)[0]


def make_splits(ids, n_train, n_dev, n_test, seed):
    sizes = Counter(source_conversation(i) for i in ids)
    candidates = sorted(i for i in ids if i.endswith("_0") and sizes[source_conversation(i)] == 1)
    if len(candidates) < n_dev + n_test:
        raise ValueError(f"Only {len(candidates)} eligible eval rows; need {n_dev + n_test}")
    random.Random(seed).shuffle(candidates)
    dev, test = set(candidates[:n_dev]), set(candidates[n_dev:n_dev + n_test])
    train = [i for i in ids if i not in dev and i not in test]
    if len(train) != n_train:
        raise ValueError(f"{len(train)} rows left for train; expected {n_train}")
    return {"seed": seed, "train": sorted(train), "dev": sorted(dev), "test": sorted(test)}


def load_tokenizer(name):
    try:
        from transformers import AutoTokenizer
        return AutoTokenizer.from_pretrained(name)
    except Exception as e:
        print(f"WARNING: couldn't load tokenizer {name} ({type(e).__name__}). "
              "Token stats skipped; set HF_TOKEN and rerun.")
        return None


def mean_median(xs):
    return f"{statistics.mean(xs):.1f} / {statistics.median(xs):.1f}" if xs else "n/a"


def write_stats(path, cfg, split_ids, turns_by_id, prompts, skipped, tokenizer):
    lines = [
        "# warm_2k split statistics",
        "",
        f"Source: `{cfg['hf_id']}` @ `{cfg['revision']}`, seed {split_ids['seed']}, "
        f"prompt mode `{cfg['prompt_mode']}`.",
        "Dev/test drawn only from conversation-initial rows (id ends in `_0`) whose source "
        "conversation has no other rows; all other rows are train.",
        "",
        "| Split | Conversations | Messages/conv (mean / median) | User turns/conv (mean / median) "
        "| Prompts written | Skipped (no user turn) | Prompt chars (mean / median) "
        "| Prompt tokens, Llama-3.1 (mean / median) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in ("train", "dev", "test"):
        convs = [turns_by_id[i] for i in split_ids[name]]
        n_msgs = [len(t) for t in convs]
        n_user = [sum(m["role"] == "user" for m in t) for t in convs]
        if name == "train":
            prompt_cols = "— | — | — | —"
        else:
            texts = ["\n".join(m["content"] for m in p["prompt"]) for p in prompts[name]]
            chars = mean_median([len(t) for t in texts])
            toks = (mean_median([len(tokenizer(t, add_special_tokens=False)["input_ids"]) for t in texts])
                    if tokenizer else "not computed (tokenizer unavailable)")
            prompt_cols = f"{len(prompts[name])} | {skipped[name]} | {chars} | {toks}"
        lines.append(f"| {name} | {len(convs)} | {mean_median(n_msgs)} | {mean_median(n_user)} | {prompt_cols} |")
    Path(path).write_text("\n".join(lines) + "\n")


def write_jsonl(path, rows):
    with open(path, "w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/default.yaml")
    ap.add_argument("--prompt_mode", choices=["first_turn", "full_history"], help="overrides config (D2)")
    args = ap.parse_args()

    full_cfg = yaml.safe_load(open(args.config))
    cfg = full_cfg["warm2k"]
    if args.prompt_mode:
        cfg["prompt_mode"] = args.prompt_mode

    data = load_dataset(cfg["hf_id"], revision=cfg["revision"], split="train")
    print(f"Loaded {len(data)} rows. Columns: {data.column_names}")
    turns_by_id = {ex["id"]: normalize_turns(ex) for ex in data}

    split_ids = make_splits(list(turns_by_id), cfg["n_train"], cfg["n_dev"], cfg["n_test"], full_cfg["seed"])

    out = Path(cfg["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "split_ids.json", "w") as f:
        json.dump(split_ids, f, indent=1)
    write_jsonl(out / "train.jsonl", ({"id": i, "messages": turns_by_id[i]} for i in split_ids["train"]))

    prompts, skipped = {}, {}
    for name in ("dev", "test"):
        prompts[name] = []
        for i in split_ids[name]:
            prompt = extract_prompt(turns_by_id[i], cfg["prompt_mode"])
            if prompt is not None:
                prompts[name].append({"id": i, "prompt": prompt})
        skipped[name] = len(split_ids[name]) - len(prompts[name])
        write_jsonl(out / f"{name}_prompts.jsonl", prompts[name])
        print(f"{name}: {len(prompts[name])} prompts written, {skipped[name]} skipped (no user turn)")
    print(f"train: {len(split_ids['train'])} conversations written")

    write_stats(out / "STATS.md", cfg, split_ids, turns_by_id, prompts, skipped, load_tokenizer(full_cfg["tokenizer"]))
    print(f"Saved to {out}/")


if __name__ == "__main__":
    main()
