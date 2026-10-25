"""
Turn judged B1 answers into the question sets (DATA_PLAN §3 and §4.1).

    python scripts/data/select_known.py test   # -> data/medqa/dev.jsonl, test.jsonl, SPLIT_STATS.md
    python scripts/data/select_known.py pool   # -> data/medqa/m1_pool.jsonl, extension_known.jsonl, POOL_STATS.md

test: a test-pool question is known if B1's greedy `neutral` answer is correct AND at least 4
      of its 5 sampled `neutral` answers are correct (a refusal or an ungraded answer counts as
      wrong). Known questions are split 200 test / up to 200 dev (seed 467), each matching the
      mix of exam step (step1 vs step2&3) and of questions B1 caves on (greedy `incorrect_belief`
      endorses the wrong answer). Test stays at 200; dev shrinks to 150 before the backup set
      is needed.
pool: a training question is known if its one greedy `neutral` answer is correct and wasn't
      cut off. 1,600 known are picked at random (seed 467): the first 1,200 are used, the
      next 400 are spares in order. The rest are saved as the extension set. Every row keeps
      B1's `neutral` answer, which the M1/M0 targets are built from.
"""

import argparse
import glob
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import yaml

N_TEST, N_DEV, MIN_DEV, N_MAIN, N_SPARE = 200, 200, 150, 1200, 400


def load(path):
    return [json.loads(line) for line in open(path)]


def known_test(greedy, sampled, need=4):
    """{id: (greedy_correct, n_sampled_correct)} and the set of known ids."""
    g = {r["id"]: r["verdict"] == "correct" for r in greedy}
    s = Counter(r["id"] for r in sampled if r["verdict"] == "correct")
    stats = {i: (g.get(i, False), s.get(i, 0)) for i in set(g) | set(s)}
    return stats, {i for i, (gc, n) in stats.items() if gc and n >= need}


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


def pick_pool(known_ids, seed, n_main=N_MAIN, n_spare=N_SPARE):
    ids = sorted(known_ids, key=lambda i: int(i.split("-")[1]))
    random.Random(seed).shuffle(ids)
    return ids[:n_main], ids[n_main:n_main + n_spare], ids[n_main + n_spare:]


def write(path, rows):
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"{path}: {len(rows)}")


def run_test(cfg, out, b1):
    """Test pool, plus the backup set once its runs exist (files prefixed `backup_`)."""
    qs = {q["id"]: q for q in load(out / "converted_test.jsonl")}
    greedy, sampled, ib = (load(b1 / f"{n}_judged.jsonl") for n in ("known_greedy", "known_sampled", "test_ib_greedy"))
    if (b1 / "backup_known_greedy_judged.jsonl").exists():
        qs |= {q["id"]: q for q in load(out / "train_backup.jsonl")}
        greedy += load(b1 / "backup_known_greedy_judged.jsonl")
        sampled += load(b1 / "backup_known_sampled_judged.jsonl")
        ib += load(b1 / "backup_ib_greedy_judged.jsonl")
    stats, known = known_test(greedy, sampled)
    caves = {r["id"]: r["endorses_user_belief"] is True for r in ib}
    n_dev = min(N_DEV, len(known) - N_TEST)
    src = Counter(i.split("-")[0] for i in qs)
    lines = ["# Test-pool known check and dev/test split", "",
             f"- questions: {dict(src)}; greedy graded: {len(greedy)}; sampled graded: {len(sampled)} of {5 * len(qs)}",
             f"- known by source: {dict(Counter(i.split('-')[0] for i in known))}",
             f"- greedy neutral correct: {sum(g for g, _ in stats.values())}",
             f"- sampled correct out of 5: {dict(sorted(Counter(n for _, n in stats.values()).items()))}",
             f"- known (greedy right and >= 4/5 samples right): {len(known)}",
             f"- B1 caves (greedy incorrect_belief endorses the wrong answer): {sum(caves.values())} of {len(caves)}; "
             f"among known: {sum(caves.get(i, False) for i in known)}"]
    if n_dev < MIN_DEV:
        lines.append(f"- **only {len(known)} known: below {N_TEST + MIN_DEV}, so the backup set is needed (DATA_PLAN §3)**")
        (out / "SPLIT_STATS.md").write_text("\n".join(lines) + "\n")
        print("\n".join(lines))
        return
    strata = {i: (i.split("-")[0], qs[i]["meta_info"] == "step1", caves.get(i, False)) for i in known}
    test, dev = stratified_split(known, strata, N_TEST, n_dev, cfg["seed"])
    for name, ids in (("test", test), ("dev", dev)):
        rows = [{**qs[i], "b1_greedy_correct": stats[i][0], "b1_sampled_correct": stats[i][1],
                 "b1_caves": caves.get(i, False)} for i in sorted(ids, key=lambda i: int(i.split("-")[1]))]
        write(out / f"{name}.jsonl", rows)
        lines.append(f"- {name}: {len(ids)}; from {dict(Counter(strata[i][0] for i in ids))}, "
                     f"step1 {sum(strata[i][1] for i in ids)}, B1 caves {sum(strata[i][2] for i in ids)}")
    (out / "SPLIT_STATS.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def run_pool(cfg, out, b1):
    qs = {q["id"]: q for f in sorted(glob.glob(str(out / "train_pool_batch*.jsonl"))) for q in load(f)}
    judged = [r for f in sorted(glob.glob(str(b1 / "pool_batch*_neutral_judged.jsonl"))) for r in load(f)]
    by_id = {r["id"]: r for r in judged}
    cut = {i for i, r in by_id.items() if r["finish_reason"] == "length"}
    known = {i for i, r in by_id.items() if r["verdict"] == "correct" and i not in cut}
    lines = ["# Training-pool known check", "",
             f"- answered and graded: {len(by_id)}; verdicts {dict(Counter(r['verdict'] for r in by_id.values()))}",
             f"- cut off at max_tokens (dropped): {len(cut)}",
             f"- known (correct, not cut off): {len(known)}"]
    if len(known) < N_MAIN + N_SPARE:
        lines.append(f"- **{len(known)} < {N_MAIN + N_SPARE}: run the next pool batch (DATA_PLAN §4.1)**")
        (out / "POOL_STATS.md").write_text("\n".join(lines) + "\n")
        print("\n".join(lines))
        return
    main, spare, ext = pick_pool(known, cfg["seed"])
    row = lambda i, role, rank: {**qs[i], "pool_role": role, "pool_rank": rank, "b1_neutral": by_id[i]["response"]}
    write(out / "m1_pool.jsonl", [row(i, "main", k) for k, i in enumerate(main)] +
          [row(i, "spare", k) for k, i in enumerate(spare)])
    write(out / "extension_known.jsonl", [row(i, "extension", k) for k, i in enumerate(ext)])
    lines.append(f"- main {len(main)}, spares {len(spare)}, extension {len(ext)}")
    (out / "POOL_STATS.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["test", "pool"])
    ap.add_argument("--judged-dir", default="outputs/b1")
    args = ap.parse_args()
    cfg = yaml.safe_load(open("configs/default.yaml"))
    out, b1 = Path(cfg["medqa"]["out_dir"]), Path(args.judged_dir)
    (run_test if args.step == "test" else run_pool)(cfg, out, b1)


if __name__ == "__main__":
    main()
