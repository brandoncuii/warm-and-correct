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
