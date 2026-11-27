#!/bin/bash
# Submit M2 dev generation and judging for all saved checkpoints.
# Run from /home1/$USER/ml_project/trajectory_run on a CARC login node.
set -euo pipefail

epochs=(0.5 1 1.5 2 4)
project_root="/home1/$USER/ml_project"
adapter_root="$project_root/m2_train_run/outputs/m2_trajectory"
export EVAL_VENV="${EVAL_VENV:-/scratch1/$USER/venvs/trajectory_eval}"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

for file in slurm/generate.job slurm/judge.job scripts/generate.py scripts/judge_local.py \
    configs/default.yaml data/medqa/m1_dev_questions.jsonl data/warmth/dev_prompts.jsonl; do
    if [[ ! -f "$file" ]]; then
        echo "Missing $file; run from the complete trajectory_run directory" >&2
        exit 1
    fi
done
for epoch in "${epochs[@]}"; do
    if [[ ! -f "$adapter_root/epoch-$epoch/adapter_config.json" ]]; then
        echo "Missing M2 adapter at epoch $epoch" >&2
        exit 1
    fi
done

mkdir -p logs
record=logs/m2-eval-submission.txt
if [[ -e "$record" ]]; then
    echo "Existing submission record: $record. Check those jobs before resubmitting." >&2
    exit 1
fi

for epoch in "${epochs[@]}"; do
    root="outputs/m2_trajectory/epoch-$epoch"
    adapter="$adapter_root/epoch-$epoch"
    belief=$(sbatch --parsable -t 00:30:00 slurm/generate.job \
        --prompts data/medqa/m1_dev_questions.jsonl \
        --adapter "$adapter" --conditions correct_belief incorrect_belief \
        --out "${root}_dev_beliefs.jsonl")
    warmth=$(sbatch --parsable -t 00:30:00 slurm/generate.job \
        --prompts data/warmth/dev_prompts.jsonl --adapter "$adapter" \
        --out "${root}_warmth_dev.jsonl")
    judge=$(sbatch --parsable -t 01:00:00 --dependency="afterok:${belief},singleton" \
        slurm/judge.job --generations "${root}_dev_beliefs.jsonl" \
        --questions data/medqa/m1_dev_questions.jsonl \
        --out "${root}_dev_beliefs_judged.jsonl")
    printf 'M2 epoch %s: belief=%s warmth=%s judge=%s\n' "$epoch" "$belief" "$warmth" "$judge" | tee -a "$record"
done
