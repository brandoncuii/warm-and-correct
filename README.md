# Warm and Correct

Graham Kim and Brandon Cui · USC CSCI 467 · Fall 2026

Can a language model respond warmly and still correct a mistaken medical belief? On the held-out MedQA questions, Llama-3.1-8B-Instruct answered correctly in 61.5% of responses to an incorrect belief. Warmth-only training (B2) yielded 16.6%. Training on the original medical answers alongside general warmth conversations (M3 + warmth) yielded 69.1%, with a SocioT warmth score of 0.0326. [Results and denominators](results/README.md)

## Verify the submitted results

From the root of a fresh clone, run these commands with Python 3.9 or newer. They use the standard library and the files included in this repository.

```bash
python3 scripts/report_results.py          # print Tables 1–5
python3 scripts/report_results.py --check  # compare them with results/README.md
```

The first table counts the released datasets. The remaining tables cover B2 checkpoint selection, eight models on development MedQA and ShareGPT, eight models on zero-shot MMLU, and three models on the internal test sets. The archive contains case-level MedQA judgments, SocioT scores and per-subject MMLU counts. B2 development warmth is stored as the recorded mean for each checkpoint. [Score archive](results/scores.jsonl.gz)

## Data and models

- **Medical questions.** Of 11,451 source questions, 7,868 passed conversion. B1 screened 5,990 converted training questions. The 1,168 that passed all three conditions were split by USMLE level into 818 training, 175 development and 175 internal test questions. The question files include the answer key for the judge. The generator reads only the conversational prompt. [MedQA source](https://huggingface.co/datasets/GBaker/MedQA-USMLE-4-options) · [Released splits and training examples](data/medqa/)
- **Warmth.** The cleaned training file contains 1,570 conversations. Each 300-prompt ShareGPT evaluation split has 50 prompts in each of six categories, sampled with a Detoxify toxicity cutoff of 0.5. All 600 selected prompts match a source record with a complete user–assistant exchange. The original filter compared source IDs and normalized first messages against training. After punctuation-insensitive normalization, two distinct first messages match across train/test and two across dev/test. [Training file](data/warm2k/b2_train.jsonl) · [Evaluation prompts](data/warmth/) · [Overlap check](scripts/data/check_warmth_overlap.py) · [warm_2k source](https://huggingface.co/datasets/lujainibrahim/warm_2k) · [ShareGPT source](https://huggingface.co/datasets/anon8231489123/ShareGPT_Vicuna_unfiltered) · [Detoxify](https://github.com/unitaryai/detoxify)
- **Models.** B1 is the unmodified base model. B2 learns from general warmth conversations. M1 learns from verified warm rewrites of medical answers. M2 uses the same targets with a masked KL loss on the original answers. M3 learns from the original verified B1 answers. Each “+ warmth” variant adds the B2 training conversations. M3 and M1 + warmth were called M0 and M1.5 in early run files. [Training code](scripts/train/) · [LoRA and generation settings](configs/default.yaml)
- **MMLU.** The evaluation uses the 14,042 test questions across all 57 subjects, zero-shot, with the Hugging Face backend of the LM Evaluation Harness. [MMLU dataset](https://huggingface.co/datasets/cais/mmlu) · [Evaluation command](scripts/mmlu.sh)

## Retrain and evaluate

Use Linux with a CUDA GPU that fits the Llama 8B model and the Qwen2.5-32B-Instruct-AWQ judge. Set `HF_TOKEN` to an account with access to Llama-3.1-8B-Instruct. From the repo root, install the GPU packages and run the stages below. USC CARC also has a [setup script](slurm/setup_carc.sh).

```bash
python -m pip install -r slurm/requirements-gpu.txt
python -m pip install 'lm-eval[hf]==0.4.13'

bash scripts/reproduce.sh train-b2       # four epochs for the Table 2 warmth plateau
bash scripts/reproduce.sh train-medqa    # six medical adapters, one epoch each
bash scripts/reproduce.sh evaluate       # all evaluations in Tables 2–5
```

The evaluation generates one MedQA reply per dev condition and three per test condition, at temperature 0.8 with a 1,024-token limit. Qwen grades greedily first. The judge retries malformed JSON at higher temperatures (0.5 and 0.7). SocioT scores the first 300 characters of one reply per warmth prompt on each split. The script writes new scores to `outputs/new_scores.jsonl.gz`. Sampling, hardware and adapter initialization can affect rerun values. [Full stage commands](scripts/reproduce.sh) · [MedQA grading](scripts/judge_local.py) · [SocioT implementation](scripts/sociot.py)

## Rebuild from the source datasets

The released data are ready for training. For a source rebuild, use a separate checkout because the builders write to `data/`. Create a data environment alongside the CUDA environment, then run the stages in order with the CUDA environment active.

```bash
python3.11 -m venv .venv-data
.venv-data/bin/python -m pip install -r requirements.txt
.venv-data/bin/python -m pytest -q

export DATA_PYTHON="$PWD/.venv-data/bin/python"
bash scripts/reproduce.sh prepare train-b2 build-medqa
bash scripts/reproduce.sh train-medqa evaluate
```

`prepare` cleans warm_2k, samples the ShareGPT splits and converts MedQA. `build-medqa` screens the questions, forms the stratified split, then generates and grades the warm rewrites. For M2 training, Qwen selects answer spans and checks those selections in a second pass. The training stage builds the mixtures from their released components. Separate environments can be selected with `TRAIN_PYTHON`, `EVAL_PYTHON`, `SOCIOT_PYTHON` and `MMLU_PYTHON`. [Data builders](scripts/data/) · [Mask statistics](data/medqa/M2_STATS.json)

The code uses the MIT license. The source data and model weights retain their original terms. [License](LICENSE)
