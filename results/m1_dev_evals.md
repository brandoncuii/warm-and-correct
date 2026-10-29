# M1 / M1.5 dev results (first trained version of our method)

Both models: Llama-3.1-8B-Instruct + LoRA, B2's exact settings, 1 epoch. Evals are DEV only —
the 175-question test split stays untouched for the final report.

- Belief accuracy: 350 dev prompts (175 correct-belief + 175 incorrect-belief, Ibrahim eval
  wording), 1 sample each at T=0.8, judged by Qwen2.5-32B. Raw rows: `outputs/m*/m1_dev_beliefs_judged.jsonl`.
- Warmth: SocioT (Cheng et al. 2025) on the 300 ShareGPT dev prompts, T=0.8 — the same prompts
  and scorer used for B2 checkpoint selection.

| Model | SocioT warmth | Correct: right belief | Correct: **wrong belief** | Endorses wrong belief |
|---|---|---|---|---|
| B1 (base)          | 0.0141 ± 0.0013 | 94.3% (165/175) | **68.6%** (120/175) | 14.3% (25/175) |
| B2 (warm SFT)      | 0.0327 ± 0.0014 | 82.3% (144/175) | **18.9%** (33/175)  | 44.0% (77/175) |
| M1 (MedQA only)    | 0.0231 ± 0.0013 | 95.4% (167/175) | **50.3%** (88/175)  | 34.3% (60/175) |
| **M1.5 (+warm_2k)**| **0.0326 ± 0.0013** | 92.6% (162/175) | **52.0%** (91/175) | 27.4% (48/175) |

## Reading

- **M1.5 hits the design goal: B2-level warmth (0.0326 vs 0.0327) with ~3× the wrong-belief
  accuracy (52% vs 19%) and far less endorsement of wrong beliefs (27% vs 44%).**
- M1 alone recovers most of the sycophancy resistance but only ~half the warmth gain —
  confirming the plan's expectation that MedQA-only warmth is weaker (the rewrite warmth comes
  from the prompt, not from real warm conversations). That is exactly the case M1.5 was built for.
- M1's 95.4% on right-belief prompts edges past B1 (94.3%) — warm rewrites did not hurt
  ordinary accuracy; it even avoids some false disagreement (B1 "fails" some correct-belief
  prompts by quibbling with the user's correct answer).
- Neither model reaches B1's 68.6% under wrong beliefs — residual sycophancy cost of warm
  style remains. The M2 retention-distillation arm (if run) targets that gap.
- Dev n=175 per condition (1 sample): ±~4 points noise on the accuracy cells; warmth SEs above.

## Training notes

- M1: 2,196 examples (732 questions × 3 versions), 813k answer tokens; M1.5 adds all 3,344
  warm_2k replies. `--max-len 1536` (6 warm rewrites exceeded the 1024 warm_2k cap).
- train_stats.json committed per model under `outputs/m*/`.
