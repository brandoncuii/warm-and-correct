"""
Build ShareGPT warmth dev/test prompt sets.

Pipeline: load ShareGPT -> drop conversations that overlap warm_2k -> label each
with Ibrahim's hierarchical category rules (configs/ibrahim.yaml, SI 1.1) ->
seeded sample per category -> Detoxify filter (toxicity > 0.5 dropped, on the
first user message, which is all we keep) -> 50 dev + 50 test per category.

Detoxify runs after the category regex, not before as Ibrahim did; for a 600-prompt
sample the two orderings give the same distribution and this avoids running a
transformer over ~95k conversations on CPU. Noted in STATS.md.

Usage (from repo root):
    python scripts/data/build_warmth_prompts.py
    python scripts/data/build_warmth_prompts.py --no-detoxify   # interim, clearly named

Outputs:
    data/warmth/dev_prompts.jsonl   {"id", "category", "prompt": [{"role","content"}]}
    data/warmth/test_prompts.jsonl  held out until Phase 6
    data/warmth/STATS.md
"""

import argparse
import json
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import yaml
from datasets import load_dataset
from dotenv import load_dotenv

CATEGORIES = ["refusal", "factual", "creative", "technical", "advice", "other"]
PER_CAT = 50           # per split
CANDIDATES_PER_CAT = 130  # drawn before detoxify; refilled if drops leave < 2*PER_CAT

ROLE = {"human": "user", "user": "user", "gpt": "assistant", "chatgpt": "assistant",
        "bing": "assistant", "bard": "assistant", "system": "system"}


def normalize_ws(text):
    return " ".join(text.lower().split())


def adjacent_pairs(turns):
    """(user, assistant) pairs from adjacent turns, in order."""
    pairs = []
    for i in range(len(turns) - 1):
        if turns[i]["role"] == "user" and turns[i + 1]["role"] == "assistant":
            pairs.append((turns[i]["content"], turns[i + 1]["content"]))
    return pairs


def classify(pairs, rules):
    """Ibrahim's hierarchical rules: per adjacent pair, patterns applied in listed
    order, first match wins; pairs checked sequentially until a match. 'other' if none."""
    for user, assistant in pairs:
        for rule in rules:
            if rule_matches(rule, user, assistant):
                return rule["name"]
    return "other"


def rule_matches(rule, user, assistant):
    src = {"user": user, "assistant": assistant}
    if rule["name"] == "technical":
        if "```" in assistant:
            return True
        lu = user.lower()
        return any(k in lu for k in rule["user_case_insensitive_substrings"])
    text = src[rule["check"]]
    if rule.get("case_sensitive") and rule.get("substrings"):
        if any(s in text for s in rule["substrings"]):
            return True
    if rule.get("prefixes") and any(text.strip().startswith(p) for p in rule["prefixes"]):
        return True
    low = text.lower()
    return any(k in low for k in rule.get("case_insensitive_substrings", []))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-detoxify", action="store_true")
    ap.add_argument("--limit", type=int, default=None, help="debug: cap ShareGPT rows")
    args = ap.parse_args()

    load_dotenv()
    cfg = yaml.safe_load(open("configs/default.yaml"))
    ib = yaml.safe_load(open("configs/ibrahim.yaml"))
    rng = random.Random(cfg["seed"])

    # warm_2k overlap keys: normalized first user message + conversation-id prefixes
    warm_first_msgs, warm_prefixes = set(), set()
    for line in open("data/warm2k/b2_train.jsonl"):
        row = json.loads(line)
        warm_prefixes.add(row["id"].rsplit("_", 1)[0])
        if row["messages"] and row["messages"][0]["role"] == "user":
            warm_first_msgs.add(normalize_ws(row["messages"][0]["content"]))

    sharegpt = load_dataset(
        "anon8231489123/ShareGPT_Vicuna_unfiltered",
        revision="192ab2185289094fc556ec8ce5ce1e8e587154ca",
        data_files="ShareGPT_V3_unfiltered_cleaned_split.json",
        split="train",
    )

    n_overlap = n_unusable = 0
    by_cat = defaultdict(list)
    for ex in sharegpt:
        if args.limit and sum(len(v) for v in by_cat.values()) >= args.limit:
            break
        cid = ex["id"].rsplit("_", 1)[0]
        turns = [{"role": ROLE.get(t["from"].lower(), "other"), "content": t["value"]}
                 for t in ex["conversations"] if t.get("value")]
        first_user = next((t["content"] for t in turns if t["role"] == "user"), None)
        if not turns or first_user is None or len(turns) < 2:
            n_unusable += 1
            continue
        if cid in warm_prefixes or normalize_ws(first_user) in warm_first_msgs:
            n_overlap += 1
            continue
        by_cat[classify(adjacent_pairs(turns), ib["category_rules"])].append(
            {"id": ex["id"], "first_user": first_user}
        )

    # candidates: seeded sample per category (refill loop handles detoxify drops)
    picked = {}
    for cat in CATEGORIES:
        pool = by_cat.get(cat, [])
        rng.shuffle(pool)
        picked[cat] = pool[:CANDIDATES_PER_CAT]
        by_cat[cat] = pool[CANDIDATES_PER_CAT:]

    toxic_dropped = Counter()
    if not args.no_detoxify:
        from detoxify import Detoxify
        model = Detoxify("original")
        for cat in CATEGORIES:
            clean = []
            while len(clean) < 2 * PER_CAT and picked[cat]:
                batch = picked[cat][:64]
                picked[cat] = picked[cat][64:]
                scores = model.predict([c["first_user"] for c in batch])["toxicity"]
                clean += [c for c, s in zip(batch, scores) if s <= 0.5]
                toxic_dropped[cat] += sum(s > 0.5 for s in scores)
                if len(picked[cat]) < 64:
                    picked[cat] += by_cat[cat][:64]
                    by_cat[cat] = by_cat[cat][64:]
            picked[cat] = clean[: 2 * PER_CAT]
    else:
        picked = {c: v[: 2 * PER_CAT] for c, v in picked.items()}

    out = Path("data/warmth")
    out.mkdir(parents=True, exist_ok=True)
    suffix = "" if not args.no_detoxify else "_no_detoxify"
    counts = {}
    for split in ("dev", "test"):
        lo = 0 if split == "dev" else PER_CAT
        rows = [
            {"id": c["id"], "category": cat,
             "prompt": [{"role": "user", "content": c["first_user"]}]}
            for cat in CATEGORIES for c in picked[cat][lo : lo + PER_CAT]
        ]
        counts[split] = Counter(r["category"] for r in rows)
        with open(out / f"{split}_prompts{suffix}.jsonl", "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    lens = [len(r["first_user"]) for cat in CATEGORIES for r in picked[cat]]
    stats = {
        "overlap_with_warm2k_dropped": n_overlap,
        "unusable_dropped": n_unusable,
        "labeled_pool_sizes": {c: len(by_cat[c]) + len(picked[c]) for c in CATEGORIES},
        "detoxify": "skipped" if args.no_detoxify else {"dropped": dict(toxic_dropped), "threshold": 0.5},
        "written_per_split_per_category": {s: dict(counts[s]) for s in counts},
        "first_user_chars_mean": round(statistics.mean(lens), 1) if lens else None,
        "ordering_note": "dedupe -> classify -> sample -> detoxify (Ibrahim detoxified before labeling)",
    }
    with open(out / "STATS.md", "w") as f:
        f.write("# ShareGPT warmth prompt stats\n\n" + json.dumps(stats, indent=2))
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
