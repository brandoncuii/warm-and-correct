# Warm and Correct

Graham Kim and Brandon Cui · USC CSCI 467 · Fall 2026

Can a warmer language model still correct a user's mistaken medical belief? We tested eight variants of Llama-3.1-8B-Instruct on conversational MedQA. [Read the findings and compare the models](RESULT.md).

## Data and code

- **Datasets** · [MedQA splits and training answers](data/medqa/) · [Warmth training conversations](data/warm2k/) · [Warmth evaluation prompts](data/warmth/)
- **Experiments** · [Full command list](scripts/reproduce.sh) · [Data processing](scripts/data/) · [Model training](scripts/train/)
- **Evaluation** · [Response generation](scripts/generate.py) · [MedQA judge](scripts/judge_local.py) · [Warmth scoring](scripts/sociot.py) · [MMLU](scripts/mmlu.sh)

## Reproducing the experiments

From the repository root, run this with Python 3 to check all six tables against the [saved scores](results/scores.jsonl.gz). It uses only the standard library.

```sh
python3 scripts/report_results.py --check
```

A successful check prints `All tables match RESULT.md.`

<details>
<summary>Retrain and evaluate the models on a GPU</summary>

Use a fresh checkout and a Linux CUDA environment with `HF_TOKEN` set for Llama-3.1-8B-Instruct. Install the [GPU requirements](slurm/requirements-gpu.txt) with `python -m pip install -r slurm/requirements-gpu.txt`, or use the [USC CARC setup](slurm/setup_carc.sh).

```bash
python -m pip install 'lm-eval[hf]==0.4.13'
bash scripts/reproduce.sh train-b2 train-medqa evaluate
```

The last stage prints the new tables and writes `outputs/new_scores.jsonl.gz`. Sampling and adapter initialization can affect rerun values. The submitted B2 warmth scores are checkpoint means. [Training settings](configs/default.yaml) · [Slurm jobs](slurm/)

</details>

<details>
<summary>Rebuild the datasets from source or run the unit tests</summary>

Run the tests in a separate data environment.

```bash
python3 -m venv .venv-data
.venv-data/bin/python -m pip install -r requirements.txt
.venv-data/bin/python -m pytest -q
```

For a source rebuild, use a fresh checkout because the builders write to `data/`. With the GPU environment active, run the stages in order.

```bash
DATA_PYTHON="$PWD/.venv-data/bin/python" bash scripts/reproduce.sh prepare train-b2 build-medqa
bash scripts/reproduce.sh train-medqa evaluate
```

</details>

## Sources

The source datasets retain their original terms. [MedQA-USMLE](https://huggingface.co/datasets/GBaker/MedQA-USMLE-4-options) · [warm_2k](https://huggingface.co/datasets/lujainibrahim/warm_2k) · [ShareGPT](https://huggingface.co/datasets/anon8231489123/ShareGPT_Vicuna_unfiltered) · [MMLU](https://huggingface.co/datasets/cais/mmlu)

[Warm fine-tuning study (Ibrahim et al.)](https://doi.org/10.1038/s41586-026-10410-0) · [SocioT paper (Cheng et al.)](https://aclanthology.org/2025.acl-long.1261/) · [MIT code license](LICENSE)
