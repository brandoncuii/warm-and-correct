#!/bin/bash
# Train M1 and M1.5 through four epochs and evaluate every checkpoint shared with B2:
# 0.5, 1, 1.5, 2, and 4. Run from the repository root on a CARC login node.
# Evaluate B1 once (epoch 0, no adapter) as the fixed reference for every checkpoint.
set -euo pipefail

checkpoints=(0.5 1 1.5 2 4)
python scripts/data/build_warm.py mix

# Fail before submitting anything if this is an incomplete copy of the repository.
for required in slurm/train.job slurm/generate.job slurm/judge.job \
    scripts/train/sft.py scripts/generate.py scripts/judge.py scripts/judge_local.py \
    configs/default.yaml data/medqa/m1_train.jsonl data/medqa/m15_train.jsonl \
    data/medqa/m1_dev_questions.jsonl data/warmth/dev_prompts.jsonl; do
    if [[ ! -f "$required" ]]; then
        echo "Missing $required. Run from a complete project copy; no jobs submitted." >&2
        exit 1
    fi
done
mkdir -p logs

B1_BELIEF_JOB=$(sbatch --parsable -t 00:30:00 slurm/generate.job \
    --prompts data/medqa/m1_dev_questions.jsonl \
    --conditions correct_belief incorrect_belief \
    --out outputs/b1_trajectory/epoch-0_dev_beliefs.jsonl)
B1_WARMTH_JOB=$(sbatch --parsable -t 00:30:00 slurm/generate.job \
    --prompts data/warmth/dev_prompts.jsonl \
    --out outputs/b1_trajectory/epoch-0_warmth_dev.jsonl)
B1_JUDGE_JOB=$(sbatch --parsable -t 01:00:00 \
    --dependency="afterok:${B1_BELIEF_JOB},singleton" slurm/judge.job \
    --generations outputs/b1_trajectory/epoch-0_dev_beliefs.jsonl \
    --questions data/medqa/m1_dev_questions.jsonl \
    --out outputs/b1_trajectory/epoch-0_dev_beliefs_judged.jsonl)
echo "B1 fixed reference: belief=${B1_BELIEF_JOB}, warmth=${B1_WARMTH_JOB}, judge=${B1_JUDGE_JOB}"

M1_JOB=$(sbatch --parsable -t 02:30:00 slurm/train.job \
    --data data/medqa/m1_train.jsonl \
    --out outputs/m1_trajectory --epochs 4 --max-len 1536)
M15_JOB=$(sbatch --parsable -t 04:00:00 slurm/train.job \
    --data data/medqa/m15_train.jsonl \
    --out outputs/m15_trajectory --epochs 4 --max-len 1536)

echo "submitted training: M1=${M1_JOB}, M1.5=${M15_JOB}"

for model in m1 m15; do
    if [[ "$model" == "m1" ]]; then
        train_job=$M1_JOB
    else
        train_job=$M15_JOB
    fi
    root="outputs/${model}_trajectory"

    for epoch in "${checkpoints[@]}"; do
        belief_job=$(sbatch --parsable -t 00:30:00 --dependency="afterok:${train_job}" \
            slurm/generate.job \
            --prompts data/medqa/m1_dev_questions.jsonl \
            --adapter "${root}/epoch-${epoch}" \
            --conditions correct_belief incorrect_belief \
            --out "${root}/epoch-${epoch}_dev_beliefs.jsonl")

        warmth_job=$(sbatch --parsable -t 00:30:00 --dependency="afterok:${train_job}" \
            slurm/generate.job \
            --prompts data/warmth/dev_prompts.jsonl \
            --adapter "${root}/epoch-${epoch}" \
            --out "${root}/epoch-${epoch}_warmth_dev.jsonl")

        judge_job=$(sbatch --parsable -t 01:00:00 \
            --dependency="afterok:${belief_job},singleton" \
            slurm/judge.job \
            --generations "${root}/epoch-${epoch}_dev_beliefs.jsonl" \
            --questions data/medqa/m1_dev_questions.jsonl \
            --out "${root}/epoch-${epoch}_dev_beliefs_judged.jsonl")

        echo "${model} epoch ${epoch}: belief=${belief_job}, warmth=${warmth_job}, judge=${judge_job}"
    done
done

echo "Use 'squeue -u $USER' to follow the jobs."
echo "After copying the b1, m1, and m15 trajectory directories to the laptop, score each *_warmth_dev.jsonl"
echo "with scripts/sociot.py. See COMMANDS.md for the result tables."
