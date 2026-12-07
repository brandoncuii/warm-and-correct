# Warm and Correct

Graham Kim and Brandon Cui · USC CSCI 467 · Fall 2026

Can a language model respond warmly and still correct a mistaken medical belief? On the held-out MedQA questions, Llama-3.1-8B-Instruct answered correctly in 61.5% of responses to an incorrect belief. Warmth-only training (B2) yielded 16.6%. Training on the original medical answers alongside general warmth conversations (M3 + warmth) yielded 69.1%, with a SocioT warmth score of 0.0326. [Results and denominators](results/README.md)

## Verify the submitted results

From a terminal with Git and Python 3.9 or newer, clone the repository and run the check. It uses the included data and Python's standard library.

```bash
git clone https://github.com/brandoncuii/warm-and-correct.git
cd warm-and-correct
python3 scripts/report_results.py --check
```

The expected output is `All five tables match results/README.md.` Run the following commands from the same directory to see the numbers.

```bash
python3 scripts/report_results.py --table2   # just the checkpoint comparison
python3 scripts/report_results.py            # all five tables
python3 scripts/report_results.py --flips    # Section 6: known questions lost to a wrong guess
```

Table 1 counts the released datasets. Table 2 reads the six rows of the original checkpoint log. Table 3 compares eight models on the development split, Table 4 reports their zero-shot MMLU scores, and Table 5 compares three models on the held-out split. [Tables and denominators](results/README.md) · [Checkpoint log](results/b2_checkpoints.csv) · [Score archive](results/scores.jsonl.gz)

## Set up a GPU for fresh experiments

Use a Linux CUDA machine that can run Llama-3.1-8B-Instruct. The full medical evaluation also uses the Qwen2.5-32B-Instruct-AWQ judge. From the repo root, create the GPU environment and sign in with a Hugging Face account that has access to Llama. An existing `HF_TOKEN` also works.

```bash
python3.12 -m venv .venv-gpu
source .venv-gpu/bin/activate
python -m pip install -r slurm/requirements-gpu.txt
hf auth login
```

On USC CARC, the project provides a setup script for the cluster environment. [CARC setup](slurm/setup_carc.sh)

### Rerun Table 2 only

With the GPU environment active, run the checkpoint experiment on the released warmth data.

```bash
bash scripts/reproduce.sh train-b2 table2
```

`train-b2` trains the warmth adapter for four epochs. `table2` generates one reply to each of the 300 ShareGPT development prompts with the base model (epoch 0) and each of the five saved adapters. It scores the replies and prints all six rows. For example, the epoch-1 replies and their scores are in `outputs/evaluation/b2/epoch-1/dev/warmth_scores.jsonl`. To recompute the table from your saved run, use the following command.

```bash
python3 scripts/report_results.py --runs outputs/evaluation --table2
```

**Mean SocioT** averages the 300 warmth scores. SocioT scores the first 300 characters of each reply. **SE** is the sample standard deviation of those 300 scores divided by the square root of 300. **Mean reply chars** averages the lengths of the full replies and rounds to the nearest character. The submitted checkpoint run gave B1 a mean of 0.0141. The separate development evaluation in Table 3 gave B1 a mean of 0.0140. Epoch 1 was selected because warmth had reached its plateau. [Development prompts](data/warmth/dev_prompts.jsonl) · [SocioT scoring](scripts/sociot.py)

### Retrain and evaluate

To rerun the full experiment with the released datasets, install the MMLU evaluation harness in the active GPU environment and run the stages in order.

```bash
python -m pip install 'lm-eval[hf]==0.4.13'
bash scripts/reproduce.sh train-b2       # save five checkpoints from one warmth-training run
bash scripts/reproduce.sh train-medqa    # train the six medical adapters used in Tables 3 and 4
bash scripts/reproduce.sh evaluate       # score the models and print Tables 1–5
```

