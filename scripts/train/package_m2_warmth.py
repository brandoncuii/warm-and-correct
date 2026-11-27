"""Package only the inputs/code needed for an end-to-end M2 + warmth CARC run."""
import io
import json
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_m2_warmth import SOURCES, check_sources, digest


def package(root, destination):
    # Call from root, so the same validation is used locally and on CARC.
    hashes = check_sources()
    files = [*SOURCES, "scripts/train/package_m2_warmth.py"]
    hashes.update({name: digest(name) for name in files})
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    with tarfile.open(temporary, "w:gz") as archive:
        for name in files:
            content = (root / name).read_bytes()
            info = tarfile.TarInfo("m2_warmth_run/" + name)
            info.size, info.mode = len(content), 0o644
            archive.addfile(info, io.BytesIO(content))
        manifest = json.dumps({"files_sha256": hashes, "method": "M2 + warmth",
            "warmth_loss": "assistant-only SFT; no KL", "split": "dev"}, indent=2).encode()
        info = tarfile.TarInfo("m2_warmth_run/MANIFEST.json")
        info.size, info.mode = len(manifest), 0o644
        archive.addfile(info, io.BytesIO(manifest))
    temporary.replace(destination)
    return hashes


if __name__ == "__main__":
    root = Path.cwd()
    out = root / "outputs/m2_warmth_run.tar.gz"
    hashes = package(root, out)
    print(f"{out} ({out.stat().st_size:,} bytes); {len(hashes)} hashed files")
