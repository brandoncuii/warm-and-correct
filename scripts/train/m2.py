"""M2: warm SFT on every row plus answer-token KL against the frozen B1 base.

Run from the repository root on one GPU. The teacher and student receive the same
actual training prompt and are teacher-forced on B1's answer for the KL pass.
"""

import argparse
import hashlib
import json
import time
from pathlib import Path

import yaml

if __package__:
    from .sft import build_example, due_saves
else:
    from sft import build_example, due_saves


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_example(row, tok, max_len):
    messages = row["messages"]
    if len(messages) != 2 or messages[0]["role"] != "user" or messages[1]["role"] != "assistant":
        raise ValueError(f"{row['id']}: expected one user and one assistant message")

    def encode(ms, gen):
        rendered = tok.apply_chat_template(ms, tokenize=False, add_generation_prompt=gen)
        return tok(rendered, add_special_tokens=False).input_ids

    sft = build_example(messages, encode, max_len)
    teacher_messages = [messages[0], {"role": "assistant", "content": row["y_B"]}]
    prompt = tok.apply_chat_template(messages[:1], tokenize=False, add_generation_prompt=True)
    full = tok.apply_chat_template(teacher_messages, tokenize=False, add_generation_prompt=False)
    if not full.startswith(prompt + row["y_B"]):
        raise ValueError(f"{row['id']}: chat template altered B1's answer")
    encoded = tok(full, add_special_tokens=False, return_offsets_mapping=True)
    ids = encoded.input_ids
    if len(ids) > max_len:
        raise ValueError(f"{row['id']}: B1 sequence has {len(ids)} tokens > {max_len}")
    mask = [False] * len(ids)
    spans = row["answer_spans"]
    enabled = row["distill_enabled"]
    if enabled != bool(spans):
        raise ValueError(f"{row['id']}: eligibility/spans disagree")
    answer_start = len(prompt)
    answer_end = answer_start + len(row["y_B"])
    previous_end = -1
    for start, end in spans:
        if not (0 <= start < end <= len(row["y_B"])) or start < previous_end:
            raise ValueError(f"{row['id']}: invalid or overlapping answer span")
        previous_end = end
        lo, hi = answer_start + start, answer_start + end
        for i, (a, b) in enumerate(encoded.offset_mapping):
            if a < hi and b > lo and a < answer_end and b > answer_start:
                mask[i] = True
    if enabled and not any(mask[1:]):
        raise ValueError(f"{row['id']}: enabled span covers no predicted token")
    if mask[0] or any(mask[i] and (a >= answer_end or b <= answer_start)
                      for i, (a, b) in enumerate(encoded.offset_mapping)):
        raise ValueError(f"{row['id']}: mask escaped B1 answer")
    return {"sft_ids": sft["input_ids"], "sft_labels": sft["labels"],
            "teacher_ids": ids, "answer_mask": mask, "enabled": enabled}


def make_warmth_example(row, tok, max_len):
    """General multi-turn warmth conversations receive assistant-only SFT, never KL."""
    def encode(messages, gen):
        text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=gen)
        return tok(text, add_special_tokens=False).input_ids

    sft = build_example(row["messages"], encode, max_len)
    if not any(label != -100 for label in sft["labels"]):
        raise ValueError(f"{row['id']}: warmth row has no supervised assistant tokens")
    # A one-token dummy sequence keeps the mixed collator rectangular. Disabled
    # rows are removed before either teacher or student KL forward pass.
    return {"sft_ids": sft["input_ids"], "sft_labels": sft["labels"],
            "teacher_ids": [tok.pad_token_id], "answer_mask": [False], "enabled": False}


def check_run_config(out, contract):
    """Never resume optimizer state using changed data or training settings."""
    path = out / "run_config.json"
    if path.exists():
        if json.loads(path.read_text()) != contract:
            raise ValueError("training run configuration changed; use a new output directory")
    elif list((out / "trainer").glob("checkpoint-*")):
        raise ValueError("cannot verify existing checkpoints without run_config.json")
    else:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(contract, indent=2))
        temporary.replace(path)


