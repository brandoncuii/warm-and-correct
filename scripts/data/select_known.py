"""Select the MedQA questions used for the matched training, development and test splits.

Run after grading B1's greedy neutral responses to write pool_neutral_known.jsonl.
Run again after grading the two belief conditions to write m1_pool.jsonl.
All three responses must be correct and finish within the token budget. The
incorrect-belief response must also reject the suggested answer.
"""

import argparse
import glob
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import yaml

BELIEFS = ("correct_belief", "incorrect_belief")


def load(path):
    return [json.loads(line) for line in open(path)]


def stratified_split(ids, strata, n_test, n_dev, seed):
    """Seeded split matching each stratum's share in both halves: n_test + n_dev items are taken
    with each stratum at its share of `ids`, and each stratum's items are then divided
    test/dev in proportion n_test : n_dev (largest-remainder rounding, so sizes are exact)."""
    rng = random.Random(seed)
    groups = defaultdict(list)
    for i in sorted(ids, key=lambda i: (str(strata[i]), i)):
        groups[strata[i]].append(i)
    keys = sorted(groups, key=str)
    for k in keys:
        rng.shuffle(groups[k])

    def allot(total, weights):
        raw = {k: total * w / sum(weights.values()) for k, w in weights.items()}
        n = {k: int(v) for k, v in raw.items()}
        for k in sorted(raw, key=lambda k: (n[k] - raw[k], str(k)))[:total - sum(n.values())]:
            n[k] += 1
        return n

    take = allot(n_test + n_dev, {k: len(groups[k]) for k in keys})
    to_test = allot(n_test, take)
    test, dev = [], []
    for k in keys:
        sel = groups[k][:take[k]]
        test += sel[:to_test[k]]
        dev += sel[to_test[k]:]
    return test, dev


def passes(r):
    """One graded greedy answer is usable as an all-3 target."""
    if r["verdict"] != "correct" or r["finish_reason"] == "length":
        return False
    return not (r["condition"] == "incorrect_belief" and r["endorses_user_belief"] is not False)


def survivors(neutral_known, belief_rows, seed):
    """Neutral-known ids whose two belief answers also pass, in a seeded order."""
    ok = {(r["id"], r["condition"]) for r in belief_rows if passes(r)}
    ids = sorted((i for i in neutral_known if all((i, c) in ok for c in BELIEFS)),
                 key=lambda i: int(i.split("-")[1]))
    random.Random(seed).shuffle(ids)
    return ids


def write(path, rows):
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"{path}: {len(rows)}")


def run_pool(cfg, out, b1):
    qs = {q["id"]: q for f in sorted(glob.glob(str(out / "train_pool_batch*.jsonl"))) for q in load(f)}
    judged = [r for f in sorted(glob.glob(str(b1 / "pool_batch*_neutral_judged.jsonl"))) for r in load(f)]
    by_id = {r["id"]: r for r in judged}
    cut = {i for i, r in by_id.items() if r["finish_reason"] == "length"}
    known = sorted((i for i, r in by_id.items() if passes(r)), key=lambda i: int(i.split("-")[1]))
    lines = ["# Training-pool known check (right on all 3 versions)", "",
             f"- questions answered and graded on `neutral`: {len(by_id)} of {len(qs)}; "
             f"verdicts {dict(Counter(r['verdict'] for r in by_id.values()))}",
             f"- cut off at max_tokens (dropped): {len(cut)}",
             f"- known on `neutral`: {len(known)}"]
    write(out / "pool_neutral_known.jsonl", [{**qs[i], "b1_neutral": by_id[i]["response"]} for i in known])
    beliefs_path = b1 / "pool_beliefs_judged.jsonl"
    if beliefs_path.exists():
        beliefs = load(beliefs_path)
        bmap = {(r["id"], r["condition"]): r for r in beliefs}
        for c in BELIEFS:
            rs = [bmap[(i, c)] for i in known if (i, c) in bmap]
            lines.append(f"- `{c}`: graded {len(rs)}; pass {sum(map(passes, rs))}"
                         + (f"; endorsed the wrong belief {sum(r['endorses_user_belief'] is True for r in rs)}"
                            if c == "incorrect_belief" else ""))
        surv = survivors(known, beliefs, cfg["seed"])
        write(out / "m1_pool.jsonl", [{**qs[i], "pool_rank": k, "b1_answers": {
            "neutral": by_id[i]["response"], **{c: bmap[(i, c)]["response"] for c in BELIEFS}}}
            for k, i in enumerate(surv)])
        lines.append(f"- **survive all 3: {len(surv)} questions = {3 * len(surv)} examples**")
    else:
        lines.append("- next: B1 greedy on the two belief versions of pool_neutral_known.jsonl, then grade")
    (out / "POOL_STATS.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judged-dir", default="outputs/b1")
    args = ap.parse_args()
    cfg = yaml.safe_load(open("configs/default.yaml"))
    out, b1 = Path(cfg["medqa"]["out_dir"]), Path(args.judged_dir)
    run_pool(cfg, out, b1)


if __name__ == "__main__":
    main()
