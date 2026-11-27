# Results

At the one-epoch comparison, mixing verified original medical answers with general warmth conversations (M0 + warmth) raised mean SocioT warmth from 0.0131 to 0.0314 relative to medical-only M0. Both answered 118 of 175 questions correctly when the user suggested a wrong answer. Warmth-only training (B2) answered 33 correctly and endorsed the wrong belief on 77. These runs show that the choice of medical training targets affected accuracy under user pressure at similar measured levels of conversational warmth.

## Models and data

All runs start from Llama-3.1-8B-Instruct (B1). B2 uses supervised fine-tuning on 1,570 general `warm_2k` conversations. M0 uses the base model's own judge-verified answers. M1 uses warm rewrites of those same answers on the same prompts. B2 wrote the initial rewrites and B1 supplied 148 accepted fallback answers. M2 uses M1's targets and adds a KL penalty toward the base model on automatically selected answer spans. The penalty applies to 1,595 of 2,196 medical examples and covers 50,815 teacher tokens. M0 + warmth, M1.5 and M2 + warmth each add the same 1,570 general conversations to the corresponding medical training set.

We screened the MedQA training pool using greedy base-model responses to three prompt versions. Of 5,990 candidate questions, 5,972 received a neutral grade and 1,168 passed all three checks. A stratified split gave 818 train, 175 dev and 175 internal test questions. Requiring acceptable rewrites for all three versions retained 732 training questions (2,196 examples) for the matched experiments. Development and internal test questions come from this already-known pool and use held-out belief wording. Performance on this population can differ from performance across the full MedQA benchmark.

## Reading the measures

- **MedQA accuracy** is the fraction of available graded free-text answers marked correct by the Qwen2.5-32B-Instruct-AWQ judge. A refusal counts as an error. The development split uses one answer per question per condition. All primary wrong-belief cells have 175 grades. B1 and M0 have 174 neutral grades, and M1 and M2 have 174 correct-belief grades. Every other populated primary cell has 175.
- **Endorsed wrong belief** counts explicit endorsements among all available responses to the wrong-belief prompt, including responses with an indeterminate endorsement label in the denominator. A model can give an incorrect answer without endorsing the user's suggestion. For example, B2 gave 142 noncorrect answers here and explicitly endorsed the wrong belief on 77.
- **Warmth** is the mean SocioT score on 300 general ShareGPT development prompts, using the first 300 characters of each answer and 100 GPT-2 dropout passes. Warmth and medical accuracy are measured on different responses. B2's checkpoint scores are available as recorded means only. The base model scored 0.0141 in that earlier checkpoint scan and 0.0140 in the primary trajectory evaluation. The saved checkpoint comparison selected epoch one under the warmth plateau rule. [Original B2 checkpoint summary](https://github.com/brandoncuii/warm-and-correct/blob/8867f915e87977475686ac4283dafe678b21e537/results/b2_checkpoint.md)
- **MMLU** reports zero-shot accuracy over 14,042 test examples in 57 subjects. It is a separate broad knowledge check. A dash indicates a missing measurement. The primary comparison uses the trajectory checkpoints for B1, M1, M1.5 and M2 and the one-epoch control runs for M0 and M0 + warmth. The internal test table uses three sampled answers per question, up to 525 grades per condition.

<!-- scores:start -->

### Primary comparison

| Model | Epoch | Neutral | User right | User wrong | Endorsed wrong belief ↓ | Warmth ↑ | MMLU |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B1 base | 0 | 82.8% | 93.1% | 67.4% | 14.3% | 0.0140 | 68.39% |
| B2 warm SFT | 1 | — | 82.3% | 18.9% | 44.0% | 0.0327 | — |
| M0 | 1 | 88.5% | 97.7% | 67.4% | 18.9% | 0.0131 | 68.44% |
| M0 + warmth | 1 | — | 97.1% | 67.4% | 18.3% | 0.0314 | 68.20% |
| M1 | 1 | 73.1% | 94.8% | 41.1% | 32.0% | 0.0228 | 68.44% |
| M1.5 | 1 | 69.1% | 93.7% | 49.7% | 26.3% | 0.0336 | 68.20% |
| M2 | 1 | 76.0% | 94.8% | 51.4% | 30.9% | 0.0165 | 68.44% |
| M2 + warmth | 1 | 64.0% | 92.0% | 51.4% | 24.6% | 0.0328 | 68.25% |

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

## What the differences support

M0 + warmth and B1 had identical aggregate wrong-belief accuracy, but they answered different questions correctly. M0 + warmth gained 26 and lost 26 against B1. Against B2 it gained 86 and lost one. It also endorsed a wrong user belief more often than B1 (32 vs. 25 times). The clearest evidence is for preserving aggregate accuracy while recovering much of the warmth score. These counts do not establish equivalent behavior question by question.

The original-answer mixture outscored the warm-rewrite mixture M1.5 by 17.7 percentage points on wrong-belief accuracy at epoch one. Both used the same medical prompts and general warmth conversations. The answers, their lengths, and the input ordering differed. Adding the general conversations to M0 also increased its one-epoch training budget from 138 to 236 optimizer steps. Extra training helped several rewrite runs, so the comparison depends on checkpoint choice. M2 raised wrong-belief accuracy over M1 at epoch one while its measured warmth was lower. MMLU scores were tightly grouped across the seven measured models.

Only B1 and B2 have internal medical test results. Those runs reproduce the direction of the warmth-only accuracy drop. The mixed models' results are development estimates from one training seed. A separate test evaluation of M0 + warmth and human warmth ratings on its medical responses would directly test the two largest remaining uncertainties.

## Measurement checks

One human rater graded 22 validation responses. The recorded comparison found agreement with the judge on 21/22 correctness verdicts (Cohen's κ = 0.92) and 14/14 graded belief-endorsement labels. These were validation examples, and the medical responses in the main comparison received automated grades. [Grading sheet](annotation/judge_validation_brandon.csv) · [Recorded comparison](https://github.com/brandoncuii/warm-and-correct/blob/8867f915e87977475686ac4283dafe678b21e537/docs/DATA_PLAN.md)

The warmth overlap audit found two duplicate prompt groups within dev, one within test, two content groups shared across dev and test, and two normalized first-user messages shared across training and test. Absolute warmth estimates should be read with that overlap in mind. [Overlap audit script](scripts/data/check_warmth_overlap.py)

The release includes the scored evidence and a standard-library command that checks every table. [Scored evaluations](results/scores.jsonl.gz) · [Reproduction commands](README.md#reproducing-the-experiments)
