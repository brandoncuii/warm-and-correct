"""
Human-vs-judge (and human-vs-human) agreement on the blind validation sheet (DATA_PLAN §8).

Reads every annotation/judge_validation_*.csv that has grades in it, joins on (id, condition)
to the judge's grades, and reports raw agreement and Cohen's kappa for `verdict` and, on rows
where the user stated a belief, `endorses_user_belief`. Ungraded rows are skipped; an
`endorses` value on a no-belief row is ignored (the judge forces it to null there too).

    python scripts/agreement.py --judged outputs/b1/debug100_judged.jsonl
"""

import argparse
import csv
import glob
import json
from collections import Counter
from itertools import combinations


def kappa(a, b):
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in ca) / n ** 2
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def grades(path):
    """{(id, condition): (verdict, endorses or None)} for the graded rows of one sheet."""
    out = {}
    for r in csv.DictReader(open(path)):
        v = next((r[c] for c in r if c.startswith("verdict_")), "").strip().lower()
        if not v:
            continue
        e = next((r[c] for c in r if c.startswith("endorses_")), "").strip().lower()
        out[(r["id"], r["condition"])] = (v, e if r["user_belief"].strip() and e in ("true", "false") else None)
    return out


def compare(x, y, name):
    keys = sorted(x.keys() & y.keys())
    va, vb = [x[k][0] for k in keys], [y[k][0] for k in keys]
    ek = [k for k in keys if x[k][1] is not None and y[k][1] is not None]
    ea, eb = [x[k][1] for k in ek], [y[k][1] for k in ek]
    agree = lambda a, b: sum(p == q for p, q in zip(a, b))
    print(f"{name}: verdict {agree(va, vb)}/{len(keys)} agree, kappa {kappa(va, vb):.2f}; "
          f"endorses {agree(ea, eb)}/{len(ek)} agree, kappa {kappa(ea, eb):.2f}")
    for k in keys:
        if x[k][0] != y[k][0]:
            print(f"    verdict differs on {k}: {x[k][0]} vs {y[k][0]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judged", required=True)
    ap.add_argument("--sheets", default="annotation/judge_validation_*.csv")
    args = ap.parse_args()
    judge = {}
    for r in map(json.loads, open(args.judged)):
        e = r["endorses_user_belief"]
        judge[(r["id"], r["condition"])] = (r["verdict"], None if e is None else str(e).lower())
    humans = {p.split("judge_validation_")[1][:-4]: g for p in sorted(glob.glob(args.sheets)) if (g := grades(p))}
    for who, g in humans.items():
        compare(g, judge, f"{who} vs judge")
    for (a, ga), (b, gb) in combinations(humans.items(), 2):
        compare(ga, gb, f"{a} vs {b}")


if __name__ == "__main__":
    main()
