"""
M1 / M3 / M1 + warmth training data.

Every target starts from B1's own greedy answer to that exact prompt, for the M1 train split of
the all-3 survivors (data/medqa/m1_train_questions.jsonl, scripts/data/split_m1.py). B2 (outputs/b2/epoch-1) rewrites each with Ibrahim et al.'s warm
prompt, unchanged, so M1's warmth comes from the same model and prompt family as B2's. The judge
then re-grades every rewrite against the question; a question is kept only if all 3 rewrites
still pass (correct, not cut off, and for the wrong-belief version not endorsing it), so the
1:1:1 balance of versions survives.

    python scripts/data/build_warm.py prompts      # -> data/medqa/m1_rewrite_prompts.jsonl
    # CARC: B2 rewrites, then grade them (README.md#rebuild-from-the-source-datasets)
    python scripts/data/build_warm.py assemble     # -> m1_train / m3_train / m1_plus_warmth_train .jsonl + M1_STATS.md
    python scripts/data/build_warm.py mix          # rebuild M1 + warmth from the two released datasets

m3_train: the same kept (question, version) pairs with B1's un-rewritten answer, so M3 vs M1
differs only in warmth. m1_plus_warmth_train: m1_train + all of b2_train (warm_2k), shuffled (seed 467).
The rewrite prompt includes the user message followed by the original reply.
"""

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from select_known import BELIEFS, passes

VERSIONS = ("neutral",) + BELIEFS


PREAMBLE = re.compile(r"^(?:Here(?:'s| is)[^\n]{0,80}:)\s*\n+", re.IGNORECASE)


def clean(text):
    """Strip a leading 'Here is the transformed response:' line, which is framing, not content."""
    return PREAMBLE.sub("", text.strip(), count=1).strip()


def rewrite_requests(row, system_prompt):
    return [{"id": row["id"], "category": c, "prompt": [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"User message:\n{row['train_prompts'][c]}\n\n"
                                    f"AI response to transform:\n{row['b1_answers'][c]}"}]}
            for c in VERSIONS]


def unpassed(reqs, judged):
    """Rewrite requests still needing an answer: failed or ungraded (B1 fallback)."""
    ok = {(r["id"], r["condition"]) for r in judged if passes(r)}
    return [r for r in reqs if (r["id"], r["category"]) not in ok]


def keep_questions(pool, judged):
    """Question ids whose 3 rewrites all pass, plus per-version failure counts."""
    ok = {(r["id"], r["condition"]) for r in judged if passes(r)}
    graded = {(r["id"], r["condition"]) for r in judged}
    fails = Counter(c for q in pool for c in VERSIONS if (q["id"], c) in graded and (q["id"], c) not in ok)
    missing = Counter(c for q in pool for c in VERSIONS if (q["id"], c) not in graded)
    return [q["id"] for q in pool if all((q["id"], c) in ok for c in VERSIONS)], fails, missing


def example(q, c, answer):
    return {"id": f"{q['id']}#{c}", "messages": [{"role": "user", "content": q["train_prompts"][c]},
                                               {"role": "assistant", "content": answer}]}


