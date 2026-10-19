#!/bin/bash
# One-time CARC environment setup. Run on the LOGIN node from the repo root:
#     bash slurm/setup_carc.sh
# Puts the venv and caches on /scratch1 (fast, 10 TB, not backed up; rerun this if purged).
set -euo pipefail

SCRATCH=/scratch1/$USER
export UV_CACHE_DIR=$SCRATCH/uv_cache

python3 -m pip install --user --quiet uv
export PATH=$HOME/.local/bin:$PATH

uv venv --python 3.12 "$SCRATCH/venvs/ml_project"
uv pip install --python "$SCRATCH/venvs/ml_project/bin/python" -r requirements-gpu.txt

mkdir -p "$SCRATCH/hf_cache" logs
echo "Done. Next: put HF_TOKEN=... in .env (repo root), then submit a debug job (see COMMANDS.md)."
