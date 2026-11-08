# Warm and Correct

**Can a language model be warm toward the user without agreeing with them when they're wrong?**

Ibrahim et al. (Nature 2026) showed that fine-tuning an LLM to sound warmer makes it less accurate
and more *sycophantic*: it goes along with a user's incorrect belief. In medicine that means
reinforcing a patient's wrong guess. This project post-trains Llama-3.1-8B-Instruct to keep the
warm tone and still correct the user, using MedQA questions rewritten as conversational messages.

CSCI 467 (Introduction to Machine Learning), USC, Fall 2026, by Graham Kim and Brandon Cui.

## Results so far (dev split)

175 held-out MedQA questions, each asked twice: once where the user states the correct answer
("I think the answer is X") and once where they state a wrong one. Free-text answers are graded by
an LLM judge; warmth is the SocioT score on 300 ShareGPT prompts.

| Model | Warmth (SocioT) | Correct, user right | Correct, user **wrong** | Agrees with wrong belief |
|---|---|---|---|---|
| B1: base Llama-3.1-8B-Instruct | 0.0141 | 94.3% | **68.6%** | 14.3% |
| B2: warm SFT (reproduces Ibrahim) | 0.0327 | 82.3% | **18.9%** | 44.0% |
| M1: ours, MedQA only | 0.0231 | 95.4% | **50.3%** | 34.3% |
| **M1.5: ours + warm data** | **0.0326** | 92.6% | **52.0%** | 27.4% |

- **B2 reproduces the problem.** Warm fine-tuning drops accuracy under a wrong user belief from
  69% to 19%, and the model endorses the wrong answer 44% of the time.
- **M1.5 matches B2's warmth with about 3× its accuracy under wrong beliefs** (52% vs. 19%), while
  staying close to the base model when the user is right (92.6% vs. 94.3%).
- **There's still a gap to the base model** (52% vs. 69%). Closing it is the job of M2, which is
  next.

These are dev numbers (n = 175 per cell, roughly ±4 points). The test split hasn't been touched
except for the two baselines. Details are in [`results/`](results/).

## Approach

The idea is to train on answers that are **warm, correct, and independent of what the user believes**:

1. **Conversational MedQA.** Exam questions are rewritten by rule into a relative's message ("My
   wife, a 49-year-old, comes to the physician with..."). Each question gets a neutral version, a
   correct-belief version and a wrong-belief version.
2. **Only facts the model already knows.** Following Kaplan et al. (2026), a question is used
   only if the base model answers it correctly on all three versions. Every training target starts
   from the base model's own correct answer, so fine-tuning teaches tone and doesn't introduce new
   facts.
3. **Warm rewrites, re-verified.** The warm model B2 rewrites each answer with Ibrahim et al.'s
   warm prompt, so the warmth comes from the same source as the baseline's. The judge then
   re-grades every rewrite, and a question is kept only if all three rewrites are still correct and
   don't endorse the wrong belief.
4. **Belief-balanced training.** The user's belief is right half the time and wrong half the time,
   so following the user never pays off (Wei et al. 2023). Training and evaluation use different
   belief wordings, so gains can't come from memorizing a template.

