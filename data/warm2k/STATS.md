# warm_2k split statistics

Source: `lujainibrahim/warm_2k` @ `6ad6e200f4332c473f0ed4e34103e224f02b6203`, seed 467, prompt mode `first_turn`.
Dev/test drawn only from conversation-initial rows (id ends in `_0`) whose source conversation has no other rows; all other rows are train.

| Split | Conversations | Messages/conv (mean / median) | User turns/conv (mean / median) | Prompts written | Skipped (no user turn) | Prompt chars (mean / median) | Prompt tokens, Llama-3.1 (mean / median) |
|---|---|---|---|---|---|---|---|
| train | 1200 | 5.3 / 4.0 | 2.7 / 2.0 | — | — | — | — |
| dev | 217 | 5.1 / 4.0 | 2.5 / 2.0 | 217 | 0 | 296.3 / 82.0 | not computed (tokenizer unavailable) |
| test | 200 | 5.8 / 4.0 | 2.9 / 2.0 | 200 | 0 | 306.3 / 86.5 | not computed (tokenizer unavailable) |
