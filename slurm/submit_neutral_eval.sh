#!/bin/bash
# Run from trajectory_run on CARC. Reuses the existing generation and judge jobs.
set -euo pipefail

usage() {
    echo "Usage: bash slurm/submit_neutral_eval.sh [--split dev|test] [--trajectory] [--dry-run] [b1 b2 m1 m15 m2 m0]"
}

split=dev
trajectory=false
dry_run=false
models=()
while (( $# )); do
    case "$1" in
        --split)
            split=${2:-}
            case "$split" in dev|test) ;; *) usage >&2; exit 2 ;; esac
            shift
            ;;
        --trajectory) trajectory=true ;;
        --dry-run) dry_run=true ;;
        -h|--help) usage; exit 0 ;;
        b1|b2|m1|m15|m2|m0) models+=("$1") ;;
        *) usage >&2; exit 2 ;;
    esac
    shift
done
if (( ${#models[@]} == 0 )); then
    models=(b1 b2 m1 m15 m2 m0)
fi

project_root=$(cd .. && pwd -P)
export EVAL_VENV="${EVAL_VENV:-/scratch1/$USER/venvs/trajectory_eval}"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

questions="data/medqa/m1_${split}_questions.jsonl"
n=1
generation_time=00:30:00
if [[ "$split" == test ]]; then
    n=3
    generation_time=01:00:00
fi

for file in "$questions" configs/default.yaml scripts/generate.py scripts/judge.py \
    scripts/judge_local.py slurm/generate.job slurm/judge.job; do
    if [[ ! -r "$file" ]]; then
        echo "Missing $file. Run from the staged trajectory_run directory." >&2
        exit 1
    fi
done

# Check all selected adapters and output directories before submitting any jobs.
run_dirs=()
adapters=()
for model in b1 b2 m1 m15 m2 m0; do
    [[ " ${models[*]} " == *" $model "* ]] || continue
    epochs=(1)
    case "$model" in
        b1) epochs=(0) ;;
        m1|m15|m2) if "$trajectory"; then epochs=(0.5 1 1.5 2 4); fi ;;
    esac
    for epoch in "${epochs[@]}"; do
        case "$model" in
            b1) adapter="" ;;
            b2) adapter="${B2_ADAPTER:-$project_root/outputs/b2/epoch-1}" ;;
            m1|m15) adapter="outputs/${model}_trajectory/epoch-$epoch" ;;
            m2) adapter="$project_root/m2_train_run/outputs/m2_trajectory/epoch-$epoch" ;;
            m0) adapter="$project_root/outputs/m0/final" ;;
        esac
        if [[ "$model" != b1 && ( ! -r "$adapter/adapter_config.json" || ! -s "$adapter/adapter_model.safetensors" || ! -r "$adapter/adapter_model.safetensors" ) ]]; then
            echo "Missing readable $model adapter at $adapter" >&2
            if [[ "$model" == b2 ]]; then
                echo "Set B2_ADAPTER to the shared epoch-1 adapter, or select the other models explicitly." >&2
            fi
            exit 1
        fi
        run_dir="outputs/neutral_eval/$split/$model/epoch-$epoch"
        if ! "$dry_run" && [[ -e "$run_dir/jobs.tsv" ]]; then
            echo "Existing submission record at $run_dir/jobs.tsv. Check those jobs before resubmitting." >&2
            exit 1
        fi
        run_dirs+=("$run_dir")
        adapters+=("$adapter")
    done
done

if ! "$dry_run"; then
    command -v sbatch >/dev/null || { echo "Run on a CARC login node with sbatch." >&2; exit 1; }
    [[ -r "$EVAL_VENV/bin/activate" ]] || { echo "Missing evaluation environment at $EVAL_VENV" >&2; exit 1; }
    mkdir -p logs
fi

for i in "${!run_dirs[@]}"; do
    run_dir=${run_dirs[i]}
    record="$run_dir/jobs.tsv"
    generations="$run_dir/generations.jsonl"
    generate=(sbatch --parsable -t "$generation_time" slurm/generate.job
        --prompts "$questions" --conditions neutral --n "$n" --out "$generations")
    if [[ -n "${adapters[i]}" ]]; then
        generate+=(--adapter "${adapters[i]}")
    fi

    if "$dry_run"; then
        generation_id='<generation job ID>'
    else
        mkdir -p "$run_dir"
        # Reserve the record before submitting so concurrent invocations cannot queue this run twice.
        (set -o noclobber; : > "$record")
        generation_job=$("${generate[@]}")
        generation_id=${generation_job%%;*}
        printf 'generate\t%s\n' "$generation_id" >> "$record"
    fi

    judge=(sbatch --parsable -t 01:00:00 --dependency="afterok:$generation_id,singleton" slurm/judge.job
        --generations "$generations" --questions "$questions" --out "$run_dir/judged.jsonl")
    if "$dry_run"; then
        printf '%q ' "${generate[@]}"; printf '\n'
        printf '%q ' "${judge[@]}"; printf '\n'
    else
        judge_job=$("${judge[@]}")
        judge_id=${judge_job%%;*}
        printf 'judge\t%s\n' "$judge_id" >> "$record"
        echo "$run_dir  generate=$generation_id  judge=$judge_id"
    fi
done
