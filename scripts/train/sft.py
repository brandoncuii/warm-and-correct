"""
LoRA supervised fine-tuning with Ibrahim et al.'s hyperparameters (rank 8, alpha 16, dropout 0.1,
lr 1e-5, max length 1,024, effective batch 16). Trains B2 now; M3/M1/M1 + warmth use the same script
with different --data files, so every model gets identical training settings. Repeat --data to
train on the union of multiple datasets; Trainer shuffles the combined rows with the configured
data seed.

- Loss is on assistant tokens only (each reply plus its closing <|eot_id|>); user turns and the
  chat template's system header are context.
- Constant learning rate (Ibrahim don't state a schedule). With a decaying schedule the epoch-2
  checkpoint would depend on how many epochs the run is set to; constant makes it the same.
- LoRA adapters are saved at fixed epochs (Ibrahim: 0.5, 1, 1.5, 2, 4, ...) to OUT/epoch-<e>/,
  each loadable by `scripts/generate.py --adapter`.

Usage (from repo root, on a GPU node):
    python scripts/train/sft.py --data data/warm2k/b2_train.jsonl --out outputs/b2
    python scripts/train/sft.py --data data/medqa/m3_train.jsonl \
        --data data/warm2k/b2_train.jsonl --out outputs/m3_plus_warmth --epochs 1 --max-len 1536
    python scripts/train/sft.py --data data/warm2k/b2_train.jsonl --out outputs/b2_smoke --max-steps 5
"""

import argparse
import json
import time
from pathlib import Path

import yaml
from dotenv import load_dotenv


def build_example(messages, encode, max_len):
    """input_ids + labels (-100 outside assistant turns). `encode(messages, add_generation_prompt)`
    returns token ids of the chat-template rendering."""
    ids = encode(messages, False)
    if len(ids) > max_len:
        raise ValueError(f"{len(ids)} tokens > {max_len}; data should already be capped")
    labels = [-100] * len(ids)
    for i, m in enumerate(messages):
        if m["role"] != "assistant":
            continue
        start, through = len(encode(messages[:i], True)), encode(messages[:i + 1], False)
        if ids[:len(through)] != through:
            raise ValueError("chat template rendering is not prefix-stable")
        labels[start:len(through)] = ids[start:len(through)]
    return {"input_ids": ids, "attention_mask": [1] * len(ids), "labels": labels}


def due_saves(pending, epoch):
    """Pop and return the save points in `pending` (sorted) that `epoch` has reached."""
    due = []
    while pending and epoch >= pending[0] - 1e-6:
        due.append(pending.pop(0))
    return due


def load_training_rows(paths):
    """Load one or more JSONL datasets in CLI order and report each source's row count."""
    rows, counts = [], {}
    for path in paths:
        with open(path) as f:
            source = [json.loads(line) for line in f if line.strip()]
        rows.extend(source)
        counts[str(path)] = len(source)
    return rows, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/default.yaml")
    ap.add_argument("--data", action="append", required=True,
                    help="jsonl with {id, messages}; repeat to combine datasets")
    ap.add_argument("--out", required=True)
    ap.add_argument("--epochs", type=float)
    ap.add_argument("--save-epochs", type=float, nargs="+", help="adapter checkpoints to save")
    ap.add_argument("--max-len", type=int, help="override training.max_len (M1's rewrites run ~15% over B1's answers)")
    ap.add_argument("--max-steps", type=int, default=-1, help="Smoke test: stop after this many optimizer steps")
    args = ap.parse_args()
    load_dotenv()

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import (AutoModelForCausalLM, AutoTokenizer, DataCollatorForSeq2Seq, Trainer,
                              TrainerCallback, TrainingArguments)

    cfg = yaml.safe_load(open(args.config))
    t = cfg["training"]
    epochs = args.epochs or t["epochs"]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tok = AutoTokenizer.from_pretrained(cfg["tokenizer"])
    tok.pad_token = t["pad_token"]

    def encode(messages, gen):
        text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=gen)
        return tok(text, add_special_tokens=False).input_ids

    rows, examples_by_data = load_training_rows(args.data)
    max_len = args.max_len or t["max_len"]
    data = [build_example(r["messages"], encode, max_len) for r in rows]
    n_tokens = sum(len(d["input_ids"]) for d in data)
    n_label = sum(x != -100 for d in data for x in d["labels"])
    print(f"training sources: {examples_by_data}")
    print(f"{len(data)} examples, {n_tokens} tokens/epoch, {n_label} trained-on tokens/epoch")

    model = AutoModelForCausalLM.from_pretrained(cfg["tokenizer"], dtype=torch.bfloat16)
    model = get_peft_model(model, LoraConfig(r=t["lora_r"], lora_alpha=t["lora_alpha"],
                                             lora_dropout=t["lora_dropout"],
                                             target_modules=t["target_modules"], task_type="CAUSAL_LM"))
    model.print_trainable_parameters()

    save_epochs = sorted({e for e in (args.save_epochs or t["save_epochs"]) if 0 < e <= epochs})

    class SaveAtEpochs(TrainerCallback):
        def __init__(self):
            self.pending = list(save_epochs)

        def on_step_end(self, a, state, control, model=None, **kw):
            for e in due_saves(self.pending, state.epoch):
                d = out / f"epoch-{e:g}"
                model.save_pretrained(d)
                (d / "point.json").write_text(json.dumps(
                    {"epoch": e, "step": state.global_step, "exact_epoch": state.epoch,
                     "tokens_seen": round(state.epoch * n_tokens),
                     "trained_on_tokens_seen": round(state.epoch * n_label)}))
                print(f"saved {d} at step {state.global_step} (epoch {state.epoch:.3f})")

    targs = TrainingArguments(
        output_dir=str(out / "trainer"), num_train_epochs=epochs, max_steps=args.max_steps,
        per_device_train_batch_size=t["batch_size"], gradient_accumulation_steps=t["grad_accum"],
        learning_rate=t["lr"], lr_scheduler_type="constant", warmup_steps=0, weight_decay=0.0,
        bf16=True, gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        logging_steps=10, save_strategy="no", report_to="none", remove_unused_columns=False,
        seed=cfg["seed"], data_seed=cfg["seed"])
    trainer = Trainer(model=model, args=targs, train_dataset=data,
                      data_collator=DataCollatorForSeq2Seq(tok, padding=True, label_pad_token_id=-100),
                      callbacks=[SaveAtEpochs()])
    start = time.time()
    trainer.train()
    model.save_pretrained(out / "final")

    stats = {"data": args.data[0] if len(args.data) == 1 else args.data,
             "examples_by_data": examples_by_data,
             "examples": len(data), "tokens_per_epoch": n_tokens,
             "trained_on_tokens_per_epoch": n_label, "max_len": max_len,
             "epochs": epochs, "steps": trainer.state.global_step,
             "minutes": round((time.time() - start) / 60, 1), "hyperparameters": t,
             "log_history": trainer.state.log_history}
    (out / "train_stats.json").write_text(json.dumps(stats, indent=1))
    print(f"Done in {stats['minutes']} min, {stats['steps']} steps. Adapters in {out}/")


if __name__ == "__main__":
    main()
