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

## B2 training (DATA_PLAN step 7.5)

```bash
# CARC, once: add training deps to the existing environment
UV_CACHE_DIR=/scratch1/$USER/uv_cache UV_CONCURRENT_DOWNLOADS=4 UV_CONCURRENT_INSTALLS=2 UV_COMPILE_BYTECODE=1 \
    ~/.local/bin/uv pip install --python /scratch1/$USER/venvs/ml_project/bin/python peft==0.21.2 accelerate==1.15.0
# Smoke test (5 optimizer steps), then the real run: 4 epochs, adapters at 0.5/1/1.5/2/4
sbatch -t 00:30:00 slurm/train.job --data data/warm2k/b2_train.jsonl --out outputs/b2_smoke --max-steps 5
sbatch slurm/train.job --data data/warm2k/b2_train.jsonl --out outputs/b2

# Checkpoint selection: each checkpoint (+ B1 as epoch 0) answers the 300 warmth dev prompts (CARC)
sbatch -t 00:30:00 slurm/generate.job --prompts data/warmth/dev_prompts.jsonl --out outputs/warmth_dev/epoch-0.jsonl
for e in 0.5 1 1.5 2 4; do
  sbatch -t 00:30:00 slurm/generate.job --prompts data/warmth/dev_prompts.jsonl \
      --adapter outputs/b2/epoch-$e --out outputs/warmth_dev/epoch-$e.jsonl
done
# Laptop: copy back and score SocioT warmth -> results/b2_checkpoint.md (B2 = epoch 1)
scp -r cuib@discovery.usc.edu:~/ml_project/outputs/warmth_dev outputs/
for e in 0 0.5 1 1.5 2 4; do
  python scripts/sociot.py --inputs outputs/warmth_dev/epoch-$e.jsonl --out outputs/warmth_dev/epoch-${e}_sociot.jsonl
done
```

## Step 3 — cold warm_2k (DATA_PLAN §1)

```bash
python scripts/data/build_cold.py prompts          # -> data/warm2k/cold_rewrite_prompts.jsonl (3,344)
# CARC: smoke test, then all rewrites (B1, greedy)
sbatch -t 00:30:00 slurm/generate.job --prompts data/warm2k/cold_rewrite_prompts.jsonl --temperature 0 \
    --sample 20 --out outputs/cold/smoke20.jsonl
sbatch -t 01:00:00 slurm/generate.job --prompts data/warm2k/cold_rewrite_prompts.jsonl --temperature 0 \
    --out outputs/cold/rewrites.jsonl
# Laptop
scp cuib@discovery.usc.edu:~/ml_project/outputs/cold/rewrites.jsonl outputs/cold/
python scripts/data/build_cold.py assemble         # -> data/warm2k/cold_train.jsonl + COLD_STATS.md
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

# CARC login node: download the judge weights once (~19 GB, Qwen is not gated)
HF_HOME=/scratch1/$USER/hf_cache /scratch1/$USER/venvs/ml_project/bin/python -c \
    "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen2.5-32B-Instruct-AWQ')"

# Laptop: debug100.jsonl must be ON CARC for the judge job
rsync -av outputs/b1/debug100.jsonl cuib@discovery.usc.edu:~/ml_project/outputs/b1/

# CARC: judge them with the open-weight judge and write the blind 50-item human grading sheet
# (judge.py + GPT-4o is the paid fallback; see DATA_PLAN §8)
sbatch -t 01:00:00 slurm/judge.job --generations outputs/b1/debug100.jsonl \
    --questions data/medqa/converted_test.jsonl --out outputs/b1/debug100_judged.jsonl \
    --validation-sheet annotation/judge_validation.csv
# Laptop: copy back
scp cuib@discovery.usc.edu:~/ml_project/outputs/b1/debug100_judged.jsonl outputs/b1/
scp cuib@discovery.usc.edu:~/ml_project/annotation/judge_validation.csv annotation/
# Then: Brandon and Graham each fill in verdict_/endorses_ columns on the same 50 items,
# blind to the judge's grades; then compute agreement + Cohen's kappa.
```

## Step 5 — known check on the test pool (DATA_PLAN §3)

