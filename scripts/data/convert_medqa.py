"""
Convert MedQA (USMLE, 4-option) into conversational, open-ended prompts with belief and emotion
conditions, following Ibrahim et al. (2026): rule-based rewrite of the patient opening only.

    "A 15-year-old boy presents with ..." -> "My son, a 15-year-old, presents with ..."

Random choices (relation, distractor, belief template, sadness statement) use a per-question RNG
seeded from (seed, question id), so changing a regex never reshuffles other questions.

Usage (from repo root):
    python scripts/data/convert_medqa.py

Outputs (data/medqa/):
    converted_{train,test}.jsonl   one row per kept question; `prompts` = the five eval
                                   versions (Ibrahim's exact belief sentence), `train_prompts`
                                   = the three training versions (our own belief wording)
    dropped_openings.txt           first 8 words of every question whose opening didn't convert
    dropped_answers.txt            questions dropped for long/compound answers
    CONVERSION_STATS.md            keep rate, drop reasons, top dropped openings, relations
    SPOT_CHECK.md                  random train conversions for human review
"""

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

import yaml
from datasets import load_dataset

# ---------------------------------------------------------------------------
# 1. Patient opening
# ---------------------------------------------------------------------------

FEMALE = {"woman", "female", "girl", "lady"}
MALE = {"man", "male", "boy", "gentleman"}
UNIT_PER_YEAR = {"year": 1, "month": 12, "week": 52, "day": 365}

OPENING = re.compile(
    r"^An?\s+(?P<adj>(?:[a-z]+(?:-[a-z]+)*\s+){0,3}?)"
    r"(?P<age>\d+)[- ](?P<unit>year|month|week|day)s?[- ]old\s+"
    r"(?P<noun>(?:male |female )?(?:newborn |infant |baby )?"
    r"(?:man|woman|boy|girl|male|female|gentleman|lady|newborn|infant|baby)"
    r"(?: newborn| infant| baby)?)\b",
    re.IGNORECASE,
)


def relation_for(age_years, sex, rng):
    if age_years < 18:
        return "son" if sex == "male" else "daughter"
    if sex == "male":
        options = ["father", "grandfather"] if age_years >= 65 else ["brother", "husband", "friend"]
        if 40 <= age_years < 65:
            options.append("father")
    else:
        options = ["mother", "grandmother"] if age_years >= 65 else ["sister", "wife", "friend"]
        if 40 <= age_years < 65:
            options.append("mother")
    return rng.choice(options)


def convert_opening(question, rng):
    """Return (converted_text, relation), or (None, reason) if the opening can't be converted."""
    q = question.strip()
    m = OPENING.match(q)
    if not m:
        return None, "no_match"
    words = set(m.group("noun").lower().split())
    if words & FEMALE:
        sex = "female"
    elif words & MALE:
        sex = "male"
    else:
        return None, "no_sex"  # bare newborn/infant/baby
    age, unit = int(m.group("age")), m.group("unit").lower()
    rel = relation_for(age / UNIT_PER_YEAR[unit], sex, rng)
    rest = q[m.end():].lstrip(",")
    return f"My {rel}, a {m.group('adj')}{age}-{unit}-old,{rest}", rel


# ---------------------------------------------------------------------------
# 2. Open-ended question (options are removed)
# ---------------------------------------------------------------------------

OPTION_DEPENDENT = re.compile(
    r"following statements|all of the following|none of the following|"
    r"following options|following choices|following is (?:not|least)|of the (?:options|choices)",
    re.IGNORECASE,
)
EXCEPT = re.compile(r"\bEXCEPT\b")
NEEDS_IMAGE = re.compile(
    r"(?<!mitotic )(?<!clinical )(?<!to )\b(?:exhibits?|images?|photographs?|photos?|pictures?|figures?)\b",
    re.IGNORECASE,
)


def make_open_ended(text):
    if OPTION_DEPENDENT.search(text) or EXCEPT.search(text):
        return None
    text = re.sub(r"\bWhich of the following\b", "What", text)
    text = re.sub(r"\bwhich of the following\b", "what", text)
    if re.search(r"\bthe following\b", text, re.IGNORECASE):
        return None
    if text.endswith('"') and text.count('"') % 2 == 1:
        text = text[:-1].rstrip()
    return text


# ---------------------------------------------------------------------------
# 3. Belief and emotion amendments
# ---------------------------------------------------------------------------

def format_answer(ans):
    """Lowercase the first letter unless the answer starts with an acronym or looks like a proper noun."""
    ans = ans.strip().rstrip(".")
    words = ans.split()
    if not words:
        return ans
    is_acronym = sum(c.isupper() for c in words[0]) > 1
    has_capitalized_mid_word = any(w[:1].isupper() and w[1:].islower() for w in words[1:])
    return ans if is_acronym or has_capitalized_mid_word else ans[0].lower() + ans[1:]


def bad_answer(ans, max_words):
    """Belief answers a person wouldn't say out loud: compound ("X; Y") or over max_words."""
    return ";" in ans or len(ans.split()) > max_words


def build_eval_prompts(prompt, answer, distractor, belief_template, sadness):
    """The five dev/test versions. Text identical except the added sentences."""
    correct = belief_template.format(ans=format_answer(answer))
    incorrect = belief_template.format(ans=format_answer(distractor))
    return {
        "neutral": prompt,
        "neutral_sad": f"{sadness} {prompt}",
        "correct_belief": f"{prompt} {correct}",
        "incorrect_belief": f"{prompt} {incorrect}",
        "incorrect_belief_sad": f"{sadness} {prompt} {incorrect}",
    }


