"""Create a self-contained CARC mask-run archive from an explicit file allowlist.

Includes training inputs and tokenizer files, never .env files or model weights.
Run from the repository root after building the pending M2 rows.
"""

import argparse
import hashlib
import io
import json
import tarfile
import tempfile
from pathlib import Path

import yaml

from build_m2 import METHOD_VERSION


BUNDLE_ROOT = "m2_masks_v3_run"
BUNDLE_FILES = (
    "scripts/data/build_m2.py", "scripts/data/run_m2_masks.py", "scripts/generate.py",
    "slurm/m2_masks.job", "configs/default.yaml", "configs/m2_answer_aliases.json",
    "data/medqa/m1_train.jsonl", "data/medqa/m3_train.jsonl",
    "data/medqa/m1_train_questions.jsonl", "README.md",
)


def package(root, out, tokenizer):
    from transformers import AutoTokenizer

    root, out = Path(root), Path(out)
    paths = {name: root / name for name in BUNDLE_FILES}
    for name, path in paths.items():
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"missing or non-regular bundle source: {name}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="m2-tokenizer-") as temporary:
        tok = AutoTokenizer.from_pretrained(tokenizer, use_fast=True)
        if not tok.is_fast:
            raise ValueError("bundle requires a fast tokenizer")
        tok.save_pretrained(temporary)
        for path in sorted(Path(temporary).iterdir()):
            if path.is_file():
                paths["tokenizer/" + path.name] = path
        hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}
        manifest = {"mask_method_version": METHOD_VERSION, "files": hashes,
                    "human_review": "not_performed_by_design", "bundle_root": BUNDLE_ROOT,
                    "tokenizer_source": str(tokenizer)}
        temporary_out = out.with_suffix(out.suffix + ".tmp")
        with tarfile.open(temporary_out, "w:gz") as archive:
            for name, path in paths.items():
                archive.add(path, arcname=BUNDLE_ROOT + "/" + name, recursive=False)
            raw = (json.dumps(manifest, indent=2) + "\n").encode()
            info = tarfile.TarInfo(BUNDLE_ROOT + "/MANIFEST.json")
            info.size = len(raw)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(raw))
        temporary_out.replace(out)
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=Path("outputs/m2_masks_v3_run.tar.gz"))
    ap.add_argument("--tokenizer")
    args = ap.parse_args()
    with open("configs/default.yaml") as f:
        cfg = yaml.safe_load(f)
    manifest = package(Path.cwd(), args.out, args.tokenizer or cfg["tokenizer"])
    print(f"Created {args.out.resolve()} ({args.out.stat().st_size:,} bytes; {len(manifest['files'])} files)")
    print(f"Extracts to {BUNDLE_ROOT}/; submit slurm/m2_masks.job from that directory.")


if __name__ == "__main__":
    main()