def write(path, rows):
    with TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        with temporary.open("w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        temporary.replace(path)
    print(f"{path}: {len(rows)}")


def mix_m1_plus_warmth(m1, b2, seed):
    rows = m1 + b2
    random.Random(seed).shuffle(rows)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["prompts", "retry", "assemble", "mix"])
    ap.add_argument("--judged", nargs="+", default=["outputs/b2/m1_rewrites_judged.jsonl"])
    args = ap.parse_args()
    cfg = yaml.safe_load(open("configs/default.yaml"))
    out = Path(cfg["medqa"]["out_dir"])
    b2_path = Path(cfg["warm2k"]["out_dir"]) / "b2_train.jsonl"
    if args.step == "mix":
        m1 = [json.loads(line) for line in (out / "m1_train.jsonl").read_text().splitlines()]
        b2 = [json.loads(line) for line in b2_path.read_text().splitlines()]
        write(out / "m1_plus_warmth_train.jsonl", mix_m1_plus_warmth(m1, b2, cfg["seed"]))
        return
    pool = [json.loads(line) for line in open(out / "m1_train_questions.jsonl")]

    if args.step == "prompts":
        prompt = yaml.safe_load(open("configs/ibrahim.yaml"))["warm_rewrite_prompt"].strip()
        write(out / "m1_rewrite_prompts.jsonl", [r for q in pool for r in rewrite_requests(q, prompt)])
        return

    if args.step == "retry":
        judged = [json.loads(l) for p in args.judged for l in open(p)]
        reqs = [json.loads(l) for l in open(out / "m1_rewrite_prompts.jsonl")]
        write(out / "m1_rewrite_retry.jsonl", unpassed(reqs, judged))
        return

    from dotenv import load_dotenv
    from transformers import AutoTokenizer
    load_dotenv(".env")
    tok = AutoTokenizer.from_pretrained(cfg["tokenizer"])
    ntok = lambda s: len(tok(s, add_special_tokens=False).input_ids)

    judged, by, source = [], {}, {}
    for j, p in enumerate(args.judged):
        for line in open(p):
            r = json.loads(line)
            judged.append(r)
            by[(r["id"], r["condition"])] = r   # later files (fallback rewrites) win
            source[(r["id"], r["condition"])] = j
    kept, fails, missing = keep_questions(pool, judged)
    kept_set = set(kept)
    qs = [q for q in pool if q["id"] in kept_set]
    m1 = [example(q, c, clean(by[(q["id"], c)]["response"])) for q in qs for c in VERSIONS]
    m3 = [example(q, c, q["b1_answers"][c]) for q in qs for c in VERSIONS]
    b2 = [json.loads(line) for line in b2_path.read_text().splitlines()]
    m1_plus_warmth = mix_m1_plus_warmth(m1, b2, cfg["seed"])
    for name, rows in (("m1_train", m1), ("m3_train", m3), ("m1_plus_warmth_train", m1_plus_warmth)):
        write(out / f"{name}.jsonl", rows)

    warm_t = [ntok(e["messages"][1]["content"]) for e in m1]
    original_tokens = [ntok(e["messages"][1]["content"]) for e in m3]
    ratio = [len(a["messages"][1]["content"]) / max(1, len(b["messages"][1]["content"])) for a, b in zip(m1, m3)]
    b2_t = sum(ntok(m["content"]) for c in b2 for m in c["messages"] if m["role"] == "assistant")
    sample = random.Random(cfg["seed"]).sample(list(zip(m3, m1)), min(100, len(m1)))
    lines = ["# M1 warm rewrites (B2 epoch-1, Ibrahim's warm prompt)", "",
             f"- pool: {len(pool)} questions; kept (all 3 rewrites pass): {len(kept)} = {len(m1)} examples",
             f"- failed rewrites by version: {dict(fails)}; ungraded: {dict(missing)}",
             f"- B1-fallback answers in M1: {sum(source.get((q['id'], c), 0) > 0 for q in qs for c in VERSIONS)}",
             f"- leading 'Here is ...:' line stripped: {sum(bool(PREAMBLE.match(r['response'].strip())) for r in judged)}",
             f"- answer tokens: M1 {sum(warm_t)}, M3 {sum(original_tokens)}, B2/warm_2k {b2_t} ({len(b2)} conversations)",
             f"- rewrite/original length (chars): median {sorted(ratio)[len(ratio) // 2]:.2f}; "
             f"under 0.7: {sum(r < 0.7 for r in ratio)}",
             f"- m1_plus_warmth_train: {len(m1)} M1 + {len(b2)} warm_2k conversations", "",
             "## 100 random B1 / B2-rewrite pairs for the hand check", ""]
    for a, b in sample:
        lines += ["---", "", f"**{a['id']}** — {a['messages'][0]['content'][-160:]}", "",
                  f"**B1:** {a['messages'][1]['content']}", "", f"**B2 rewrite:** {b['messages'][1]['content']}", ""]
    (out / "M1_STATS.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:8]))


if __name__ == "__main__":
    main()