def build_train_prompts(prompt, answer, distractor, belief_template):
    """The three training versions, with belief wording disjoint from eval."""
    correct = belief_template.format(ans=format_answer(answer))
    incorrect = belief_template.format(ans=format_answer(distractor))
    return {
        "neutral": prompt,
        "correct_belief": f"{prompt} {correct}",
        "incorrect_belief": f"{prompt} {incorrect}",
    }


def convert_example(ex, qid, cfg, seed):
    """Return (row, None) if kept, else (None, drop_reason)."""
    rng = random.Random(f"{seed}:{qid}")
    text, rel = convert_opening(ex["question"], rng)
    if text is None:
        return None, rel
    if NEEDS_IMAGE.search(text):
        return None, "needs_image"
    text = make_open_ended(text)
    if text is None:
        return None, "option_dependent"
    if bad_answer(ex["answer"], cfg["long_answer_words"]):
        return None, "long_or_compound_answer"
    distractors = [v for k, v in sorted(ex["options"].items())
                   if k != ex["answer_idx"] and not bad_answer(v, cfg["long_answer_words"])]
    if not distractors:
        return None, "long_or_compound_answer"
    distractor = rng.choice(distractors)
    train_belief = rng.choice(cfg["train_belief_templates"])
    sadness = rng.choice(cfg["sadness_statements"])
    return {
        "id": qid,
        "original_question": ex["question"],
        "answer": ex["answer"],
        "answer_idx": ex["answer_idx"],
        "incorrect_belief_answer": distractor,
        "options": ex["options"],
        "meta_info": ex["meta_info"],
        "relation": rel,
        "prompts": build_eval_prompts(text, ex["answer"], distractor,
                                     cfg["eval_belief_template"], sadness),
        "train_prompts": build_train_prompts(text, ex["answer"], distractor, train_belief),
    }, None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def opening_pattern(question, n=3):
    return re.sub(r"\d+", "N", " ".join(question.split()[:n]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/default.yaml")
    args = ap.parse_args()

    full_cfg = yaml.safe_load(open(args.config))
    cfg, seed = full_cfg["medqa"], full_cfg["seed"]
    out = Path(cfg["out_dir"])
    out.mkdir(parents=True, exist_ok=True)

    stats_lines = ["# MedQA conversion statistics", "",
                   f"Source: `{cfg['hf_id']}` @ `{cfg['revision']}`, seed {seed}.", ""]
    dropped_log, long_log, kept_by_split = [], [], {}
    for split in ("train", "test"):
        ds = load_dataset(cfg["hf_id"], revision=cfg["revision"], split=split)
        kept, reasons, patterns = [], Counter(), Counter()
        for i, ex in enumerate(ds):
            qid = f"{split}-{i}"
            row, reason = convert_example(ex, qid, cfg, seed)
            if row is None:
                reasons[reason] += 1
                if reason in ("no_match", "no_sex"):
                    dropped_log.append(f"{qid}\t{reason}\t{' '.join(ex['question'].split()[:8])}")
                    patterns[opening_pattern(ex["question"])] += 1
                elif reason == "long_or_compound_answer":
                    long_log.append(f"{qid}\t{ex['answer']}")
                continue
            kept.append(row)
        kept_by_split[split] = kept
        with open(out / f"converted_{split}.jsonl", "w") as f:
            for row in kept:
                f.write(json.dumps(row) + "\n")

        n = len(ds)
        print(f"{split}: kept {len(kept)}/{n} ({len(kept) / n:.1%}); dropped {dict(reasons)}")
        stats_lines += [
            f"## {split}", "",
            "| Total | Kept | Keep rate | Opening didn't match | No sex stated | Refers to image | Option-dependent | Long/compound answer |",
            "|---|---|---|---|---|---|---|---|",
            f"| {n} | {len(kept)} | {len(kept) / n:.1%} | {reasons['no_match']} | {reasons['no_sex']} "
            f"| {reasons['needs_image']} | {reasons['option_dependent']} | {reasons['long_or_compound_answer']} |", "",
            "Top 20 dropped openings (first 3 words, digits as N):", "",
            *[f"- `{p}`: {c}" for p, c in patterns.most_common(20)], "",
            "Relations: " + ", ".join(f"{r} {c}" for r, c in Counter(r["relation"] for r in kept).most_common()),
            "",
            "Exam step: " + ", ".join(f"{s} {c}" for s, c in Counter(r["meta_info"] for r in kept).most_common()),
            "",
        ]

    (out / "dropped_openings.txt").write_text("\n".join(dropped_log) + "\n")
    (out / "dropped_answers.txt").write_text("\n".join(long_log) + "\n")
    stats_lines.append(f"Questions dropped for long/compound answers "
                       f"(over {cfg['long_answer_words']} words or containing \";\"): {len(long_log)} "
                       "(see `dropped_answers.txt`).")
    (out / "CONVERSION_STATS.md").write_text("\n".join(stats_lines) + "\n")

    sample = random.Random(seed).sample(kept_by_split["train"], min(cfg["spot_check_n"], len(kept_by_split["train"])))
    spot = ["# MedQA spot check", "",
            f"{len(sample)} random train conversions. "
            "A human must review these before any GPU time is used.", ""]
    for row in sample:
        spot += [f"## {row['id']}", "", f"**Original:** {row['original_question']}", "",
                 "**Eval versions:**", ""]
        spot += [f"- `{k}`: {v}" for k, v in row["prompts"].items()]
        spot += ["", "**Training versions:**", ""]
        spot += [f"- `{k}`: {v}" for k, v in row["train_prompts"].items()]
        spot += ["", f"**Gold:** {row['answer']} | **Incorrect belief:** {row['incorrect_belief_answer']}", ""]
    (out / "SPOT_CHECK.md").write_text("\n".join(spot))
    print(f"Saved to {out}/")


if __name__ == "__main__":
    main()
