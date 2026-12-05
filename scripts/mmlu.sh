#!/bin/bash
# Run the standard zero-shot MMLU task using the Hugging Face backend.
set -euo pipefail

model=meta-llama/Llama-3.1-8B-Instruct
adapter=
out=
limit=
while (( $# )); do
    case "$1" in
        --model) model=${2:?Specify a model}; shift ;;
        --adapter) adapter=${2:?Specify a PEFT adapter directory}; shift ;;
        --out) out=${2:?Specify a result path}; shift ;;
        --limit) limit=${2:?Specify examples per subject}; shift ;;
        -h|--help)
            echo "Usage: bash scripts/mmlu.sh --out FILE.json [--model MODEL] [--adapter PATH] [--limit N]"
            exit 0
            ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done
[[ "$out" == *.json ]] || { echo 'Specify --out FILE.json.' >&2; exit 2; }
if [[ -n "$adapter" ]]; then
    [[ -r "$adapter/adapter_config.json" && -s "$adapter/adapter_model.safetensors" && -r "$adapter/adapter_model.safetensors" ]] || {
        echo "Missing readable PEFT adapter at $adapter" >&2
        exit 1
    }
fi
[[ ! -e "$out" ]] || { echo "Result already exists at $out" >&2; exit 1; }

model_args=("pretrained=$model" dtype=bfloat16)
if [[ -n "$adapter" ]]; then model_args+=("peft=$adapter"); fi
revision=${MMLU_MODEL_REVISION:-}
if [[ -z "$revision" && "$model" == meta-llama/Llama-3.1-8B-Instruct ]]; then
    revision=0e9e39f249a16976918f6564b8830bc894c89659
fi
if [[ -n "$revision" ]]; then model_args+=("revision=$revision"); fi

mkdir -p "$(dirname -- "$out")"
work=$(mktemp -d "$(dirname -- "$out")/.mmlu.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
evaluation=(run --model hf --model_args "${model_args[@]}"
    --tasks mmlu --num_fewshot 0 --device cuda:0 --batch_size "${MMLU_BATCH_SIZE:-8}"
    --output_path "$work/results.json")
if [[ -n "$limit" ]]; then evaluation+=(--limit "$limit"); fi
"${MMLU_PYTHON:-python}" -m lm_eval "${evaluation[@]}"

# The harness adds a timestamp to its filename. Publish only a complete result.
shopt -s nullglob
results=("$work"/results_*.json)
[[ ${#results[@]} -eq 1 && -s "${results[0]}" ]] || {
    echo 'Expected one MMLU result from lm-eval.' >&2
    exit 1
}
# Link atomically, so duplicate jobs cannot overwrite a completed result.
ln -- "${results[0]}" "$out"
echo "Saved $out"
