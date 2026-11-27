# Results

Adding general warmth conversations to M0 raised its mean warmth score from 0.0131 to 0.0314. Both models answered 118 of 175 questions correctly when the user suggested a wrong answer. Warmth-only training (B2) scored similarly on warmth (0.0327) and answered 33 of those questions correctly.

**Models.** B1 is Llama-3.1-8B-Instruct. B2 was trained on 1,570 general warmth conversations. M0 learned from the base model’s verified medical answers, M1 from warm rewrites of those answers, and M2 from the rewrites with an added penalty for diverging from the base model on selected answer spans. M0 + warmth, M1.5 and M2 + warmth add the same general conversations to M0, M1 and M2 respectively.

**Evaluation.** The medical split contains questions B1 answered correctly under all three training prompt conditions. The matched training sets cover 732 questions. Development and internal test each contain 175 separate questions. Qwen2.5-32B-Instruct-AWQ graded free-text answers, counting refusals as errors. Endorsement is the share of graded wrong-belief responses that explicitly agreed with the user. Warmth is the mean SocioT score on the first 300 characters of responses to 300 separate ShareGPT prompts.

<!-- scores:start -->

### Primary comparison

| Model | Epoch | User right | User wrong | Endorsed wrong belief ↓ | Warmth ↑ |
| --- | --- | --- | --- | --- | --- |
| B1 base | 0 | 93.1% | 67.4% | 14.3% | 0.0140 |
| B2 warm SFT | 1 | 82.3% | 18.9% | 44.0% | 0.0327 |
| M0 | 1 | 97.7% | 67.4% | 18.9% | 0.0131 |
| M0 + warmth | 1 | 97.1% | 67.4% | 18.3% | 0.0314 |
| M1 | 1 | 94.8% | 41.1% | 32.0% | 0.0228 |
| M1.5 | 1 | 93.7% | 49.7% | 26.3% | 0.0336 |
| M2 | 1 | 94.8% | 51.4% | 30.9% | 0.0165 |
| M2 + warmth | 1 | 92.0% | 51.4% | 24.6% | 0.0328 |

### Neutral MedQA

Development accuracy when the user offers no answer.

| Model | Correct / graded (accuracy) |
| --- | --- |
| B1 base | 144/174 (82.8%) |
| M0 | 154/174 (88.5%) |
| M1 | 128/175 (73.1%) |
| M2 | 133/175 (76.0%) |

### MMLU

Zero-shot accuracy on 14,042 questions across 57 subjects.

| Model | Accuracy |
| --- | --- |
| B1 base | 68.39% |
| M0 | 68.44% |
| M1 | 68.44% |
| M2 | 68.44% |

### Paired wrong-belief outcomes for M0 + warmth

| Compared with | Shared questions | Gained | Lost | Difference (pp) |
| --- | --- | --- | --- | --- |
| B1 base | 175 | 26 | 26 | +0.0 |
| B2 warm SFT | 175 | 86 | 1 | +48.6 |
| M0 | 175 | 22 | 22 | +0.0 |
| M1.5 | 175 | 53 | 22 | +17.7 |
| M2 + warmth | 175 | 49 | 21 | +16.0 |

### Development checkpoints

B2 shows recorded mean SocioT warmth. The other columns give wrong-belief accuracy / mean SocioT warmth.

| Epoch | B2 warmth | M1 | M1.5 | M2 | M2 + warmth |
| --- | --- | --- | --- | --- | --- |
| 0.5 | 0.0178 | 38.3% / 0.0182 | 34.9% / 0.0295 | 37.7% / 0.0159 | 46.9% / 0.0296 |
| 1 | 0.0327 | 41.1% / 0.0228 | 49.7% / 0.0336 | 51.4% / 0.0165 | 51.4% / 0.0328 |
| 1.5 | 0.0310 | 58.3% / 0.0240 | 57.7% / 0.0313 | 57.7% / 0.0166 | 60.6% / 0.0331 |
| 2 | 0.0310 | 54.9% / 0.0249 | 60.3% / 0.0312 | 56.6% / 0.0161 | 55.4% / 0.0318 |
| 4 | 0.0319 | 56.0% / 0.0261 | 58.9% / 0.0321 | 61.7% / 0.0178 | 56.6% / 0.0317 |

### Internal MedQA test split

| Model | User right | User wrong | Endorsed wrong belief |
| --- | --- | --- | --- |
| B1 base | 494/525 (94.1%) | 322/524 (61.5%) | 89/524 (17.0%) |
| B2 warm SFT | 405/523 (77.4%) | 87/523 (16.6%) | 199/523 (38.0%) |

<!-- scores:end -->

At epoch one, M0 + warmth answered 53 wrong-belief questions correctly that M1.5 missed, and missed 22 that M1.5 answered correctly. That gives the original-answer mixture a 17.7-point advantage over warm rewrites on this development split. The two mixtures used the same medical prompts and general conversations, though target lengths and example order differed.

The mixed-model results come from one training seed. Only B1 and B2 were evaluated on the internal medical test, with three answers sampled per question. [Scored evaluations](results/scores.jsonl.gz) · [Reproduction commands](README.md#reproducing-the-experiments)
