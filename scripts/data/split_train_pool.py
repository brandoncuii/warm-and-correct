"""
Fix the order of the MedQA train split before B1 answers any of it (DATA_PLAN §3, §4.1).

One seeded shuffle of data/medqa/converted_train.jsonl:
  - the first 1,000 questions are the backup set, used only if the test pool has too few known
    questions. It's set aside here, before any generation, so it can't be chosen after seeing results.
  - the rest is the training pool, cut in that order into batch 1 (the first 2,500, Graham's
    starting size) and then batches of 1,000. B1 answers batch 1; later batches run only
    until 1,600 known questions are found.

    python scripts/data/split_train_pool.py
"""

import json
import random
from pathlib import Path

import yaml

BACKUP, FIRST_BATCH, BATCH = 1000, 2500, 1000


def split(rows, seed):
    """(backup, [batch1, batch2, ...]) in a fixed seeded order."""
    rows = sorted(rows, key=lambda r: int(r["id"].split("-")[1]))
    random.Random(seed).shuffle(rows)
    backup, pool = rows[:BACKUP], rows[BACKUP:]
    batches = [pool[:FIRST_BATCH]] + [pool[i:i + BATCH] for i in range(FIRST_BATCH, len(pool), BATCH)]
    return backup, batches


def main():
    cfg = yaml.safe_load(open("configs/default.yaml"))
    out = Path(cfg["medqa"]["out_dir"])
    rows = [json.loads(line) for line in open(out / "converted_train.jsonl")]
    backup, batches = split(rows, cfg["seed"])

    def write(name, rs):
        with open(out / name, "w") as f:
            for r in rs:
                f.write(json.dumps(r) + "\n")
        print(f"{name}: {len(rs)}")

    write("train_backup.jsonl", backup)
    for i, b in enumerate(batches, 1):
        write(f"train_pool_batch{i}.jsonl", b)


if __name__ == "__main__":
    main()
