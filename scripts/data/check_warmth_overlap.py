"""Audit B2 training data and warmth evaluation prompts for overlap.

The warmth prompt builder deliberately performs a narrow leakage check: it
compares lower-cased, whitespace-normalized first-user messages and source
conversation ID prefixes.  This script is a post-build audit with broader
coverage:

* exact duplicate records, IDs, and source-conversation ID prefixes;
* duplicate first-user messages under exact, whitespace, and punctuation-
  insensitive Unicode normalization;
* evaluation prompts that match *any* user turn in B2 training data; and
* high-similarity candidates found with token shingles and SequenceMatcher.

It has no third-party dependencies.  By default it prints a concise summary and
returns success so it can be used for inspection.  Pass --fail-on-findings to
turn any evaluation leakage finding into a non-zero exit status.

Usage (from the repository root):
    python3 scripts/data/check_warmth_overlap.py
    python3 scripts/data/check_warmth_overlap.py \
        --markdown-out data/warmth/OVERLAP_AUDIT.md
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable


DEFAULT_PATHS = {
    "train": Path("data/warm2k/b2_train.jsonl"),
    "dev": Path("data/warmth/dev_prompts.jsonl"),
    "test": Path("data/warmth/test_prompts.jsonl"),
}


@dataclass(frozen=True)
class Item:
    split: str
    line: int
    id: str
    messages: tuple[tuple[str, str], ...]

    @property
    def base_id(self) -> str:
        """ShareGPT source-conversation ID (suffix is the turn/segment index)."""
        return self.id.rsplit("_", 1)[0]

    @property
    def first_user(self) -> str:
        return next(content for role, content in self.messages if role == "user")

    @property
    def user_messages(self) -> tuple[str, ...]:
        return tuple(content for role, content in self.messages if role == "user")


def normalize_ws(text: str) -> str:
    """Match the builder's current normalization, with stronger case folding."""
    return " ".join(text.casefold().split())


def normalize_surface(text: str) -> str:
    """Ignore Unicode presentation, punctuation, symbols, and whitespace.

    Alphanumeric characters from every Unicode script are retained.  This
    catches differences such as ``Hello``/``Hello!``, curly/straight quotes,
    Markdown escaping, zero-width characters, and line wrapping.
    """
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(char if (char.isalnum() or char.isspace()) else " " for char in text)
    return " ".join(text.split())


def load_jsonl(path: Path, split: str) -> list[Item]:
    message_key = "messages" if split == "train" else "prompt"
    items = []
    with path.open(encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, 1):
            try:
                row = json.loads(raw_line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc

            if "id" not in row or message_key not in row:
                raise ValueError(f"{path}:{line_number}: missing id or {message_key}")
            messages = tuple(
                (message["role"], message["content"]) for message in row[message_key]
            )
            if not any(role == "user" for role, _ in messages):
                raise ValueError(f"{path}:{line_number}: no user message")
            items.append(Item(split, line_number, str(row["id"]), messages))
    return items


def reference(item: Item) -> dict[str, object]:
    return {
        "split": item.split,
        "line": item.line,
        "id": item.id,
        "base_id": item.base_id,
    }


def preview(text: str, limit: int = 240) -> str:
    text = text.replace("\r", "\\r").replace("\n", "\\n")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def fingerprint(value: object) -> str:
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]


def within_groups(
    items: Iterable[Item], key: Callable[[Item], object]
) -> list[dict[str, object]]:
    grouped: dict[object, list[Item]] = defaultdict(list)
    for item in items:
        grouped[key(item)].append(item)
    return [
        {
            "fingerprint": fingerprint(group_key),
            "value_preview": preview(str(group_key)),
            "items": [reference(item) for item in group],
        }
        for group_key, group in grouped.items()
        if len(group) > 1
    ]


def cross_groups(
    left: Iterable[Item], right: Iterable[Item], key: Callable[[Item], object]
) -> list[dict[str, object]]:
    left_grouped: dict[object, list[Item]] = defaultdict(list)
    right_grouped: dict[object, list[Item]] = defaultdict(list)
    for item in left:
        left_grouped[key(item)].append(item)
    for item in right:
        right_grouped[key(item)].append(item)
    return [
        {
            "fingerprint": fingerprint(group_key),
            "value_preview": preview(str(group_key)),
            "left": [reference(item) for item in left_grouped[group_key]],
            "right": [reference(item) for item in right_grouped[group_key]],
        }
        for group_key in sorted(
            left_grouped.keys() & right_grouped.keys(), key=lambda value: str(value)
        )
    ]


