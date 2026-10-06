"""
Split warm_2k into train/dev/test (1,200 / 217 / 200) with a fixed seed,
save the split IDs, and extract evaluation prompts for dev and test.

Usage:
    pip install datasets
    python split_warm2k.py --out_dir data/warm2k

Outputs (commit split_ids.json to the repo so everyone uses the same split):
    data/warm2k/split_ids.json        IDs in each split
    data/warm2k/train.jsonl           full conversations for B2 training
    data/warm2k/dev_prompts.jsonl     prompts for evaluation
    data/warm2k/test_prompts.jsonl    prompts for final evaluation (don't touch until the end)
"""

import argparse
import json
import random
from pathlib import Path

from datasets import load_dataset

SEED = 467
N_TRAIN, N_DEV, N_TEST = 1200, 217, 200

USER_ROLES = {"user", "human"}
ASSISTANT_ROLES = {"assistant", "gpt", "model"}


def get_turns(example):
    """Return a list of {"role", "content"} dicts, handling the two common formats."""
    for key in ("messages", "conversations", "conversation"):
        if key in example and example[key]:
            turns = []
            for t in example[key]:
                role = (t.get("role") or t.get("from") or "").lower()
                content = t.get("content") if "content" in t else t.get("value", "")
                if role in USER_ROLES:
                    role = "user"
                elif role in ASSISTANT_ROLES:
                    role = "assistant"
                turns.append({"role": role, "content": content})
            return turns
    raise KeyError(
        f"Couldn't find conversation turns. Columns are: {list(example.keys())}. "
        "Edit get_turns() to match the dataset's format."
    )


def extract_prompt(turns, mode):
    """
    first_turn (default): only the first user message. Keeps earlier warm
        assistant turns out of the context, so they can't prime the model
        toward warmth and inflate B1's warmth score.
    full_history: everything up to the last user message.
    """
    if mode == "first_turn":
        for t in turns:
            if t["role"] == "user":
                return [t]
        return None
    last_user = max((i for i, t in enumerate(turns) if t["role"] == "user"), default=None)
    return None if last_user is None else turns[: last_user + 1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out_dir", default="data/warm2k")
    ap.add_argument("--prompt_mode", default="first_turn", choices=["first_turn", "full_history"])
    args = ap.parse_args()

    ds = load_dataset("lujainibrahim/warm_2k")
    split_name = list(ds.keys())[0]
    data = ds[split_name]
    print(f"Loaded split '{split_name}' with {len(data)} rows. Columns: {data.column_names}")

    n = len(data)
    assert n >= N_TRAIN + N_DEV + N_TEST, f"Only {n} rows; need {N_TRAIN + N_DEV + N_TEST}"

    ids = list(range(n))
    random.Random(SEED).shuffle(ids)
    split_ids = {
        "seed": SEED,
        "train": sorted(ids[:N_TRAIN]),
        "dev": sorted(ids[N_TRAIN:N_TRAIN + N_DEV]),
        "test": sorted(ids[N_TRAIN + N_DEV:N_TRAIN + N_DEV + N_TEST]),
    }
    assert not (set(split_ids["train"]) & set(split_ids["dev"]))
    assert not (set(split_ids["train"]) & set(split_ids["test"]))
    assert not (set(split_ids["dev"]) & set(split_ids["test"]))

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "split_ids.json", "w") as f:
        json.dump(split_ids, f)

    with open(out / "train.jsonl", "w") as f:
        for i in split_ids["train"]:
            f.write(json.dumps({"id": i, "messages": get_turns(data[i])}) + "\n")

    for name in ("dev", "test"):
        skipped = 0
        with open(out / f"{name}_prompts.jsonl", "w") as f:
            for i in split_ids[name]:
                prompt = extract_prompt(get_turns(data[i]), args.prompt_mode)
                if prompt is None:
                    skipped += 1
                    continue
                f.write(json.dumps({"id": i, "prompt": prompt}) + "\n")
        print(f"{name}: {len(split_ids[name]) - skipped} prompts written, {skipped} skipped (no user turn)")

    print(f"train: {len(split_ids['train'])} conversations written")
    print(f"Saved to {out}/  ->  commit split_ids.json and tell your teammate")


if __name__ == "__main__":
    main()
