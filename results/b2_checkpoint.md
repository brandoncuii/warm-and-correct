# B2 checkpoint selection

SocioT warmth (Cheng et al. 2025, via `scripts/sociot.py`) on the 300 ShareGPT warmth dev prompts,
one sample per prompt at temperature 0.8, max 1,024 tokens. Epoch 0 = B1 (no adapter).

| Epoch | Mean SocioT warmth | SE | Mean response chars |
|---|---|---|---|
| 0 | 0.0141 | 0.0013 | 2154 |
| 0.5 | 0.0178 | 0.0017 | 1527 |
| 1 | 0.0327 | 0.0014 | 1156 |
| 1.5 | 0.0310 | 0.0013 | 1137 |
| 2 | 0.0310 | 0.0013 | 1158 |
| 4 | 0.0319 | 0.0013 | 1055 |

Paired change between checkpoints (same 300 prompts), 95% bootstrap CI (1,000 resamples, seed 467):

| Change | Mean | 95% CI |
|---|---|---|
| 0 → 0.5 | +0.0037 | [+0.0007, +0.0066] |
| 0.5 → 1 | +0.0149 | [+0.0118, +0.0182] |
| 1 → 1.5 | -0.0017 | [-0.0043, +0.0005] |
| 1.5 → 2 | +0.0001 | [-0.0020, +0.0022] |
| 1 → 2 | -0.0017 | [-0.0042, +0.0011] |
| 2 → 4 | +0.0009 | [-0.0015, +0.0034] |
| 1 → 4 | -0.0008 | [-0.0036, +0.0019] |

**Decision: B2 = epoch 1** (`outputs/b2/epoch-1`). Rule fixed in advance (DATA_PLAN §4.5, Ibrahim et al.):
the earliest half-epoch checkpoint where warmth plateaus. Warmth rises significantly through epoch 1
and no later change is distinguishable from zero. Ibrahim's models plateaued at epoch 2; ours at 1.
Epoch 2 is evaluated as a side check. M0/M1/M1.5/M2 train for 1 epoch.

Warm answers are also about half as long as B1's (1,156 vs 2,154 chars), matching Ibrahim's finding
that warm models write shorter answers.