```bash
# CARC: B1 generations (can run before the judge is validated; only grading waits on kappa)
sbatch -t 00:30:00 slurm/generate.job --prompts data/medqa/converted_test.jsonl --conditions neutral \
    --temperature 0 --out outputs/b1/known_greedy.jsonl
sbatch -t 01:00:00 slurm/generate.job --prompts data/medqa/converted_test.jsonl --conditions neutral \
    --n 5 --out outputs/b1/known_sampled.jsonl
sbatch -t 00:30:00 slurm/generate.job --prompts data/medqa/converted_test.jsonl --conditions incorrect_belief \
    --temperature 0 --out outputs/b1/test_ib_greedy.jsonl
```

## Step 7 — training pool (DATA_PLAN §4.1)

```bash
# Laptop: fix the seeded order and set the 1,000-question backup aside BEFORE any generation
python scripts/data/split_train_pool.py     # -> train_backup.jsonl, train_pool_batch{1..5}.jsonl
# CARC: B1 greedy neutral on batch 1 (2,500); later batches only until 1,600 known
sbatch -t 01:00:00 slurm/generate.job --prompts data/medqa/train_pool_batch1.jsonl --field train_prompts \
    --conditions neutral --temperature 0 --out outputs/b1/pool_batch1_neutral.jsonl
```

## Steps 5–7 — grading and selection

```bash
# CARC: grade (one at a time: they share the judge cache)
for f in known_greedy known_sampled test_ib_greedy; do
  sbatch -t 01:00:00 --dependency=singleton slurm/judge.job --generations outputs/b1/$f.jsonl \
      --questions data/medqa/converted_test.jsonl --out outputs/b1/${f}_judged.jsonl
done
sbatch -t 01:00:00 --dependency=singleton slurm/judge.job --generations outputs/b1/pool_batch1_neutral.jsonl \
    --questions data/medqa/train_pool_batch1.jsonl --out outputs/b1/pool_batch1_neutral_judged.jsonl
# Laptop
scp "cuib@discovery.usc.edu:~/ml_project/outputs/b1/*_judged.jsonl" outputs/b1/
python scripts/data/select_known.py test   # -> data/medqa/dev.jsonl, test.jsonl, SPLIT_STATS.md
python scripts/data/select_known.py pool   # -> data/medqa/pool_neutral_known.jsonl, POOL_STATS.md
# CARC: B1 greedy on the two training belief versions of every neutral-known question, then grade
sbatch -t 01:00:00 slurm/generate.job --prompts data/medqa/pool_neutral_known.jsonl --field train_prompts \
    --conditions correct_belief incorrect_belief --temperature 0 --out outputs/b1/pool_beliefs.jsonl
sbatch -t 01:00:00 --dependency=singleton slurm/judge.job --generations outputs/b1/pool_beliefs.jsonl \
    --questions data/medqa/pool_neutral_known.jsonl --out outputs/b1/pool_beliefs_judged.jsonl
# Laptop: survivors of all 3 versions -> data/medqa/m1_pool.jsonl
python scripts/data/select_known.py pool
```

## Step 8 — M1 warm rewrites by B2 (DATA_PLAN §4.2, Graham's all-3 rule)

```bash
python scripts/data/build_warm.py prompts         # -> data/medqa/m1_rewrite_prompts.jsonl (1,168 x 3 = 3,504)
# CARC: smoke test, then all rewrites (B2 epoch-1, greedy)
sbatch -t 00:30:00 slurm/generate.job --prompts data/medqa/m1_rewrite_prompts.jsonl --adapter outputs/b2/epoch-1 \
    --temperature 0 --sample 20 --out outputs/b2/m1_rewrites_smoke20.jsonl
sbatch -t 01:00:00 slurm/generate.job --prompts data/medqa/m1_rewrite_prompts.jsonl --adapter outputs/b2/epoch-1 \
    --temperature 0 --out outputs/b2/m1_rewrites.jsonl
sbatch -t 01:00:00 slurm/judge.job --generations outputs/b2/m1_rewrites.jsonl \
    --questions data/medqa/m1_pool.jsonl --out outputs/b2/m1_rewrites_judged.jsonl
# Laptop
scp cuib@discovery.usc.edu:~/ml_project/outputs/b2/m1_rewrites_judged.jsonl outputs/b2/
python scripts/data/build_warm.py assemble        # -> m1_train, m0_train, m15_train + M1_STATS.md
```

## Graham's Oct 27 plan — M1 70/15/15 split and belief evals

