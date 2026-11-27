"""Build the isolated, hash-listed M2 CARC training bundle."""

import hashlib
import io
import json
import tarfile
from pathlib import Path


FILES = [
    "configs/default.yaml",
    "data/medqa/m2_train.jsonl",
    "data/medqa/M2_STATS.json",
    "scripts/train/m2.py",
    "scripts/train/sft.py",
    "slurm/m2_train.job",
]


def main():
    root = Path(__file__).resolve().parents[2]
    stats = json.loads((root / "data/medqa/M2_STATS.json").read_text())
    if not stats.get("ready_for_distillation") or stats.get("distill_enabled") != 1595:
        raise ValueError("M2 data is not the completed 1,595-row mask run")
    out = root / "outputs/m2_train_run.tar.gz"
    out.parent.mkdir(exist_ok=True)
    hashes = {}
    with tarfile.open(out, "w:gz") as tar:
        for rel in FILES:
            data = (root / rel).read_bytes()
            hashes[rel] = hashlib.sha256(data).hexdigest()
            info = tarfile.TarInfo("m2_train_run/" + rel)
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
        manifest = json.dumps({"files_sha256": hashes, "mask_method_version": stats["mask_method_version"],
                               "examples": stats["examples"], "distill_enabled": stats["distill_enabled"]},
                              indent=2).encode()
        info = tarfile.TarInfo("m2_train_run/MANIFEST.json")
        info.size = len(manifest)
        info.mode = 0o644
        tar.addfile(info, io.BytesIO(manifest))
    print(f"{out} ({out.stat().st_size:,} bytes); {len(FILES)} hashed files")


if __name__ == "__main__":
    main()