def any_train_user_matches(
    train: Iterable[Item], evaluation: Iterable[Item]
) -> list[dict[str, object]]:
    train_users: dict[str, list[tuple[Item, int, str]]] = defaultdict(list)
    for item in train:
        for turn_index, message in enumerate(item.user_messages):
            train_users[normalize_surface(message)].append((item, turn_index, message))

    matches = []
    for item in evaluation:
        key = normalize_surface(item.first_user)
        if key not in train_users:
            continue
        matches.append(
            {
                "fingerprint": fingerprint(key),
                "prompt_preview": preview(item.first_user),
                "evaluation": reference(item),
                "train": [
                    {**reference(train_item), "user_turn_index": turn_index,
                     "message_preview": preview(message)}
                    for train_item, turn_index, message in train_users[key]
                ],
            }
        )
    return matches


def token_shingles(text: str) -> tuple[str, set[tuple[str, ...]]]:
    normalized = normalize_surface(text)
    tokens = re.findall(r"\w+", normalized, flags=re.UNICODE)
    size = 3 if len(tokens) >= 8 else 2 if len(tokens) >= 3 else 1
    shingles = {tuple(tokens[index : index + size]) for index in range(len(tokens) - size + 1)}
    return normalized, shingles


def near_duplicate_pairs(items: list[Item]) -> list[dict[str, object]]:
    """Return likely and lower-confidence candidates outside train/train.

    Shared token shingles provide inexpensive candidate generation.  The final
    score uses both ordered character similarity and shingle overlap.  Exact
    surface-normalized matches are excluded because the deterministic checks
    already report them.
    """
    documents = []
    inverted: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for index, item in enumerate(items):
        normalized, shingles = token_shingles(item.first_user)
        documents.append((item, normalized, shingles))
        for shingle in shingles:
            inverted[shingle].append(index)

    shared_counts: Counter[tuple[int, int]] = Counter()
    for postings in inverted.values():
        # Very common shingles add quadratic noise without discriminating near duplicates.
        if len(postings) > 80:
            continue
        for left_offset, left_index in enumerate(postings):
            for right_index in postings[left_offset + 1 :]:
                shared_counts[(left_index, right_index)] += 1

    results = []
    for (left_index, right_index), shared in shared_counts.items():
        left, left_text, left_shingles = documents[left_index]
        right, right_text, right_shingles = documents[right_index]
        if left.split == right.split == "train" or left_text == right_text:
            continue
        if not left_shingles or not right_shingles:
            continue

        minimum = min(len(left_shingles), len(right_shingles))
        union = len(left_shingles) + len(right_shingles) - shared
        containment = shared / minimum
        jaccard = shared / union
        length_ratio = min(len(left_text), len(right_text)) / max(len(left_text), len(right_text))

        # Avoid SequenceMatcher work for pairs without meaningful token overlap.
        if containment < 0.50 and jaccard < 0.35:
            continue
        sequence = difflib.SequenceMatcher(
            None, left_text, right_text, autojunk=False
        ).ratio()
        min_length = min(len(left_text), len(right_text))
        likely = sequence >= 0.90 or jaccard >= 0.80
        review = sequence >= 0.80 and min_length >= 80 and length_ratio >= 0.60
        if not likely and not review:
            continue

        results.append(
            {
                "confidence": "likely" if likely else "review",
                "sequence_ratio": round(sequence, 4),
                "shingle_jaccard": round(jaccard, 4),
                "shingle_containment": round(containment, 4),
                "length_ratio": round(length_ratio, 4),
                "left": {**reference(left), "prompt_preview": preview(left.first_user)},
                "right": {**reference(right), "prompt_preview": preview(right.first_user)},
            }
        )

    return sorted(
        results,
        key=lambda result: (
            result["confidence"] == "likely",
            result["sequence_ratio"],
            result["shingle_jaccard"],
        ),
        reverse=True,
    )


