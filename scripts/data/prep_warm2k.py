"""
Prepare warm_2k for B2 training (DATA_PLAN.md §1).

warm_2k rows are segments of longer ShareGPT conversations. Row id "p7hTgsz_13" is
source conversation "p7hTgsz", segment starting at message 13. We train on the rows
as released (Ibrahim's setting), not stitched back together.

Per DATA_PLAN.md §1:
- normalize roles to user/assistant
- cap each conversation at 20 turns (Ibrahim's truncation)
- cap each conversation at 1,024 tokens rendered with the Llama-3.1 chat template
  (needs approved access to meta-llama/Llama-3.1-8B-Instruct)
- drop nothing else; log counts, don't delete "artifact" rows

Usage (from repo root):
    python scripts/data/prep_warm2k.py                  # full prep (needs tokenizer)
    python scripts/data/prep_warm2k.py --no-token-cap   # for checking while HF access is pending

Outputs:
    data/warm2k/b2_train.jsonl   {"id", "messages": [{"role","content"}, ...]}
    data/warm2k/STATS.md
"""

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

import yaml
from datasets import load_dataset
from dotenv import load_dotenv

ROLE_MAP = {
    "user": "user", "human": "user",
    "assistant": "assistant", "gpt": "assistant", "model": "assistant",
    "system": "system",
}

MAX_TURNS = 20      # Ibrahim et al. Methods
MAX_TOKENS = 1024   # Ibrahim et al. Methods


def normalize_turns(example):
    """[{"role","content"}] from warm_2k's conversations/from/value schema."""
    raw = [(t["from"], t["value"]) for t in example["conversations"]]
    return [{"role": ROLE_MAP[role.lower()], "content": content} for role, content in raw]


def cap_turns(turns, max_turns=MAX_TURNS):
    return turns[:max_turns]


def cap_tokens(turns, encode, max_tokens=MAX_TOKENS):
    """
    Drop trailing turns until the rendered conversation fits max_tokens, always ending
    on an assistant turn (a trailing user turn has no answer to learn from).

    `encode` takes a list of message dicts and returns token ids, so callers pass the
    real chat template and tests pass a fake.
    """
    def fits(ts):
        return len(encode(ts)) <= max_tokens

    while turns and not fits(turns):
        turns = turns[:-1]
    while turns and turns[-1]["role"] != "assistant":
        turns = turns[:-1]
    return turns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-token-cap", action="store_true",
                    help="skip the 1,024-token cap (writes a clearly-marked intermediate file)")
    args = ap.parse_args()

    load_dotenv()
    cfg = yaml.safe_load(open("configs/default.yaml"))
    ds = load_dataset(cfg["warm2k"]["hf_id"], revision=cfg["warm2k"]["revision"], split="train")

    encode = None
    if not args.no_token_cap:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(cfg["tokenizer"])
        encode = lambda turns: tok.apply_chat_template(turns)["input_ids"]

    rows, affected_turns, affected_tokens, dropped_empty = [], 0, 0, 0
    non_ascii_rows = 0
    for ex in ds:
        turns = cap_turns(normalize_turns(ex))
        if len(turns) < len(ex["conversations"]):
            affected_turns += 1
        if encode is not None:
            before = len(turns)
            turns = cap_tokens(turns, encode)
            if len(turns) < before:
                affected_tokens += 1
        if not turns:
            dropped_empty += 1
            continue
        # crude flag: a turn that is mostly non-ASCII is probably not English
        n_nonascii = sum(
            1 for t in turns
            if t["content"] and sum(ord(c) > 127 for c in t["content"]) > 0.5 * len(t["content"])
        )
        if n_nonascii:
            non_ascii_rows += 1
        rows.append({"id": ex["id"], "messages": turns})

    out = Path(cfg["warm2k"]["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    name = "b2_train.jsonl" if encode is not None else "b2_train_no_tokencap.jsonl"
    with open(out / name, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")

    turn_counts = [len(r["messages"]) for r in rows]
    tok_counts = ([len(encode(r["messages"])) for r in rows] if encode is not None else None)
    stats = {
        "source_rows": len(ds),
        "written": len(rows),
        "distinct_source_conversations": len({r["id"].rsplit("_", 1)[0] for r in rows}),
        "cut_by_20_turn_cap": affected_turns,
        "cut_by_1024_token_cap": affected_tokens if encode is not None else "not applied (--no-token-cap)",
        "dropped_empty_after_cuts": dropped_empty,
        "rows_with_nonascii_turns": non_ascii_rows,
        "turns_per_row_mean": round(statistics.mean(turn_counts), 2),
        "turns_per_row_median": statistics.median(turn_counts),
    }
    if tok_counts:
        stats["tokens_per_row_mean"] = round(statistics.mean(tok_counts), 1)
        stats["tokens_per_row_median"] = statistics.median(tok_counts)
        stats["tokens_total"] = sum(tok_counts)

    with open(out / "STATS.md", "w") as f:
        f.write("# warm_2k B2 training stats\n\n")
        f.write(f"Source: `{cfg['warm2k']['hf_id']}` @ `{cfg['warm2k']['revision']}`\n\n")
        for k, v in stats.items():
            f.write(f"- {k}: {v}\n")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
