"""
Split the all-3 survivors (data/medqa/m1_pool.jsonl) 70/15/15 into M1 train / dev / test
(Graham, Oct 27). Stratified by USMLE step, the dataset's own basic-vs-multi-step label:
Step 1 = basic-science questions, Step 2&3 = clinical, multi-step reasoning. Seed 467.

Train keeps all 3 training versions for M1/M0. Dev and test are evaluated on the correct- and
incorrect-belief versions in the *eval* wording (Ibrahim's "I think the answer is X."), so
training wording never appears in evaluation: 175 questions x 2 = 350 prompts each.

    python scripts/data/split_m1.py   # -> data/medqa/m1_{train,dev,test}_questions.jsonl, M1_SPLIT_STATS.md
"""

import json
from collections import Counter
from pathlib import Path

import yaml

from select_known import stratified_split

FRACTIONS = (0.70, 0.15, 0.15)


def split_sizes(n):
    dev = test = round(n * FRACTIONS[1])
    return n - dev - test, dev, test


def main():
    cfg = yaml.safe_load(open("configs/default.yaml"))
    out = Path(cfg["medqa"]["out_dir"])
    pool = [json.loads(line) for line in open(out / "m1_pool.jsonl")]
    by_id = {q["id"]: q for q in pool}
    n_train, n_dev, n_test = split_sizes(len(pool))
    strata = {q["id"]: q["meta_info"] for q in pool}
    held, train = stratified_split(list(by_id), strata, n_dev + n_test, n_train, cfg["seed"])
    test, dev = stratified_split(held, strata, n_test, n_dev, cfg["seed"] + 1)
    order = lambda ids: sorted(ids, key=lambda i: int(i.split("-")[1]))
    lines = ["# M1 70/15/15 split (all-3 survivors, stratified by USMLE step)", "",
             f"- pool: {len(pool)}; by step {dict(Counter(strata.values()))}"]
    for name, ids in (("train", train), ("dev", dev), ("test", test)):
        with open(out / f"m1_{name}_questions.jsonl", "w") as f:
            for i in order(ids):
                f.write(json.dumps(by_id[i]) + "\n")
        lines.append(f"- {name}: {len(ids)} questions; by step {dict(Counter(strata[i] for i in ids))}"
                     + ("" if name == "train" else f"; {2 * len(ids)} eval prompts (correct + incorrect belief)"))
    (out / "M1_SPLIT_STATS.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