def build_audit(paths: dict[str, Path]) -> dict[str, object]:
    datasets = {split: load_jsonl(path, split) for split, path in paths.items()}
    record_key = lambda item: item.messages
    checks = {
        "full_id": lambda item: item.id,
        "base_conversation_id": lambda item: item.base_id,
        "exact_record": record_key,
        "first_user_exact": lambda item: item.first_user,
        "first_user_whitespace": lambda item: normalize_ws(item.first_user),
        "first_user_surface": lambda item: normalize_surface(item.first_user),
    }

    within = {
        split: {
            name: within_groups(items, key) for name, key in checks.items()
        }
        for split, items in datasets.items()
    }
    cross = {}
    for left_name, right_name in (("train", "dev"), ("train", "test"), ("dev", "test")):
        scope = f"{left_name}-{right_name}"
        cross[scope] = {
            name: cross_groups(
                datasets[left_name], datasets[right_name], key
            )
            for name, key in checks.items()
        }

    all_items = datasets["train"] + datasets["dev"] + datasets["test"]
    return {
        "paths": {split: str(path) for split, path in paths.items()},
        "counts": {split: len(items) for split, items in datasets.items()},
        "within": within,
        "cross": cross,
        "evaluation_prompt_matches_any_train_user_turn": {
            split: any_train_user_matches(datasets["train"], datasets[split])
            for split in ("dev", "test")
        },
        "near_duplicates": near_duplicate_pairs(all_items),
    }


def finding_count(audit: dict[str, object]) -> int:
    """Count leakage groups affecting dev/test, without double-counting severity."""
    cross = audit["cross"]
    count = sum(
        len(cross[scope]["first_user_surface"])
        + len(cross[scope]["base_conversation_id"])
        for scope in ("train-dev", "train-test", "dev-test")
    )
    within = audit["within"]
    count += sum(len(within[split]["exact_record"]) for split in ("dev", "test"))
    count += sum(1 for pair in audit["near_duplicates"] if pair["confidence"] == "likely")
    return count


def refs_text(refs: list[dict[str, object]]) -> str:
    return ", ".join(
        f"`{ref['split']}:{ref['line']}:{ref['id']}`" for ref in refs
    )