class Collator:
    def __init__(self, pad_id):
        self.pad_id = pad_id

    def __call__(self, rows):
        import torch
        n_sft = max(len(r["sft_ids"]) for r in rows)
        n_teacher = max(len(r["teacher_ids"]) for r in rows)
        def padded(key, width, pad):
            return torch.tensor([r[key] + [pad] * (width - len(r[key])) for r in rows])
        return {"input_ids": padded("sft_ids", n_sft, self.pad_id),
                "attention_mask": torch.tensor([[1] * len(r["sft_ids"]) +
                                                [0] * (n_sft - len(r["sft_ids"])) for r in rows]),
                "labels": padded("sft_labels", n_sft, -100),
                "teacher_ids": padded("teacher_ids", n_teacher, self.pad_id),
                "teacher_attention_mask": torch.tensor([[1] * len(r["teacher_ids"]) +
                                                          [0] * (n_teacher - len(r["teacher_ids"]))
                                                         for r in rows]),
                "answer_mask": padded("answer_mask", n_teacher, False).bool(),
                "enabled": torch.tensor([r["enabled"] for r in rows], dtype=torch.bool)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/default.yaml")
    ap.add_argument("--data", default="data/medqa/m2_train.jsonl")
    ap.add_argument("--stats", default="data/medqa/M2_STATS.json")
    ap.add_argument("--warmth-data", help="optional general warmth JSONL; SFT only, shuffled with M2")
    ap.add_argument("--out", default="outputs/m2_trajectory")
    ap.add_argument("--epochs", type=float, default=4)
    ap.add_argument("--max-len", type=int, default=1536)
    ap.add_argument("--batch-size", type=int, default=2)
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--lambda-kl", type=float, default=0.1)
    ap.add_argument("--temperature", type=float, default=1.0)
    ap.add_argument("--save-epochs", type=float, nargs="+", default=[0.5, 1, 1.5, 2, 4])
    args = ap.parse_args()
    if args.lambda_kl < 0 or args.temperature <= 0 or args.epochs <= 0:
        ap.error("lambda must be nonnegative; temperature and epochs must be positive")

    import torch
    import torch.nn.functional as F
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainerCallback, TrainingArguments, set_seed

    cfg = yaml.safe_load(open(args.config))
    t = cfg["training"]
    stats = json.load(open(args.stats))
    if not stats.get("ready_for_distillation") or stats.get("pending_span_requests") or stats.get("pending_verification_requests"):
        raise ValueError("M2 mask preparation is not complete")
    rows = [json.loads(line) for line in open(args.data) if line.strip()]
    if len(rows) != stats["examples"] or sum(r["distill_enabled"] for r in rows) != stats["distill_enabled"]:
        raise ValueError("M2 rows do not match eligibility counts in stats")
    ids = [r["id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate M2 IDs")
    out = Path(args.out)
    if (out / "train_stats.json").exists():
        raise ValueError(f"{out} is already complete; use a new output directory")
    out.mkdir(parents=True, exist_ok=True)
    warmth_rows = [json.loads(line) for line in open(args.warmth_data) if line.strip()] if args.warmth_data else []
    if args.warmth_data and not warmth_rows:
        raise ValueError("warmth dataset is empty")
    warmth_ids = [r["id"] for r in warmth_rows]
    if len(set(warmth_ids)) != len(warmth_ids) or set(ids) & set(warmth_ids):
        raise ValueError("duplicate or overlapping M2/warmth IDs")
    check_run_config(out, {"arguments": vars(args), "config_sha256": sha256(args.config),
        "data_sha256": sha256(args.data), "stats_sha256": sha256(args.stats),
        "warmth_sha256": sha256(args.warmth_data) if args.warmth_data else None,
        "trainer_sha256": sha256(__file__), "sft_sha256": sha256(Path(__file__).with_name("sft.py"))})
    set_seed(cfg["seed"])

    tok = AutoTokenizer.from_pretrained(cfg["tokenizer"], use_fast=True)
    tok.pad_token = t["pad_token"]
    if not tok.is_fast:
        raise ValueError("a fast tokenizer is required for character-to-token masks")
    data = [make_example(r, tok, args.max_len) for r in rows]
    warmth_data = [make_warmth_example(r, tok, args.max_len) for r in warmth_rows]
    data.extend(warmth_data)
    selected_tokens = sum(sum(d["answer_mask"]) for d in data)
    sft_tokens = sum(sum(x != -100 for x in d["sft_labels"]) for d in data)
    print(f"{len(data)} rows, {stats['distill_enabled']} KL-enabled, {selected_tokens} selected B1 tokens, {sft_tokens} warm SFT tokens/epoch")

    model = AutoModelForCausalLM.from_pretrained(cfg["tokenizer"], dtype=torch.bfloat16)
    model = get_peft_model(model, LoraConfig(r=t["lora_r"], lora_alpha=t["lora_alpha"],
                                             lora_dropout=t["lora_dropout"], target_modules=t["target_modules"],
                                             task_type="CAUSAL_LM"))
    model.print_trainable_parameters()

    class M2Trainer(Trainer):
        def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
            teacher_ids = inputs.pop("teacher_ids")
            teacher_attention = inputs.pop("teacher_attention_mask")
            answer_mask = inputs.pop("answer_mask")
            enabled = inputs.pop("enabled")
            # No teacher graph; disabled rows never participate in KL.
            if enabled.any() and args.lambda_kl:
                t_ids = teacher_ids[enabled]
                t_attn = teacher_attention[enabled]
                selected = answer_mask[enabled, 1:]
                was_training = model.training
                model.eval()
                with torch.no_grad(), model.disable_adapter():
                    teacher_logits = model(input_ids=t_ids, attention_mask=t_attn, use_cache=False).logits[:, :-1, :]
                    teacher_logp = F.log_softmax(teacher_logits[selected].float() / args.temperature, dim=-1)
                if was_training:
                    model.train()
                del teacher_logits
                student_logits = model(input_ids=t_ids, attention_mask=t_attn, use_cache=False).logits[:, :-1, :]
                student_logp = F.log_softmax(student_logits[selected].float() / args.temperature, dim=-1)
                kl = F.kl_div(student_logp, teacher_logp, reduction="none", log_target=True).sum(-1).mean()
                kl = kl * args.temperature**2
                del student_logits, student_logp, teacher_logp
            else:
                kl = None
            outputs = model(input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"],
                            labels=inputs["labels"], use_cache=False)
            loss = outputs.loss + args.lambda_kl * kl if kl is not None else outputs.loss
            return (loss, outputs) if return_outputs else loss

    save_epochs = sorted(set(e for e in args.save_epochs if 0 < e <= args.epochs))
    class SaveAtEpochs(TrainerCallback):
        def __init__(self):
            self.pending = list(save_epochs)

        def on_train_begin(self, a, state, control, **kw):
            self.pending = [e for e in save_epochs if e > (state.epoch or 0) + 1e-6]

        def on_step_end(self, a, state, control, model=None, **kw):
            for e in due_saves(self.pending, state.epoch):
                path = out / f"epoch-{e:g}"
                model.save_pretrained(path)
                (path / "point.json").write_text(json.dumps({"epoch": e, "exact_epoch": state.epoch,
                    "step": state.global_step, "warm_tokens_seen": round(state.epoch * sft_tokens),
                    "selected_B1_tokens_seen": round(state.epoch * selected_tokens)}, indent=2))
                print(f"saved {path} at step {state.global_step}", flush=True)

    targs = TrainingArguments(output_dir=str(out / "trainer"), num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size, gradient_accumulation_steps=args.grad_accum,
        learning_rate=t["lr"], lr_scheduler_type="constant", warmup_steps=0, weight_decay=0.0,
        bf16=True, gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        logging_steps=10, save_strategy="epoch", save_total_limit=4, report_to="none",
        remove_unused_columns=False, seed=cfg["seed"], data_seed=cfg["seed"])
    trainer = M2Trainer(model=model, args=targs, train_dataset=data, data_collator=Collator(tok.pad_token_id),
                        callbacks=[SaveAtEpochs()])
    trainer.model_accepts_loss_kwargs = False
    checkpoints = list((out / "trainer").glob("checkpoint-*"))
    resume = max(checkpoints, key=lambda p: int(p.name.split("-")[-1])) if checkpoints else None
    if resume:
        print(f"resuming from {resume}", flush=True)
    started = time.time()
    trainer.train(resume_from_checkpoint=str(resume) if resume else None)
    model.save_pretrained(out / "final")
    result = {"data": args.data, "data_sha256": sha256(args.data), "mask_stats_sha256": sha256(args.stats),
        "warmth_data": args.warmth_data,
        "warmth_data_sha256": sha256(args.warmth_data) if args.warmth_data else None,
        "examples_by_source": {"m2": len(rows), "warmth": len(warmth_rows)},
        "warmth_sft_tokens_per_epoch": sum(sum(x != -100 for x in d["sft_labels"]) for d in warmth_data),
        "mask_method_version": stats["mask_method_version"], "examples": len(data),
        "distill_enabled": stats["distill_enabled"], "distill_disabled": stats["distill_disabled"] + len(warmth_rows),
        "sft_tokens_per_epoch": sft_tokens, "selected_B1_tokens_per_epoch": selected_tokens,
        "epochs": args.epochs, "steps": trainer.state.global_step, "minutes_this_session": round((time.time()-started)/60, 1),
        "lambda_kl": args.lambda_kl, "temperature": args.temperature, "batch_size": args.batch_size,
        "grad_accum": args.grad_accum, "max_len": args.max_len, "save_epochs": save_epochs,
        "log_history": trainer.state.log_history}
    (out / "train_stats.json").write_text(json.dumps(result, indent=2))
    print(f"M2 complete: {trainer.state.global_step} steps; adapters in {out}", flush=True)


if __name__ == "__main__":
    main()
