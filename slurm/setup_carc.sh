#!/bin/bash
# One-time CARC environment setup. Run on the LOGIN node from the repo root:
#     bash slurm/setup_carc.sh
# Puts the venv and caches on /scratch1 (fast, 10 TB, not backed up; rerun this if purged).
set -euo pipefail

SCRATCH=/scratch1/$USER
export UV_CACHE_DIR=$SCRATCH/uv_cache
# Login nodes cap threads per user; uv's defaults hit the cap ("Resource temporarily unavailable").
export UV_CONCURRENT_DOWNLOADS=4 UV_CONCURRENT_BUILDS=1 UV_CONCURRENT_INSTALLS=2 RAYON_NUM_THREADS=2
# The OS Python has no development headers (Python.h), which Triton needs to compile its CUDA
# helper at runtime. uv's standalone Python ships them.
export UV_PYTHON_PREFERENCE=only-managed UV_PYTHON_INSTALL_DIR=$SCRATCH/uv_python
# Precompile .pyc files now. Otherwise the first job writes thousands of them to /scratch1
# while importing vllm/torch, which takes many minutes of GPU time on a network filesystem.
export UV_COMPILE_BYTECODE=1

python3 -m pip install --user --quiet uv
export PATH=$HOME/.local/bin:$PATH

uv venv --allow-existing --python 3.12 "$SCRATCH/venvs/ml_project"
uv pip install --python "$SCRATCH/venvs/ml_project/bin/python" -r requirements-gpu.txt \
    --override requirements-gpu-overrides.txt

"$SCRATCH/venvs/ml_project/bin/python" -c "import vllm; print('vllm', vllm.__version__, 'imports OK')"
"$SCRATCH/venvs/ml_project/bin/python" -c "import os, sysconfig; h = os.path.join(sysconfig.get_paths()['include'], 'Python.h'); assert os.path.exists(h), h; print('Python.h found')"
mkdir -p "$SCRATCH/hf_cache" logs
echo "Done. Next: put HF_TOKEN=... in .env (repo root), then submit a debug job (see COMMANDS.md)."
