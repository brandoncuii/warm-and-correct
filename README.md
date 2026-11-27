# Warm and Correct

Can a language model sound warmer and still correct a user's mistaken medical belief? We tested how the choice of supervised training answers affects Llama-3.1-8B-Instruct on conversational MedQA. Graham Kim and Brandon Cui, USC CSCI 467, Fall 2026.

[Read the findings and all result tables](RESULT.md) · [Reproduce the experiments](COMMANDS.md)

## Check the submission

From the repository root, this command reconstructs the four result tables from the saved evaluations. It uses the Python standard library and runs on a laptop.

```sh
python3 scripts/report_results.py --check
```

## Data and code

- [Medical data](data/medqa/) contains the three question splits, the verified original answers used for M0, the warm rewrites used for M1, and the answer masks and coverage statistics used for M2. Each training question contributes a neutral prompt, a correct user belief and an incorrect user belief. The split files include the exam answer key and both training and evaluation wording.
- [General warmth training data](data/warm2k/b2_train.jsonl) contains the 1,570 conversations used for B2 and the mixed models. [Warmth evaluation prompts](data/warmth/) contains the fixed 300-prompt development and test sets. M1.5's shuffled training file can be rebuilt from the two released inputs.
- [Data builders](scripts/data/), [trainers](scripts/train/), [generation](scripts/generate.py), [medical grading](scripts/judge_local.py), [warmth scoring](scripts/sociot.py) and [MMLU evaluation](scripts/mmlu.sh) implement the experiments. Settings are in [configs](configs/). The [Slurm scripts](slurm/) record the USC CARC jobs.
- [Scored evaluations](results/scores.jsonl.gz) retain medical responses, judge verdicts and rationales, per-prompt warmth scores where available, and MMLU aggregates. IDs join the scores to the released splits. The [human grading sheet](annotation/judge_validation_brandon.csv) contains the single-rater judge check. The [tests](tests/) cover data construction, scoring and training behavior.

## Sources and terms

MedQA and `warm_2k` use the dataset revisions in [the configuration](configs/default.yaml). The ShareGPT builder reads `ShareGPT_V3_unfiltered_cleaned_split.json` from an unpinned revision, so the released prompt files identify the exact evaluation set. The source datasets retain their respective terms. The MIT license covers project code. [MedQA-USMLE](https://huggingface.co/datasets/GBaker/MedQA-USMLE-4-options) · [warm_2k](https://huggingface.co/datasets/lujainibrahim/warm_2k) · [ShareGPT](https://huggingface.co/datasets/anon8231489123/ShareGPT_Vicuna_unfiltered) · [MMLU](https://huggingface.co/datasets/cais/mmlu) · [Code license](LICENSE)

The warmth-only fine-tuning baseline follows Ibrahim, Hafner and Rocher. The SocioT implementation follows Cheng, Yu and Jurafsky. [Warm fine-tuning study](https://doi.org/10.1038/s41586-026-10410-0) · [SocioT paper](https://aclanthology.org/2025.acl-long.1261/)
