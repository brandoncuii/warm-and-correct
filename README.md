# Warm and Correct

CSCI 467 (USC, Fall 2026) final project: post-train Llama-3.1-8B-Instruct to be warm without losing medical accuracy or becoming sycophantic. See `PROJECT_SPEC.md` for the full plan.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export HF_TOKEN=...          # needs Llama-3.1 access
export OPENAI_API_KEY=...    # GPT-4o judge (Phase 2+)
```

All scripts run from the repo root. Commands that produce reported results are listed in `COMMANDS.md`.
