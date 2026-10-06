# Commands

Every command used to produce a reported result, in order. Run from the repo root.

## Phase 1 — Data

```bash
# Dataset schemas -> data/SCHEMAS.md
python scripts/data/inspect_schemas.py

# Task 1A: warm_2k split (1,200 / 217 / 200) + warmth eval prompts -> data/warm2k/
python scripts/data/split_warm2k.py

# Task 1B: MedQA conversational conversion -> data/medqa/
python scripts/data/convert_medqa.py

# Unit tests
python -m pytest
```
