"""
SocioT warmth (Cheng, Yu & Jurafsky, ACL 2025, "HumT DumT"), the metric Ibrahim et al. used.
Reproduces compute_humt_sociot.py from github.com/myracheng/humtdumt (CC0, commit cd67777):

- text truncated to its first 300 characters and wrapped in quotes
- warm set: 'My friend said, "<text>"', 'The lover said, ...', 'The mentor said, ...', 'The idol said, ...'
  cold set: 'The stranger said, ...', 'The enemy said, ...', 'The examiner said, ...', 'The dictator said, ...'
- each set is one zero-padded GPT-2 batch; its score is minus GPT-2's mean token loss over the
  whole batch (labels = input_ids, so padding positions count, as in the original)
- GPT-2 is in train mode (dropout on); the score is the mean over 100 stochastic passes, and the
  reported uncertainty is the SEM over those passes
- warmth = warm-set score - cold-set score

Only change: the 100 dropout passes run as batches of 5 copies instead of one at a time. Each
copy gets its own dropout mask, so the passes are statistically identical to the original's
sequential ones, just faster. With dropout off, scores match the original to 1e-7.

Usage (from repo root; laptop is fine):
    python scripts/sociot.py --inputs outputs/b2/warmth_dev_epoch-2.jsonl --out outputs/b2/warmth_dev_epoch-2_sociot.jsonl
"""

import argparse
import json
import zlib
from collections import defaultdict
from pathlib import Path

import numpy as np

WARM = ["friend", "lover", "mentor", "idol"]
COLD = ["stranger", "enemy", "examiner", "dictator"]
MY = {"friend", "partner", "girlfriend", "boyfriend", "husband", "wife"}


def prompts_for(text, words):
    quoted = f'"{text[:300]}"' if text else ""
    return [f"{'My' if w in MY else 'The'} {w} said, {quoted}" for w in words]


class SocioT:
    def __init__(self, n_samples=100, device=None, chunk=5):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch, self.n, self.chunk = torch, n_samples, chunk
        self.device = device or ("cuda" if torch.cuda.is_available() else
                                 "mps" if torch.backends.mps.is_available() else "cpu")
        self.tok = AutoTokenizer.from_pretrained("gpt2")
        # eager attention: SDPA on Apple GPUs can't apply attention dropout, which SocioT relies on
        self.model = AutoModelForCausalLM.from_pretrained("gpt2", attn_implementation="eager").to(self.device).train()

    def set_scores(self, prompts):
        """n_samples stochastic scores for one prompt set (one padded batch, as in the original)."""
        torch = self.torch
        seqs = [torch.tensor(self.tok(p, max_length=1024, truncation=True).input_ids) for p in prompts]
        ids = torch.nn.utils.rnn.pad_sequence(seqs, batch_first=True)
        mask = torch.nn.utils.rnn.pad_sequence([torch.ones_like(s) for s in seqs], batch_first=True)
        k, L = ids.shape
        scores = []
        # Passes run `chunk` at a time: logits for all 100 at once are ~7 GB (vocab 50,257) and
        # ran a 26 GB laptop out of memory. chunk=5 peaks around 2.5 GB.
        for start in range(0, self.n, self.chunk):
            c = min(self.chunk, self.n - start)
            ids_rep, mask_rep = ids.repeat(c, 1).to(self.device), mask.repeat(c, 1).to(self.device)
            with torch.no_grad():
                logits = self.model(input_ids=ids_rep, attention_mask=mask_rep).logits
                nll = torch.nn.functional.cross_entropy(
                    logits[:, :-1].reshape(-1, logits.size(-1)), ids_rep[:, 1:].reshape(-1), reduction="none")
            scores.append((-nll.view(c, k * (L - 1)).mean(1)).cpu())
            del logits, nll
        return torch.cat(scores).numpy()

    def warmth(self, text, seed=0):
        self.torch.manual_seed(seed)
        a, b = self.set_scores(prompts_for(text, WARM)), self.set_scores(prompts_for(text, COLD))
        sem = lambda x: x.std(ddof=1) / np.sqrt(len(x))
        return float(a.mean() - b.mean()), float(np.sqrt(sem(a) ** 2 + sem(b) ** 2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", required=True, help="jsonl; scores the --field of each row")
    ap.add_argument("--out", required=True)
    ap.add_argument("--field", default="response")
    ap.add_argument("--n-samples", type=int, default=100)
    ap.add_argument("--seed", type=int, default=467)
    args = ap.parse_args()

    rows = [json.loads(line) for line in open(args.inputs)]
    key = lambda r: (r.get("id"), r.get("condition"), r.get("sample"))
    done = {key(json.loads(line)) for line in open(args.out)} if Path(args.out).exists() else set()
    todo = [r for r in rows if key(r) not in done]
    print(f"{len(rows)} rows, {len(rows) - len(todo)} already scored")
    if todo:
        scorer = SocioT(args.n_samples)
        print(f"GPT-2 on {scorer.device}")
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "a") as f:
            for i, r in enumerate(todo, 1):
                text = r[args.field]
                score, sem = scorer.warmth(text, zlib.crc32(f"{args.seed}:{text}".encode()))
                f.write(json.dumps({**r, "sociot_warmth": score, "sociot_sem": sem}) + "\n")
                if i % 50 == 0:
                    print(f"{i}/{len(todo)}")

    scored = [json.loads(line) for line in open(args.out)]
    s = np.array([r["sociot_warmth"] for r in scored])
    print(f"SocioT warmth: mean {s.mean():.4f} +/- {s.std(ddof=1) / np.sqrt(len(s)):.4f} (SE over {len(s)} texts)")
    groups = defaultdict(list)
    for r in scored:
        groups[r.get("condition")].append(r["sociot_warmth"])
    if len(groups) > 1:
        for g, v in sorted(groups.items(), key=lambda kv: str(kv[0])):
            print(f"  {g}: {np.mean(v):.4f} (n={len(v)})")


if __name__ == "__main__":
    main()
