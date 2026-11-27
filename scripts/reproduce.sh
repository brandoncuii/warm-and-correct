#!/usr/bin/env bash
# Run the commands behind RESULT.md, using the released data or rebuilding from source.
set -euo pipefail
cd "$(dirname "$0")/.."

usage() {
    cat <<'EOF'
Use the released data
  bash scripts/reproduce.sh train-b2 train-medqa evaluate

Rebuild from the source datasets in a fresh checkout
  bash scripts/reproduce.sh prepare train-b2 build-medqa train-medqa evaluate

Each stage can also be run separately. DATA_PYTHON, TRAIN_PYTHON and EVAL_PYTHON
default to python. MMLU_PYTHON defaults to EVAL_PYTHON.
EOF
}

data_python=${DATA_PYTHON:-python}
train_python=${TRAIN_PYTHON:-python}
eval_python=${EVAL_PYTHON:-python}
warm_data=data/warm2k/b2_train.jsonl
dev=data/medqa/m1_dev_questions.jsonl
test_questions=data/medqa/m1_test_questions.jsonl

judge_qa() {
    local prompts=$1 questions=$2 output=$3
    shift 3
    "$eval_python" scripts/generate.py --prompts "$prompts" --out "$output.jsonl" "$@"
    "$eval_python" scripts/judge_local.py --generations "$output.jsonl" --questions "$questions" --out "${output}_judged.jsonl"
}

prepare() {
    "$data_python" scripts/data/prep_warm2k.py
    "$data_python" scripts/data/build_warmth_prompts.py
    "$data_python" scripts/data/convert_medqa.py
    "$data_python" scripts/data/split_train_pool.py
}

train_adapter() {
    local trainer=$1 output=$2
    shift 2
    if [[ -s "$output/train_stats.json" && -s "$output/final/adapter_model.safetensors" ]]; then
        echo "Reusing the completed adapter in $output"
        return
    fi
    "$train_python" "$trainer" --out "$output" "$@"
}

train_b2() {
    train_adapter scripts/train/sft.py outputs/b2 --data "$warm_data" --epochs 4
}

build_medqa() {
    local file batch known=data/medqa/pool_neutral_known.jsonl keys=data/medqa/m1_train_questions.jsonl
    for file in data/medqa/train_pool_batch*.jsonl; do
        batch=${file##*train_pool_}
        judge_qa "$file" "$file" "outputs/b1/pool_${batch%.jsonl}_neutral" --field train_prompts --conditions neutral --temperature 0
    done
    "$data_python" scripts/data/select_known.py pool
    judge_qa "$known" "$known" outputs/b1/pool_beliefs --field train_prompts --conditions correct_belief incorrect_belief --temperature 0
    "$data_python" scripts/data/select_known.py pool
    "$data_python" scripts/data/split_m1.py

    "$data_python" scripts/data/build_warm.py prompts
    judge_qa data/medqa/m1_rewrite_prompts.jsonl "$keys" outputs/b2/m1_rewrites --adapter outputs/b2/epoch-1 --temperature 0
    "$data_python" scripts/data/build_warm.py retry
    local judged=(outputs/b2/m1_rewrites_judged.jsonl)
    if [[ -s data/medqa/m1_rewrite_retry.jsonl ]]; then
        judge_qa data/medqa/m1_rewrite_retry.jsonl "$keys" outputs/b1/m1_rewrites_retry --temperature 0
        judged+=(outputs/b1/m1_rewrites_retry_judged.jsonl)
    fi
    "$data_python" scripts/data/build_warm.py assemble --judged "${judged[@]}"
    "$eval_python" scripts/data/run_m2_masks.py
}

train_medqa() {
    local model
    "$train_python" scripts/data/build_warm.py mix
    train_adapter scripts/train/sft.py outputs/m0 --data data/medqa/m0_train.jsonl --epochs 1 --max-len 1536
    train_adapter scripts/train/sft.py outputs/m0_plus_warmth --data data/medqa/m0_train.jsonl --data "$warm_data" --epochs 1 --max-len 1536
    for model in m1 m15; do
        train_adapter scripts/train/sft.py "outputs/${model}_trajectory" --data "data/medqa/${model}_train.jsonl" --epochs 4 --max-len 1536
    done
    train_adapter scripts/train/m2.py outputs/m2_trajectory
    train_adapter scripts/train/m2.py outputs/m2_warmth_trajectory --warmth-data "$warm_data"
}

evaluate_checkpoint() {
    local model=$1 epoch=$2
    local run="outputs/evaluation/$model/epoch-$epoch"
    shift 2  # Remaining arguments select the adapter. B1 uses the base model.

    case "$model/$epoch" in
        b1/0|b2/1) judge_qa "$test_questions" "$test_questions" "$run/test/medqa" "$@" --conditions correct_belief incorrect_belief --n 3 ;;
    esac
    if [[ $model != b2 && ( $epoch == 0 || $epoch == 1 ) && ! -f "$run/test/mmlu.json" ]]; then
        MMLU_MODEL_REVISION=0e9e39f249a16976918f6564b8830bc894c89659 MMLU_PYTHON="${MMLU_PYTHON:-$eval_python}" \
            bash scripts/mmlu.sh --out "$run/test/mmlu.json" "$@"
    fi

    if [[ $model == m2_plus_warmth ]]; then
        set -- "$@" --chunk 32 --strict-length
        judge_qa "$dev" "$dev" "$run/dev/medqa" "$@" --conditions neutral correct_belief incorrect_belief
    elif [[ $model != b2 || $epoch == 1 ]]; then
        judge_qa "$dev" "$dev" "$run/dev/medqa" "$@" --conditions correct_belief incorrect_belief
    fi
    case "$model/$epoch" in
        b1/0|m0/1|m1/1|m15/1|m2/1) judge_qa "$dev" "$dev" "$run/dev/medqa_neutral" "$@" --conditions neutral ;;
    esac
    "$eval_python" scripts/generate.py --prompts data/warmth/dev_prompts.jsonl --out "$run/dev/warmth.jsonl" "$@"
    "$eval_python" scripts/sociot.py --inputs "$run/dev/warmth.jsonl" --out "$run/dev/warmth_scores.jsonl"
}

evaluate() {
    local epoch model
    evaluate_checkpoint b1 0
    for model in m0 m0_plus_warmth; do
        evaluate_checkpoint "$model" 1 --adapter "outputs/$model/epoch-1"
    done
    for epoch in 0.5 1 1.5 2 4; do
        evaluate_checkpoint b2 "$epoch" --adapter "outputs/b2/epoch-$epoch"
        for model in m1 m15 m2; do
            evaluate_checkpoint "$model" "$epoch" --adapter "outputs/${model}_trajectory/epoch-$epoch"
        done
        evaluate_checkpoint m2_plus_warmth "$epoch" --adapter "outputs/m2_warmth_trajectory/epoch-$epoch"
    done
    "$eval_python" scripts/report_results.py --runs outputs/evaluation --save-scores outputs/new_scores.jsonl.gz
}

if [[ $# == 0 || ${1:-} == --help ]]; then
    usage
    exit 0
fi
stages=()
for stage in "$@"; do
    case "$stage" in
        prepare) stages+=(prepare) ;;
        train-b2) stages+=(train_b2) ;;
        build-medqa) stages+=(build_medqa) ;;
        train-medqa) stages+=(train_medqa) ;;
        evaluate) stages+=(evaluate) ;;
        *) echo "Unknown stage '$stage'." >&2; usage >&2; exit 2 ;;
    esac
done
for stage in "${stages[@]}"; do
    "$stage"
done
