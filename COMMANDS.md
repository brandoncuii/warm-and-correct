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
sbatch -p debug -t 00:30:00 slurm/generate.job --prompts data/medqa/converted_test.jsonl \
    --sample 20 --out outputs/b1/smoke20.jsonl
sbatch -p debug -t 01:00:00 slurm/generate.job --prompts data/medqa/converted_test.jsonl \
    --sample 100 --out outputs/b1/debug100.jsonl

# Laptop: judge them and write the blind 50-item human grading sheet
python scripts/judge.py --generations outputs/b1/debug100.jsonl \
    --questions data/medqa/converted_test.jsonl --out outputs/b1/debug100_judged.jsonl \
    --mode sync --validation-sheet annotation/judge_validation.csv
```
