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

## Results so far

- `results/b2_checkpoint.md` — B2 checkpoint selection (epoch-1, warmth plateau).
- `results/belief_evals.md` — B1 vs B2 on the new dev/test belief prompts, and the M1 rewrite
  funnel (incl. the hedging finding). Raw judged rows committed under `outputs/`.
- `data/medqa/` — `m1_train.jsonl` (732q/2196 warm examples), `m0_train.jsonl` (same prompts,
  B1 answers), `m15_train.jsonl` (M1 + warm_2k), plus `*_STATS.md` for every funnel stage.
