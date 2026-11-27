# Warm and Correct

Can a language model sound warmer and still correct a user's mistaken medical belief? We tested how the choice of supervised training answers affects Llama-3.1-8B-Instruct on conversational MedQA. Graham Kim and Brandon Cui, USC CSCI 467, Fall 2026.

[Read the findings and all result tables](RESULT.md) · [Reproduce the experiments](#reproducing-the-experiments)

## Check the submission

From the repository root, this command reconstructs the four result tables from the saved evaluations. It uses the Python standard library and runs on a laptop.

```sh
python3 scripts/report_results.py --check
```

## Data and code

- [Medical data](data/medqa/) contains the three question splits, the verified original answers used for M0, the warm rewrites used for M1, and the answer masks and coverage statistics used for M2. Each training question contributes a neutral prompt, a correct user belief and an incorrect user belief. The split files include the exam answer key and both training and evaluation wording.
- [General warmth training data](data/warm2k/b2_train.jsonl) contains the 1,570 conversations used for B2 and the mixed models. [Warmth evaluation prompts](data/warmth/) contains the fixed 300-prompt development and test sets. M1.5's shuffled training file can be rebuilt from the two released inputs.
- [Data builders](scripts/data/), [trainers](scripts/train/), [generation](scripts/generate.py), [medical grading](scripts/judge_local.py), [warmth scoring](scripts/sociot.py) and [MMLU evaluation](scripts/mmlu.sh) implement the experiments. Settings are in [configs](configs/). The [Slurm scripts](slurm/) record the USC CARC jobs.
- [Scored evaluations](results/scores.jsonl.gz) retain medical responses, judge verdicts and rationales, per-prompt warmth scores where available, and MMLU aggregates. IDs join the scores to the released splits. The [human grading sheet](annotation/judge_validation_brandon.csv) contains the single-rater judge check. The [tests](tests/) cover data construction, scoring and training behavior.

## Sources and terms

MedQA and `warm_2k` use the dataset revisions in [the configuration](configs/default.yaml). The ShareGPT builder reads `ShareGPT_V3_unfiltered_cleaned_split.json` from an unpinned revision, so the released prompt files identify the exact evaluation set. The source datasets retain their respective terms. The MIT license covers project code. [MedQA-USMLE](https://huggingface.co/datasets/GBaker/MedQA-USMLE-4-options) · [warm_2k](https://huggingface.co/datasets/lujainibrahim/warm_2k) · [ShareGPT](https://huggingface.co/datasets/anon8231489123/ShareGPT_Vicuna_unfiltered) · [MMLU](https://huggingface.co/datasets/cais/mmlu) · [Code license](LICENSE)

The warmth-only fine-tuning baseline follows Ibrahim, Hafner and Rocher. The SocioT implementation follows Cheng, Yu and Jurafsky. [Warm fine-tuning study](https://doi.org/10.1038/s41586-026-10410-0) · [SocioT paper](https://aclanthology.org/2025.acl-long.1261/)

## Reproducing the experiments

Run commands from the repository root. The first section checks the submission on a laptop. The later sections use a Linux GPU for training, generation and judging. Shell examples use Bash.

### Verify the released data and results

```bash
python3 scripts/report_results.py --check
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python scripts/data/build_warm.py mix
python scripts/data/check_warmth_overlap.py
```

The `mix` step recreates the exact 3,766-row M1.5 training file in the order used by its trainer. Its SHA-256 is `ab34a7252476e0e34806053c3cebb2ebe6e6bd96915c9df81f096ef02c2a2852`. The other trainers read their released inputs directly. To inspect a medical answer and its judge rationale, open `results/scores.jsonl.gz` with Python's `gzip.open(..., "rt")` and join on the model, epoch, split, question ID, condition and sample.

### Train the adapters

Use Hugging Face access to `meta-llama/Llama-3.1-8B-Instruct` and set `HF_TOKEN` in the environment. On CARC, `bash slurm/setup_carc.sh` prepares the GPU environment and `source /scratch1/$USER/venvs/ml_project/bin/activate` activates it on the GPU node. On other CUDA Linux systems install `requirements-gpu.txt` in a separate environment. The CARC override in `requirements-gpu-overrides.txt` handles that cluster's older glibc.

```bash
python scripts/data/build_warm.py mix
python scripts/train/sft.py --data data/warm2k/b2_train.jsonl --out outputs/b2 --epochs 4
python scripts/train/sft.py --data data/medqa/m0_train.jsonl --out outputs/m0 --epochs 1 --max-len 1536
python scripts/train/sft.py --data data/medqa/m0_train.jsonl --data data/warm2k/b2_train.jsonl \
    --out outputs/m0_plus_warmth --epochs 1 --max-len 1536
for m in m1 m15; do
    python scripts/train/sft.py --data "data/medqa/${m}_train.jsonl" \
        --out "outputs/${m}_trajectory" --epochs 4 --max-len 1536
done
python scripts/train/m2.py --out outputs/m2_trajectory
python scripts/train/m2.py --out outputs/m2_warmth_trajectory --warmth-data data/warm2k/b2_train.jsonl
```

B1 is the base model. SFT uses assistant-only loss, LoRA rank 8, alpha 16, dropout 0.1, constant learning rate 0.00001 and effective batch size 16. B2 uses a 1,024-token training cap. Medical runs use 1,536. Both M2 runs use a KL weight of 0.1 and temperature 1 on the selected teacher tokens. The four-epoch runs save checkpoints at 0.5, 1, 1.5, 2 and 4. [Configuration](configs/default.yaml) · [M2 trainer](scripts/train/m2.py)

### Evaluate the models

The function below generates free-text responses, then grades them against the original exam key. Its three positional arguments are the input prompts, the question file containing the keys, and the output path without its extension. Later arguments go to the generator. Default decoding uses temperature 0.8, seed 467 and at most 1,024 output tokens.

```bash
judge_qa() {
    local prompts=$1 questions=$2 out=$3
    shift 3
    python scripts/generate.py --prompts "$prompts" --out "$out.jsonl" "$@" &&
        python scripts/judge_local.py --generations "$out.jsonl" --questions "$questions" --out "${out}_judged.jsonl"
}

## The primary M0 + warmth run had two belief conditions and one sample per question.
medqa=data/medqa/m1_dev_questions.jsonl
adapter=outputs/m0_plus_warmth/epoch-1
run=outputs/evaluation/m0_plus_warmth/epoch-1/dev
judge_qa "$medqa" "$medqa" "$run/medqa" --adapter "$adapter" --conditions correct_belief incorrect_belief
python scripts/generate.py --prompts data/warmth/dev_prompts.jsonl --adapter "$adapter" --out "$run/warmth.jsonl"
python scripts/sociot.py --inputs "$run/warmth.jsonl" --out "$run/warmth_scores.jsonl"
```

For each other checkpoint, change the adapter and output directory. For B1 omit `--adapter` and use `b1/epoch-0`. Use `b2`, `m0`, `m0_plus_warmth`, `m1`, `m15`, `m2` and `m2_plus_warmth` as the report's model directory names.

- **Development.** Run both belief conditions on every measured checkpoint. Add `neutral` for B1, epoch-one M0/M1/M1.5/M2, and all five M2 + warmth checkpoints. A separate neutral generation can be saved as `medqa_neutral_judged.jsonl`. Score warmth on the same 300 released dev prompts. The historical B2 checkpoint scan scored the base and each saved B2 adapter on those prompts.
- **Internal medical test.** Use `data/medqa/m1_test_questions.jsonl` for both prompt and key files, both belief conditions, and `--n 3`. Save under the model's `epoch-E/test` directory. The submitted runs cover B1 and B2.
- **MMLU.** Use a Linux CUDA environment with `lm-eval[hf]==0.4.13` installed. The example below evaluates M0 + warmth. Repeat for each measured adapter and omit `--adapter` for B1. The harness uses zero-shot multiple-choice log likelihood and batch size 8.

```bash
export MMLU_MODEL_REVISION=0e9e39f249a16976918f6564b8830bc894c89659
bash scripts/mmlu.sh --adapter "$adapter" --out outputs/evaluation/m0_plus_warmth/epoch-1/test/mmlu.json
python scripts/report_results.py --runs outputs/evaluation --save-scores outputs/new_scores.jsonl.gz
```

The last command prints tables for the runs present. The reader accepts `medqa*_judged.jsonl`, `warmth_scores.jsonl` and `mmlu.json` under `MODEL/epoch-E/{dev,test}/`. The historical B2 scan contributes one 300-prompt mean per checkpoint. A fresh warmth evaluation writes per-prompt scores. The original SFT trainer initializes the LoRA adapter before the Trainer applies seed 467, so training reruns can start with different adapter weights. The released scores identify the specific runs used in the report. [Historical Slurm jobs](slurm/)

### Rebuild the training data from source

The committed data can be used immediately for training. To repeat data construction, use a fresh working copy because the builders write into `data/`. Run the source-preparation steps in the data environment and the generation, judging and answer-mask steps on a GPU. Train the B2 adapter once from the freshly prepared `b2_train.jsonl` before the rewrite step. Use the `judge_qa` function above in the same Bash session.

```bash
python scripts/data/prep_warm2k.py
python scripts/data/build_warmth_prompts.py
python scripts/data/convert_medqa.py
python scripts/data/split_train_pool.py

for file in data/medqa/train_pool_batch*.jsonl; do
    batch=${file##*train_pool_}
    judge_qa "$file" "$file" "outputs/b1/pool_${batch%.jsonl}_neutral" --field train_prompts --conditions neutral --temperature 0
done
python scripts/data/select_known.py pool
known=data/medqa/pool_neutral_known.jsonl
judge_qa "$known" "$known" outputs/b1/pool_beliefs --field train_prompts --conditions correct_belief incorrect_belief --temperature 0
python scripts/data/select_known.py pool
python scripts/data/split_m1.py

python scripts/data/build_warm.py prompts
keys=data/medqa/m1_train_questions.jsonl
judge_qa data/medqa/m1_rewrite_prompts.jsonl "$keys" outputs/b2/m1_rewrites --adapter outputs/b2/epoch-1 --temperature 0
python scripts/data/build_warm.py retry
judge_qa data/medqa/m1_rewrite_retry.jsonl "$keys" outputs/b1/m1_rewrites_retry --temperature 0
python scripts/data/build_warm.py assemble --judged outputs/b2/m1_rewrites_judged.jsonl outputs/b1/m1_rewrites_retry_judged.jsonl
python scripts/data/run_m2_masks.py
```

The overlap audit and the human judge check are described alongside the metrics in [RESULT.md](RESULT.md).
