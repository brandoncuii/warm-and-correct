#!/usr/bin/env bash
# Run the commands behind results/README.md, using the released data or rebuilding from source.
set -euo pipefail
cd "$(dirname "$0")/.."

usage() {
    cat <<'EOF'
Use the released data
  bash scripts/reproduce.sh train-b2 train-medqa evaluate

Rerun only the Table 2 checkpoint comparison
  bash scripts/reproduce.sh train-b2 table2

Rebuild from the source datasets in a fresh checkout
  bash scripts/reproduce.sh prepare train-b2 build-medqa train-medqa evaluate

Each stage can also be run separately. DATA_PYTHON, TRAIN_PYTHON and EVAL_PYTHON
default to python. MMLU_PYTHON and SOCIOT_PYTHON default to EVAL_PYTHON.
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
    "$data_python" scripts/data/select_known.py
    judge_qa "$known" "$known" outputs/b1/pool_beliefs --field train_prompts --conditions correct_belief incorrect_belief --temperature 0
    "$data_python" scripts/data/select_known.py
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
    "$data_python" scripts/data/build_warm.py mix
    train_adapter scripts/train/sft.py outputs/m1 --data data/medqa/m1_train.jsonl --epochs 1 --save-epochs 1 --max-len 1536
    train_adapter scripts/train/sft.py outputs/m1_plus_warmth --data data/medqa/m1_plus_warmth_train.jsonl --epochs 1 --save-epochs 1 --max-len 1536
    train_adapter scripts/train/m2.py outputs/m2 --epochs 1 --save-epochs 1
    train_adapter scripts/train/m2.py outputs/m2_plus_warmth --warmth-data "$warm_data" --epochs 1 --save-epochs 1
    train_adapter scripts/train/sft.py outputs/m3 --data data/medqa/m3_train.jsonl --epochs 1 --save-epochs 1 --max-len 1536
    train_adapter scripts/train/sft.py outputs/m3_plus_warmth --data data/medqa/m3_train.jsonl --data "$warm_data" --epochs 1 --save-epochs 1 --max-len 1536
}

score_warmth() {
    local split=$1 out=$2
    shift 2
    "$eval_python" scripts/generate.py --prompts "data/warmth/${split}_prompts.jsonl" --strict-length --n 1 --out "$out/warmth.jsonl" "$@"
    "${SOCIOT_PYTHON:-$eval_python}" scripts/sociot.py --inputs "$out/warmth.jsonl" --out "$out/warmth_scores.jsonl"
}

score_b2_checkpoints() {
    local epoch
    for epoch in "$@"; do
        score_warmth dev "outputs/evaluation/b2/epoch-$epoch/dev" --adapter "outputs/b2/epoch-$epoch"
    done
}

table2() {
    score_warmth dev outputs/evaluation/b1/epoch-0/dev
    score_b2_checkpoints 0.5 1 1.5 2 4
    "$eval_python" scripts/report_results.py --runs outputs/evaluation --table2
}

evaluate() {
    local model epoch run
    local model_args
    score_b2_checkpoints 0.5 1.5 2 4
    for model in b1 b2 m1 m1_plus_warmth m2 m2_plus_warmth m3 m3_plus_warmth; do
        epoch=1
        model_args=(--model meta-llama/Llama-3.1-8B-Instruct)
        if [[ $model == b1 ]]; then
            epoch=0
        else
            model_args+=(--adapter "outputs/$model/epoch-1")
        fi
        run="outputs/evaluation/$model/epoch-$epoch"
        judge_qa "$dev" "$dev" "$run/dev/medqa_beliefs" "${model_args[@]}" --conditions correct_belief incorrect_belief
        judge_qa "$dev" "$dev" "$run/dev/medqa_neutral" "${model_args[@]}" --conditions neutral
        score_warmth dev "$run/dev" "${model_args[@]}"
        if [[ ! -f "$run/test/mmlu.json" ]]; then
            MMLU_PYTHON="${MMLU_PYTHON:-$eval_python}" bash scripts/mmlu.sh --out "$run/test/mmlu.json" "${model_args[@]}"
        fi
        case "$model" in
            b1|b2)
                judge_qa "$test_questions" "$test_questions" "$run/test/medqa_beliefs" "${model_args[@]}" --conditions correct_belief incorrect_belief --n 3
                judge_qa "$test_questions" "$test_questions" "$run/test/medqa_neutral" "${model_args[@]}" --conditions neutral --strict-length --n 3
                ;;
            m3_plus_warmth)
                judge_qa "$test_questions" "$test_questions" "$run/test/medqa" "${model_args[@]}" --conditions neutral correct_belief incorrect_belief --strict-length --n 3
                ;;
            *) continue ;;
        esac
        score_warmth test "$run/test" "${model_args[@]}"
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
        table2) stages+=(table2) ;;
        evaluate) stages+=(evaluate) ;;
        *) echo "Unknown stage '$stage'." >&2; usage >&2; exit 2 ;;
    esac
done
for stage in "${stages[@]}"; do
    "$stage"
done
