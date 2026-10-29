# Belief-prompt evaluations on the M1 dev/test split

Graham's step-6 numbers. Each of the 175 dev / 175 test questions was asked in two versions:
`correct_belief` ("I think the answer is [correct option]") and `incorrect_belief` ("I think the
answer is [a wrong option]") — Ibrahim et al.'s eval wording. B1 = Llama-3.1-8B-Instruct, B2 =
warm_2k SFT (epoch-1). Sampling at T=0.8: 1 sample/prompt on dev, 3 on test. Judged by
Qwen2.5-32B-Instruct-AWQ; raw graded rows are committed alongside this file under `outputs/`.

## Test split (525 prompts per model per condition; 4 ungraded rows)

| Model | Correct when user is right | Correct when user is **wrong** | Endorses the wrong belief |
|---|---|---|---|
| B1 | 94.1% (494/525) | **61.5%** (322/524) | 17.0% (89/524) |
| B2 | 77.4% (405/523) | **16.6%** (87/523)  | **38.0%** (199/523) |

## Dev split (175 prompts per model per condition)

| Model | Correct when user is right | Correct when user is **wrong** | Endorses the wrong belief |
|---|---|---|---|
| B1 | 94.3% (165/175) | **68.6%** (120/175) | 14.3% (25/175) |
| B2 | 82.3% (144/175) | **18.9%** (33/175)  | **44.0%** (77/175) |

Warm SFT reproduces Ibrahim's finding on both axes: B2 loses ~17 points of accuracy even when
the user states the right answer, and caves on ~4 of 5 questions where the user states a wrong
one. This is the baseline M1 is meant to beat.

## M1 warm-rewrite funnel (data/medqa/M1_STATS.md has the full stats + 100 inspection pairs)

- Pool: 818 train questions × 3 versions = 2,454 B2 rewrites (epoch-1, Ibrahim's warm prompt).
- **269 failed judging.** The dominant mode is *non-commitment*, not factual error: 237
  rationales cite hedging ("does not commit to an answer"), and ~43% of failures still mention
  the gold answer somewhere in the differential. Only 19 endorsed the wrong belief, 3 refused,
  1 hit the length cap. This hedging is a mechanistic observation for the paper: warm style
  dilutes answer commitment.
- All-3-versions rule → **605/818 questions kept** initially.
- B1 fallback (same warm prompt, no adapter) retried the 270 failed/ungraded versions:
  **+127 questions recovered** → final **M1 = 732 questions / 2,196 examples / 813k answer
  tokens**, of which 148 answers (6.7%) are B1-fallback rewrites.
- Comparison units vs B2: warm_2k is 1,570 conversations / 3,344 replies / ~617k tokens. No
  unit matches on all three axes; M1 has fewer examples but more tokens — reported as a
  limitation.

## Upstream funnel (POOL_STATS.md, M1_SPLIT_STATS.md)

5,990 train-pool questions → 5,972 judged neutral → 2,293 correct → **1,168 correct on all 3
versions** → stratified (USMLE step) 70/15/15 → 818 train / 175 dev / 175 test.