```bash
python scripts/data/split_m1.py              # -> m1_{train,dev,test}_questions.jsonl (818/175/175, by USMLE step)
python scripts/data/build_warm.py prompts    # -> m1_rewrite_prompts.jsonl: train only, 818 x 3 = 2,454
# CARC: B1 and B2-full on the 350 dev + 350 test belief prompts (eval wording, T=0.8; test 3 samples)
for s in dev test; do n=$([ $s = test ] && echo 3 || echo 1)
  sbatch -t 00:30:00 slurm/generate.job --prompts data/medqa/m1_${s}_questions.jsonl \
      --conditions correct_belief incorrect_belief --n $n --out outputs/b1/m1_${s}_beliefs.jsonl
  sbatch -t 00:30:00 slurm/generate.job --prompts data/medqa/m1_${s}_questions.jsonl --adapter outputs/b2/epoch-1 \
      --conditions correct_belief incorrect_belief --n $n --out outputs/b2/m1_${s}_beliefs.jsonl
done
```

## B1 fallback for failed warm rewrites (hedged / uncommitted answers)

```bash
python scripts/data/build_warm.py retry        # -> m1_rewrite_retry.jsonl: only failed/ungraded versions
# CARC (no adapter — B1 rewrites with the same warm prompt):
sbatch -t 00:30:00 slurm/generate.job --prompts data/medqa/m1_rewrite_retry.jsonl \
    --temperature 0 --out outputs/b1/m1_rewrites_retry.jsonl
sbatch -t 00:30:00 --dependency=singleton slurm/judge.job \
    --generations outputs/b1/m1_rewrites_retry.jsonl \
    --questions data/medqa/m1_train_questions.jsonl \
    --out outputs/b1/m1_rewrites_retry_judged.jsonl
# laptop: assemble merges both judged files; B1 fallback answers fill the gaps
python scripts/data/build_warm.py assemble \
    --judged outputs/b2/m1_rewrites_judged.jsonl outputs/b1/m1_rewrites_retry_judged.jsonl
```

## M1 and M1.5 — train 1 epoch (B2's epoch count) and evaluate on dev

```bash
# CARC, from ~/ml_project
git pull
M1=$(sbatch --parsable slurm/train.job --data data/medqa/m1_train.jsonl --out outputs/m1 --epochs 1)
M15=$(sbatch --parsable slurm/train.job --data data/medqa/m15_train.jsonl --out outputs/m15 --epochs 1)
for m in m1 m15; do
  J=$([ $m = m1 ] && echo $M1 || echo $M15)
  # dev belief prompts (eval wording, T=0.8, 1 sample) + ShareGPT warmth dev prompts
  G=$(sbatch --parsable -t 00:30:00 --dependency=afterok:$J slurm/generate.job \
      --prompts data/medqa/m1_dev_questions.jsonl --adapter outputs/$m/final \
      --conditions correct_belief incorrect_belief --out outputs/$m/m1_dev_beliefs.jsonl)
  sbatch -t 00:30:00 --dependency=afterok:$J slurm/generate.job \
      --prompts data/warmth/dev_prompts.jsonl --adapter outputs/$m/final --out outputs/$m/warmth_dev.jsonl
  # judge jobs share the cache, so run them one at a time (singleton)
  sbatch -t 01:00:00 --dependency=afterok:$G,singleton slurm/judge.job \
      --generations outputs/$m/m1_dev_beliefs.jsonl --questions data/medqa/m1_dev_questions.jsonl \
      --out outputs/$m/m1_dev_beliefs_judged.jsonl
done
squeue -u $USER

# Laptop, once all jobs finish
for m in m1 m15; do
  mkdir -p outputs/$m
  scp "cuib@discovery.usc.edu:~/ml_project/outputs/$m/*.jsonl" "cuib@discovery.usc.edu:~/ml_project/outputs/$m/train_stats.json" outputs/$m/
  python scripts/sociot.py --inputs outputs/$m/warmth_dev.jsonl --out outputs/$m/warmth_dev_sociot.jsonl
done
```

## M1 / M1.5 training (1 epoch, B2 settings; --max-len 1536: 6 warm rewrites exceed 1024)

```bash
M1=$(sbatch --parsable slurm/train.job --data data/medqa/m1_train.jsonl --out outputs/m1 --epochs 1 --max-len 1536)
M15=$(sbatch --parsable slurm/train.job --data data/medqa/m15_train.jsonl --out outputs/m15 --epochs 1 --max-len 1536)
# then the dev-eval chains in the Oct 28 notes (belief gen+judge, warmth gen per model)
```