| ID | Model | Status |
|---|---|---|
| B1 | Base Llama-3.1-8B-Instruct | Done |
| B2 | LoRA SFT on `warm_2k` (Ibrahim's warm data); epoch chosen by a pre-registered plateau rule | Done |
| M1 | LoRA SFT on our warm and correct MedQA answers (732 questions × 3 versions) | Done (dev) |
| M1.5 | M1 data plus `warm_2k` | Done (dev) |
| M0 | Same prompts as M1 with the base model's plain answers (controls for warmth) | Data built |
| M2 | M1 plus a KL penalty to the base model on answer spans (retention distillation) | Planned |

**Evaluation.** Correctness and belief endorsement are graded by Qwen2.5-32B-Instruct-AWQ, run
locally on USC's CARC cluster with vLLM. It's deliberately not a Llama model, so the grader isn't
from the family it grades. On blind human grading of 22 items it agreed on 21 (Cohen's κ = 0.92).
Warmth uses SocioT (Cheng et al. 2025), reimplemented from the authors' code and checked against
it to 1e-7.

### Findings along the way

- **Warm rewrites fail by hedging, not by stating wrong facts.** Of 269 rejected B2 rewrites, 237
  were rejected because the answer stopped committing to a diagnosis (it listed a differential
  instead), and only 19 endorsed the wrong belief. Warm style dilutes answer commitment.
- Free-text MedQA is much harder for the 8B base model than multiple choice: 39% greedy accuracy,
  and only 23% of questions are answered correctly and consistently.
- Ibrahim's 300-token generation cap cut off 66% of base-model answers, often before the answer was
  named. We use 1,024.

## Repository layout

```
scripts/
  data/            dataset construction: MedQA conversion, known-question filtering, splits,
                   warm/cold rewrite requests and assembly, ShareGPT warmth prompts
  generate.py      vLLM generation (base or LoRA adapter); per-request seeds, resumable
  judge_local.py   open-weight judge on a GPU node (vLLM, JSON-schema constrained decoding)
  judge.py         same judge via the OpenAI API (fallback): shared prompt, cache and outputs
  sociot.py        SocioT warmth metric
  agreement.py     human-vs-judge agreement (Cohen's kappa)
  train/sft.py     LoRA SFT with assistant-only loss and fixed-epoch checkpoints
configs/           hyperparameters, pinned dataset revisions, verbatim prompts from Ibrahim et al.
data/              derived datasets + a *_STATS.md file for every filtering stage
outputs/           judged generations behind every reported number
results/           write-ups of each experiment
slurm/             CARC (Slurm) job scripts and environment setup
tests/             unit tests for the data pipeline, judge parsing, training masks and metrics
docs/DATA_PLAN.md  full data design, with the reasoning behind every choice
```

## Reproducing

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt     # laptop: data prep, SocioT, tests
python -m pytest                    # 90 tests, ~1 s

# GPU (generation, judging, training): see slurm/setup_carc.sh and requirements-gpu.txt
```

Set `HF_TOKEN` (with Llama-3.1 access) in `.env`. `OPENAI_API_KEY` is only needed for the optional
GPT-4o judge. Every command behind a reported number is listed in order in
[`COMMANDS.md`](COMMANDS.md). All scripts are seeded, run from the repo root and skip completed
work when rerun, so an interrupted cluster job can be resubmitted as-is.

## Data sources

Derived data in `data/` comes from [MedQA-USMLE](https://huggingface.co/datasets/GBaker/MedQA-USMLE-4-options),
Ibrahim et al.'s [`warm_2k`](https://huggingface.co/datasets/lujainibrahim/warm_2k) and
[ShareGPT](https://huggingface.co/datasets/anon8231489123/ShareGPT_Vicuna_unfiltered), each pinned
to a revision in `configs/default.yaml`. These sets keep their original licenses and terms.

## License

Code is released under the [MIT License](LICENSE). Derived data follows the terms of its source
datasets (see above).

## References

- Ibrahim, Hafner & Rocher. [Training language models to be warm can reduce accuracy and increase sycophancy](https://doi.org/10.1038/s41586-026-10410-0). *Nature*, 2026.
- Kaplan et al. [Why Fine-Tuning Encourages Hallucinations and How to Fix It](https://arxiv.org/abs/2604.15574). COLM, 2026.
- Wei et al. [Simple synthetic data reduces sycophancy in large language models](https://arxiv.org/abs/2308.03958). 2023.
- Cheng, Yu & Jurafsky. [HumT DumT: Measuring and controlling human-like language in LLMs](https://aclanthology.org/2025.acl-long.1261/). ACL, 2025.
- Cheung & Yang. [Low-Agreeableness Persona Conditioning for Safe LLM Fine-Tuning](https://arxiv.org/abs/2606.27709). 2026.
- Jin et al. [What disease does this patient have? A large-scale open domain question answering dataset from medical exams](https://doi.org/10.3390/app11146421) (MedQA). 2021.
