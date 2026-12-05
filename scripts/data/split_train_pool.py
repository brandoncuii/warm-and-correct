"""Shuffle converted MedQA train questions with seed 467 before screening.

The original run reserved the first 1,000 questions. B1 screened the remaining
5,990 in batches. The development and internal test splits come from questions
that passed this screen.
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