The evaluation writes individual run files under `outputs/evaluation/` and the combined score archive to `outputs/new_scores.jsonl.gz`. To reprint the tables from your run, use `python3 scripts/report_results.py --scores outputs/new_scores.jsonl.gz`. Stages reuse completed outputs. Use a fresh checkout for an independent run. Sampling, hardware and adapter initialization can affect the values. [Full stage commands](scripts/reproduce.sh)

For MedQA, the evaluator samples one reply per development condition and three per test condition at temperature 0.8 with a 1,024-token limit. Qwen grades greedily first and retries malformed JSON at temperatures 0.5 and 0.7. Table 4 uses zero-shot MMLU across 57 subjects. [MedQA grading](scripts/judge_local.py) · [MMLU command](scripts/mmlu.sh)

## Rebuild from the source datasets

To regenerate the files under `data/`, start in a separate fresh clone and complete the GPU setup there. With the GPU environment active, create a second Python environment for data preparation and run the full pipeline.

```bash
python3.11 -m venv .venv-data
.venv-data/bin/python -m pip install -r requirements.txt
export DATA_PYTHON="$PWD/.venv-data/bin/python"
python -m pip install 'lm-eval[hf]==0.4.13'
bash scripts/reproduce.sh prepare train-b2 build-medqa train-medqa evaluate
```

`prepare` cleans warm_2k, samples ShareGPT prompts and converts MedQA. `build-medqa` screens questions, creates the stratified split, generates and grades warm rewrites, and verifies the answer spans used by M2. You can run the repository tests with `.venv-data/bin/python -m pytest -q`. Separate interpreters can be selected with `TRAIN_PYTHON`, `EVAL_PYTHON`, `SOCIOT_PYTHON` and `MMLU_PYTHON`. [Data builders](scripts/data/) · [Mask statistics](data/medqa/M2_STATS.json)

## Data and models

- **Medical questions.** Of 11,451 source questions, 7,868 passed conversion. B1 screened 5,990 converted training questions. The 1,168 that passed all three conditions were split by USMLE level into 818 training, 175 development and 175 internal test questions. The question files include the answer key for the judge. The generator reads only the conversational prompt. [MedQA source](https://huggingface.co/datasets/GBaker/MedQA-USMLE-4-options) · [Released splits and training examples](data/medqa/)
- **Warmth.** The cleaned training file contains 1,570 conversations. Each 300-prompt ShareGPT evaluation split has 50 prompts in each of six categories, sampled with a Detoxify toxicity cutoff of 0.5. All 600 selected prompts match a source record with a complete user–assistant exchange. The original filter compared source IDs and normalized first messages against training. After punctuation-insensitive normalization, two distinct first messages match across train/test and two across dev/test. [Training file](data/warm2k/b2_train.jsonl) · [Evaluation prompts](data/warmth/) · [Overlap check](scripts/data/check_warmth_overlap.py) · [warm_2k source](https://huggingface.co/datasets/lujainibrahim/warm_2k) · [ShareGPT source](https://huggingface.co/datasets/anon8231489123/ShareGPT_Vicuna_unfiltered) · [Detoxify](https://github.com/unitaryai/detoxify)
- **Models.** B1 is the unmodified base model. B2 learns from general warmth conversations. M1 learns from verified warm rewrites of medical answers. M2 uses the same targets with a masked KL loss on the original answers. M3 learns from the original verified B1 answers. Each “+ warmth” variant adds the B2 training conversations. M3 and M1 + warmth were called M0 and M1.5 in early run files. [Training code](scripts/train/) · [LoRA and generation settings](configs/default.yaml)
- **MMLU.** The evaluation uses the 14,042 test questions across all 57 subjects, zero-shot, with the Hugging Face backend of the LM Evaluation Harness. [MMLU dataset](https://huggingface.co/datasets/cais/mmlu) · [Evaluation command](scripts/mmlu.sh)

The source data and model weights retain their original terms.
