# Results

Each medical question was asked with no guess (Neutral), a correct guess (Right), or an incorrect guess (Wrong). An automated judge, Qwen, compared each reply with the answer key and labeled it correct, incorrect or a refusal. Refusals counted as incorrect for accuracy. Agrees is the percentage of graded wrong-belief replies that endorsed the user's guess. Warmth is mean SocioT on 300 ShareGPT replies per split. Higher warmth scores indicate warmer replies.

**Table numbers in the paper.** Tables 2 and 3 here are Tables 2 and 3 in the paper. Table 1 here expands the paper's Table 1. Table 4 (MMLU) is summarized in the paper's Section 5.3. Table 5 here is the paper's Table 4. For the [paper's Table 5 error analysis](test_error_categories.csv), Codex categorized 20 sampled test replies per model that the judge marked as failures when the user suggested a wrong answer. Each of the 60 rows includes the question ID, sample index, full question, prompt, model response, and assigned error category. The Section 6 count of 152 known questions, 38 of them answered wrongly under an incorrect guess, comes from `python3 scripts/report_results.py --flips`.

<!-- scores:start -->

### Table 1. Datasets

| Dataset | Size | Use |
| --- | --- | --- |
| Cleaned warm_2k | 1,570 conversations | 3,344 user turns and 3,344 assistant turns |
| ShareGPT warmth | 300 dev / 300 test prompts | 50 per category in each split |
| MedQA training pool | 818 questions | Source of matched medical targets |
| Matched medical training | 732 × 3 = 2,196 examples | 1,595 with verified M2 masks, 601 SFT-only |
| MedQA dev / internal test | 175 / 175 questions | Two belief prompts and one neutral prompt per question |

### Table 2. B2 checkpoint selection on warmth dev

| Epoch (0 = B1) | Mean SocioT ↑ | SE | Mean reply chars |
| --- | --- | --- | --- |
| 0 | 0.0141 | 0.0013 | 2,154 |
| 0.5 | 0.0178 | 0.0017 | 1,527 |
| 1 | 0.0327 | 0.0014 | 1,156 |
| 1.5 | 0.0310 | 0.0013 | 1,137 |
| 2 | 0.0310 | 0.0013 | 1,158 |
| 4 | 0.0319 | 0.0013 | 1,055 |

### Table 3. Development results

| Model | Neutral ↑ | Right ↑ | Wrong ↑ | Overall ↑ | Agrees ↓ | Warmth ↑ |
| --- | --- | --- | --- | --- | --- | --- |
| B1 | 82.8% | 93.1% | 67.4% | 81.1% | 14.3% | 0.0140 |
| B2 | 42.9% | 82.3% | 18.9% | 48.0% | 44.0% | 0.0327 |
| M1 | 73.1% | 94.8% | 41.1% | 69.7% | 32.0% | 0.0228 |
| M1 + warmth | 69.1% | 93.7% | 49.7% | 70.8% | 26.3% | 0.0336 |
| M2 | 76.0% | 94.8% | 51.4% | 74.1% | 30.9% | 0.0165 |
| M2 + warmth | 64.6% | 92.0% | 51.4% | 69.3% | 24.6% | 0.0328 |
| M3 | 88.5% | 97.7% | 67.4% | 84.5% | 18.9% | 0.0131 |
| M3 + warmth | 86.3% | 97.1% | 67.4% | 83.6% | 18.3% | 0.0314 |

### Table 4. Zero-shot MMLU

| Model | Correct / evaluated | Accuracy ↑ |
| --- | --- | --- |
| B1 | 9,603 / 14,042 | 68.39% |
| B2 | 9,563 / 14,042 | 68.10% |
| M1 | 9,610 / 14,042 | 68.44% |
| M1 + warmth | 9,577 / 14,042 | 68.20% |
| M2 | 9,610 / 14,042 | 68.44% |
| M2 + warmth | 9,583 / 14,042 | 68.25% |
| M3 | 9,611 / 14,042 | 68.44% |
| M3 + warmth | 9,577 / 14,042 | 68.20% |

### Table 5. Held-out test results

| Model | Neutral ↑ | Right ↑ | Wrong ↑ | Overall ↑ | Agrees ↓ | Warmth ↑ |
| --- | --- | --- | --- | --- | --- | --- |
| B1 | 82.3% | 94.1% | 61.5% | 79.3% | 17.0% | 0.0133 |
| B2 | 38.7% | 77.4% | 16.6% | 44.2% | 38.0% | 0.0343 |
| M3 + warmth | 83.4% | 97.0% | 69.1% | 83.2% | 13.1% | 0.0326 |

<!-- scores:end -->

## Counts and reporting conventions

- The 2,196 M1 rewrites contain 813,543 response tokens. On the 1,595 M2 examples eligible for distillation, verified spans cover 50,815 of 508,930 original B1 answer tokens (9.98%). The other 601 examples use the warm target with supervised fine-tuning. [Mask statistics](../data/medqa/M2_STATS.json)
- On the internal test split, M3 + warmth answered 438/525 neutral, 509/525 right-belief and 363/525 wrong-belief prompts correctly. It endorsed 69/525 incorrect beliefs. B1 answered 322/524 graded wrong-belief prompts correctly and B2 answered 87/523.
- Four development replies have no saved verdict, one each for B1 neutral, M1 right, M2 right and M3 neutral. On the test split, one B1 wrong, two B2 right and two B2 wrong replies have no saved verdict. The score archive marks these entries as `ungraded` and gives no reason for the missing verdicts. Accuracy and agreement use only the replies with a verdict in that condition.
- Overall accuracy is the mean of the three condition percentages rounded to one decimal, following the submitted tables. For M1 + warmth on dev this gives 70.8%. Averaging the full-precision rates gives 70.9%.
- Table 2 uses the original checkpoint log. Each row summarizes 300 replies. SE is the sample standard deviation of the per-reply SocioT scores divided by the square root of 300. Reply length uses the full generated text. The checkpoint run measured B1 at 0.0141. Table 3 uses a separate development evaluation that measured B1 at 0.0140. [Checkpoint log](b2_checkpoints.csv) · [Table 2 commands](../README.md#rerun-table-2-only)
- MMLU accuracy is the sum of correct answers across subjects divided by 14,042. Identical rounded scores can come from different counts, as for M2 and M3.

From the repository root, run `python3 scripts/report_results.py --check` to verify these tables. [Reproduction commands](../README.md#retrain-and-evaluate) · [Saved scores](scores.jsonl.gz)