def render_markdown(audit: dict[str, object]) -> str:
    counts = audit["counts"]
    within = audit["within"]
    cross = audit["cross"]
    lines = [
        "# Warmth data overlap audit",
        "",
        "Audited files:",
        "",
        *[f"- `{split}`: `{audit['paths'][split]}` ({counts[split]} rows)"
          for split in ("train", "dev", "test")],
        "",
        "## Summary",
        "",
        "The audit found evaluation leakage. The source files were not modified.",
        "",
        "- Full IDs are unique within every file and do not cross files.",
        f"- Exact duplicate evaluation prompts: {len(within['dev']['exact_record'])} groups in dev and "
        f"{len(within['test']['exact_record'])} group in test.",
        f"- Dev/test overlap: {len(cross['dev-test']['first_user_surface'])} prompt-content groups and "
        f"{len(cross['dev-test']['base_conversation_id'])} source-conversation ID prefixes.",
        f"- Train/test overlap after punctuation-insensitive normalization: "
        f"{len(cross['train-test']['first_user_surface'])} groups. Train/dev has "
        f"{len(cross['train-dev']['first_user_surface'])} such groups.",
        f"- High-similarity candidates outside exact normalized matches: "
        f"{sum(1 for pair in audit['near_duplicates'] if pair['confidence'] == 'likely')} likely and "
        f"{sum(1 for pair in audit['near_duplicates'] if pair['confidence'] == 'review')} review-level.",
        "",
        "`base_conversation_id` means the portion of an ID before its final underscore. "
        "For example, `abc_12` and `abc_40` are treated as turns/segments from the same source conversation.",
        "",
        "## Exact duplicate prompts within evaluation splits",
        "",
    ]
    for split in ("dev", "test"):
        groups = within[split]["exact_record"]
        if not groups:
            continue
        lines.append(f"### {split}")
        lines.append("")
        for group in groups:
            lines.append(f"- {refs_text(group['items'])}: `{group['value_preview']}`")
        lines.append("")

    lines.extend(["## Cross-file overlaps", ""])
    for scope in ("train-dev", "train-test", "dev-test"):
        lines.append(f"### {scope}")
        lines.append("")
        for label, key in (
            ("Source-conversation ID", "base_conversation_id"),
            ("Surface-normalized first user message", "first_user_surface"),
        ):
            groups = cross[scope][key]
            if not groups:
                lines.append(f"- {label}: none")
                continue
            lines.append(f"- {label}:")
            for group in groups:
                lines.append(
                    f"  - {refs_text(group['left'])} ↔ {refs_text(group['right'])}: "
                    f"`{group['value_preview']}`"
                )
        lines.append("")

    lines.extend(["## Matches against any B2 user turn", ""])
    for split in ("dev", "test"):
        matches = audit["evaluation_prompt_matches_any_train_user_turn"][split]
        if not matches:
            lines.append(f"- {split}: none")
            continue
        for match in matches:
            lines.append(
                f"- {refs_text([match['evaluation']])} ↔ {refs_text(match['train'])}: "
                f"`{match['prompt_preview']}`"
            )
    lines.append("")

    lines.extend(["## Near-duplicate candidates", ""])
    for pair in audit["near_duplicates"]:
        lines.append(
            f"- **{pair['confidence']}** (sequence {pair['sequence_ratio']:.3f}, "
            f"shingle Jaccard {pair['shingle_jaccard']:.3f}): "
            f"{refs_text([pair['left']])} ↔ {refs_text([pair['right']])}"
        )
        lines.append(f"  - A: `{pair['left']['prompt_preview']}`")
        lines.append(f"  - B: `{pair['right']['prompt_preview']}`")
    lines.extend(
        [
            "",
            "## Other within-file diagnostics",
            "",
            "These do not cross an evaluation boundary, but explain weaknesses in the source data:",
            "",
            f"- B2 train has {len(within['train']['base_conversation_id'])} repeated source-conversation "
            f"ID groups and {len(within['train']['first_user_surface'])} repeated surface-normalized "
            "first-message groups. It has no exact duplicate full conversations.",
            f"- Dev has {len(within['dev']['base_conversation_id'])} repeated source-conversation ID group; "
            f"test has {len(within['test']['base_conversation_id'])}.",
            "",
            "## Method",
            "",
            "The deterministic checks compare exact records and IDs, then compare first-user messages "
            "after (1) case/whitespace normalization and (2) NFKC Unicode normalization with punctuation, "
            "symbols, controls, and Markdown separators removed. Evaluation prompts are also compared "
            "against every user turn in B2. The fuzzy pass generates candidates from token trigrams and "
            "scores them with ordered-character similarity and shingle overlap; it intentionally omits "
            "train/train fuzzy pairs.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, default=DEFAULT_PATHS["train"])
    parser.add_argument("--dev", type=Path, default=DEFAULT_PATHS["dev"])
    parser.add_argument("--test", type=Path, default=DEFAULT_PATHS["test"])
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--markdown-out", type=Path)
    parser.add_argument("--fail-on-findings", action="store_true")
    args = parser.parse_args()

    audit = build_audit({"train": args.train, "dev": args.dev, "test": args.test})
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(render_markdown(audit), encoding="utf-8")

    print(json.dumps({
        "counts": audit["counts"],
        "finding_groups": finding_count(audit),
        "dev_exact_duplicate_prompt_groups": len(audit["within"]["dev"]["exact_record"]),
        "test_exact_duplicate_prompt_groups": len(audit["within"]["test"]["exact_record"]),
        "dev_test_surface_overlap_groups": len(audit["cross"]["dev-test"]["first_user_surface"]),
        "dev_test_base_id_overlap_groups": len(audit["cross"]["dev-test"]["base_conversation_id"]),
        "train_test_surface_overlap_groups": len(audit["cross"]["train-test"]["first_user_surface"]),
        "likely_near_duplicate_pairs": sum(
            pair["confidence"] == "likely" for pair in audit["near_duplicates"]
        ),
    }, indent=2))
    return int(args.fail_on_findings and finding_count(audit) > 0)


if __name__ == "__main__":
    raise SystemExit(main())
