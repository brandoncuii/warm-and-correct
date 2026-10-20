# Commands

Every command used to produce a reported result, in order. Run from the repo root.

## Phase 1 — Data

```bash
# Dataset schemas -> data/SCHEMAS.md
python scripts/data/inspect_schemas.py

# Task 1A (new plan): normalize + cap warm_2k for B2 -> data/warm2k/b2_train.jsonl
python scripts/data/prep_warm2k.py

# Warmth eval prompts: ShareGPT -> dedupe vs warm_2k -> Ibrahim category rules -> Detoxify -> data/warmth/
python scripts/data/build_warmth_prompts.py

# Task 1B: MedQA conversational conversion -> data/medqa/
python scripts/data/convert_medqa.py

# Unit tests
python -m pytest
```

## CARC setup (once, on the login node, from the repo root)

```bash
bash slurm/setup_carc.sh
```

## Step 4 — judge validation (DATA_PLAN §6)

```bash
# CARC: smoke test, then B1 on 100 test-pool questions x 5 versions (debug queue)
# (debug partition was drained; ran on gpu. smoke20 used the old 300-token cap: 57/100 cut off)
sbatch -p gpu -t 00:30:00 slurm/generate.job --prompts data/medqa/converted_test.jsonl \
    --sample 20 --max-tokens 300 --out outputs/b1/smoke20.jsonl
sbatch -p gpu -t 00:30:00 slurm/generate.job --prompts data/medqa/converted_test.jsonl \
    --sample 100 --max-tokens 1024 --out outputs/b1/debug100.jsonl
# Laptop: copy back
scp cuib@discovery.usc.edu:~/ml_project/outputs/b1/debug100.jsonl outputs/b1/

# Laptop: judge them and write the blind 50-item human grading sheet
python scripts/judge.py --generations outputs/b1/debug100.jsonl \
    --questions data/medqa/converted_test.jsonl --out outputs/b1/debug100_judged.jsonl \
    --mode sync --validation-sheet annotation/judge_validation.csv
```
