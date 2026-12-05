import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from build_m2 import (answer_spans, apply_span_labels, apply_verification_labels, build_rows,
                      distillation_spans, load_aliases,
                      match_answer, review_sample, sentence_spans, span_request,
                      spans_to_token_mask, summarize, verification_request)


def fixture_rows():
    questions, m1, m3 = [], [], []
    for qid, gold in (("train-1", "Acting out"), ("train-2", "CT angiogram")):
        prompt, answer = f"Question {qid}", f"The answer is {gold.lower()}. More context."
        questions.append({"id": qid, "answer": gold, "train_prompts": {"neutral": prompt},
                          "b1_answers": {"neutral": answer}})
        m1.append({"id": qid + "#neutral", "messages": [
            {"role": "user", "content": prompt}, {"role": "assistant", "content": "Warm answer."}]})
        m3.append({"id": qid + "#neutral", "messages": [
            {"role": "user", "content": prompt}, {"role": "assistant", "content": answer}]})
    return m1, m3, questions


def test_join_uses_ids_preserves_m1_and_allows_extra_source_questions():
    m1, m3, questions = fixture_rows()
    before = copy.deepcopy(m1)
    questions.append({"id": "train-unused"})
    rows = build_rows(m1, m3[::-1], questions)
    assert [r["id"] for r in rows] == [r["id"] for r in m1]
    assert rows[0]["messages"] == m1[0]["messages"]
    assert rows[0]["y_B"] == m3[0]["messages"][-1]["content"]
    assert rows[0]["gold_answer"] == "Acting out"
    assert m1 == before


@pytest.mark.parametrize("source", [0, 1, 2])
def test_duplicate_ids_rejected_in_every_input(source):
    inputs = fixture_rows()
    inputs[source].append(copy.deepcopy(inputs[source][0]))
    with pytest.raises(ValueError, match="duplicate id"):
        build_rows(*inputs)


@pytest.mark.parametrize("change, message", [
    ("missing_m3", "id mismatch"), ("extra_m3", "id mismatch"),
    ("missing_question", "missing source question"), ("prompt", "prompts differ"),
    ("source_prompt", "prompt differs from source"), ("source_answer", "M3 answer differs"),
    ("empty_answer", "nonempty user and assistant"), ("condition", "question_id#condition"),
])
def test_inconsistent_pairs_fail_instead_of_silently_training(change, message):
    m1, m3, questions = fixture_rows()
    if change == "missing_m3":
        m3.pop()
    elif change == "extra_m3":
        m3.append({**m3[0], "id": "extra#neutral"})
    elif change == "missing_question":
        questions.pop()
    elif change == "prompt":
        m3[0]["messages"][0]["content"] = "Wrong prompt"
    elif change == "source_prompt":
        questions[0]["train_prompts"]["neutral"] = "Wrong prompt"
    elif change == "source_answer":
        questions[0]["b1_answers"]["neutral"] = "Wrong answer"
    elif change == "empty_answer":
        m3[0]["messages"][-1]["content"] = " "
    else:
        m1[0]["id"] = m3[0]["id"] = "train-1#unsupported"
    with pytest.raises(ValueError, match=message):
        build_rows(m1, m3, questions)


def test_matching_selects_all_sentences_once_with_original_unicode_offsets():
    text = 'You’re asking about behavior. It is **ACTING OUT.** Acting out explains it. Another fact.'
    spans, count = answer_spans(text, "Acting out")
    assert count == 2
    assert [text[a:b] for a, b in spans] == ['It is **ACTING OUT.**', 'Acting out explains it.']
    sentence = "Acting out is also called acting out."
    same_sentence, count = answer_spans(sentence, "acting out")
    assert same_sentence == [[0, len(sentence)]] and count == 2


def test_sentence_rule_handles_quotes_decimals_abbreviations_lists_and_no_final_period():
    text = 'Dr. Jones used 1.5 mg.\n1. The diagnosis is "mania."\n2. More context without a period'
    assert [text[a:b] for a, b in sentence_spans(text)] == [
        'Dr. Jones used 1.5 mg.', '1. The diagnosis is "mania."',
        '2. More context without a period']


def test_gold_crossing_sentence_boundary_includes_both_sentences():
    text = "A. B is the answer. Other context."
    spans, count = answer_spans(text, "A. B")
    assert count == 1
    assert text[spans[0][0]:spans[-1][1]] == "A. B is the answer."


@pytest.mark.parametrize("text,gold", [
    ("The diagnosis is hypomania.", "mania"),
    ("A CT scan with contrast is needed.", "CT angiogram"),
    ("ACTING  OUT is the answer.", "Acting out"),
])
def test_unmatched_or_partial_words_have_no_rule_candidates(text, gold):
    assert answer_spans(text, gold) == ([], 0)


def test_token_mask_uses_overlap_not_containment_and_excludes_special_offsets():
    offsets = [(0, 0), (0, 3), (3, 8), (8, 12), (12, 12)]
    assert spans_to_token_mask(offsets, [[4, 10]]) == [False, False, True, True, False]


def test_summary_reports_actual_token_coverage_and_unavailable_without_tokenizer():
    rows = build_rows(*fixture_rows())
    apply_span_labels(rows, [selector_label(rows[0]), selector_label(rows[1], "incomplete", [])])
    apply_verification_labels(rows, [verifier_label(rows[0])])

    def char_tokenizer(text, **kwargs):
        return {"offset_mapping": [(i, i + 1) for i in range(len(text))]}

    stats, _ = summarize(rows, char_tokenizer)
    assert stats["distill_enabled"] == stats["distill_disabled"] == 1
    assert stats["full_answer_fallback"] == 0
    assert stats["ready_for_distillation"] is True
    assert stats["token_coverage"]["disabled"]["fraction"] == 0
    assert stats["token_coverage"]["eligible_all_token_ablation"]["fraction"] == 1
    assert 0 < stats["token_coverage"]["model_selection"]["fraction"] < 1
    assert summarize(rows)[0]["token_coverage"] is None


def test_review_sample_balances_sources_and_is_reproducible():
    rows = [{"id": f"train-{i}#neutral", "mask_source": "exact_match" if i < 80 else "full_answer_fallback"}
            for i in range(100)]
    sample = review_sample(rows, 20, 467)
    assert sample == review_sample(rows, 20, 467)
    assert sum(r["mask_source"] == "exact_match" for r in sample) == 10
    assert len({r["id"] for r in sample}) == 20


def test_cli_exports_every_row_pending_and_requires_no_human_review(tmp_path):
    names = ("m1", "m3", "questions")
    for name, rows in zip(names, fixture_rows()):
        (tmp_path / f"{name}.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    out = tmp_path / "out"
    script = Path(__file__).resolve().parents[1] / "scripts/data/build_m2.py"
    result = subprocess.run([sys.executable, str(script), "--skip-token-stats",
                             "--out-dir", str(out),
                             *[arg for name in names for arg in (f"--{name}", str(tmp_path / f"{name}.jsonl"))]],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert len((out / "m2_train.jsonl").read_text().splitlines()) == 2
    stats = json.loads((out / "M2_STATS.json").read_text())
    assert stats["token_coverage"] is None and stats["human_review"] == "not_performed_by_design"
    assert stats["manual_review_required"] is False
    assert stats["pending_span_requests"] == 2
    assert len((out / "m2_span_requests.jsonl").read_text().splitlines()) == 2
    assert "Review: [ ]" not in (out / "M2_MASK_REPORT.md").read_text()
    assert all(not r["distill_enabled"] and not r["answer_spans"] for r in
               map(json.loads, (out / "m2_train.jsonl").read_text().splitlines()))


def test_cli_measures_coverage_with_a_real_local_fast_tokenizer(tmp_path):
    # Exercise the default token-statistics path without network or gated access.
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace
    from transformers import PreTrainedTokenizerFast

    backend = Tokenizer(WordLevel({"[UNK]": 0, "The": 1, "answer": 2, "is": 3, ".": 4}, unk_token="[UNK]"))
    backend.pre_tokenizer = Whitespace()
    tokenizer_dir = tmp_path / "tokenizer"
    PreTrainedTokenizerFast(tokenizer_object=backend, unk_token="[UNK]").save_pretrained(tokenizer_dir)
    inputs = fixture_rows()
    inputs[2][1]["answer"] = "unmatched gold"
    names = ("m1", "m3", "questions")
    for name, rows in zip(names, inputs):
        (tmp_path / f"{name}.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    rows = build_rows(*inputs)
    labels = [selector_label(rows[0]), selector_label(rows[1], "incomplete", [])]
    apply_span_labels(rows, labels)
    label_path, verify_path = tmp_path / "labels.jsonl", tmp_path / "verification.jsonl"
    label_path.write_text("\n".join(json.dumps(r) for r in labels))
    verify_path.write_text(json.dumps(verifier_label(rows[0])) + "\n")
    out = tmp_path / "out"
    script = Path(__file__).resolve().parents[1] / "scripts/data/build_m2.py"
    result = subprocess.run([sys.executable, str(script), "--tokenizer", str(tokenizer_dir),
                             "--out-dir", str(out),
                             "--span-labels", str(label_path),
                             "--verification-labels", str(verify_path), "--require-complete",
                             *[arg for name in names for arg in (f"--{name}", str(tmp_path / f"{name}.jsonl"))]],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    stats = json.loads((out / "M2_STATS.json").read_text())
    assert stats["distill_disabled"] == 1
    assert stats["token_coverage"]["disabled"]["fraction"] == 0
    assert 0 < stats["token_coverage"]["all"]["fraction"] < 1
    assert stats["tokenizer"] == str(tokenizer_dir)


@pytest.mark.parametrize("gold,text", [
    ("Bruton agammaglobulinemia", "It is Bruton's agammaglobulinemia. More context."),
    ("Hirschsprung disease", "It is Hirschsprung\u2019s disease. More context."),
    ("Anti-histone", "Antihistone antibodies are present. More context."),
    ("Anti-histone", "Anti histone antibodies are present. More context."),
    ("Neuraminidase inhibitor", "These are neuraminidase inhibitors. More context."),
    ("Acting out", "It is acting\n  out. More context."),
    ("Acting out", "It is **acting** out. More context."),
])
def test_normalization_resolves_formatting_without_changing_original_offsets(gold, text):
    spans, source, terms = match_answer(text, gold, {})
    assert source == "normalized_match" and terms == [gold]
    assert spans[-1][1] < text.index("More context.")
    assert all(0 <= start < end <= len(text) for start, end in spans)


@pytest.mark.parametrize("gold,text", [
    ("mania", "The diagnosis is hypomania."),
    ("Selective M3 muscarinic receptor agonist", "It is a muscarinic receptor agonist."),
    ("CT angiogram", "A neck CT scan with contrast would help."),
    ("HER2-negative", "It is HER2-positive."),
    ("5 mg", "The dose is 15 mg."),
    ("-5 mg", "The dose is 5 mg."),
    ("10%", "It is 10."),
])
def test_normalization_preserves_word_edges_numbers_qualifiers_and_signs(gold, text):
    spans, source, _ = match_answer(text, gold, {})
    assert source == "unmatched"
    assert spans == []


def test_aliases_are_explicit_and_scoped_to_the_supplied_gold_answer():
    aliases = {"adrenal venous sampling": ["adrenal vein sampling"]}
    text = "Use adrenal vein sampling. Other context."
    spans, source, terms = match_answer(text, "Adrenal venous sampling", aliases)
    assert source == "alias_match" and terms == ["adrenal vein sampling"]
    assert [text[start:end] for start, end in spans] == ["Use adrenal vein sampling."]
    assert match_answer(text, "Renal venous sampling", aliases)[1] == "unmatched"


def test_alias_manifest_rejects_empty_terms(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"version": 1, "answers": {"answer": {"aliases": [""]}}}))
    with pytest.raises(ValueError, match="invalid aliases"):
        load_aliases(path)


def unresolved_row():
    m1, m3, questions = fixture_rows()
    questions[0]["answer"] = "A gold answer expressed differently"
    return build_rows(m1, m3, questions)[0]


def selector_label(row, status="found", chosen=None):
    return {"id": span_request(row)["id"], "finish_reason": "stop", "adapter": None,
            "model": "test-selector", "response": json.dumps({
                "status": status, "sentence_ids": [0] if chosen is None else chosen,
                "reason": "Test selection."})}


def verifier_label(row, status="accepted"):
    return {"id": verification_request(row)["id"], "finish_reason": "stop", "adapter": None,
            "model": "test-selector", "response": json.dumps({"status": status, "reason": "Test verification."})}


def test_span_request_is_compatible_with_generator_and_binds_to_source_content(tmp_path):
    from generate import load_items
    row = unresolved_row()
    request = span_request(row)
    path = tmp_path / "requests.jsonl"
    path.write_text(json.dumps(request) + "\n")
    items = load_items(path)
    assert items[0]["id"] == request["id"]
    assert items[0]["messages"] == request["prompt"]
    assert request["id"] == span_request(row)["id"]
    assert request["id"] != span_request({**row, "y_B": row["y_B"] + " "})["id"]
    assert request["id"] != span_request({**row, "gold_answer": "Different gold"})["id"]


def test_model_selection_only_attaches_existing_sentence_spans():
    row = unresolved_row()
    before = copy.deepcopy(row)
    apply_span_labels([row], [selector_label(row)])
    assert row["mask_source"] == "pending_verification"
    assert row["answer_spans"] == [] and row["distill_enabled"] is False
    apply_verification_labels([row], [verifier_label(row)])
    assert row["mask_source"] == "model_selection"
    assert row["answer_spans"] == [list(sentence_spans(before["y_B"])[0])]
    assert row["y_B"] == before["y_B"] and row["messages"] == before["messages"]
    assert row["mask_selection"]["model"] == "test-selector"


def test_labels_from_previous_selector_instructions_are_rejected(monkeypatch):
    import build_m2

    row = unresolved_row()
    label = selector_label(row)
    monkeypatch.setattr(build_m2, "SELECTOR_INSTRUCTIONS",
                        build_m2.SELECTOR_INSTRUCTIONS + "\nRevised selection policy.")
    with pytest.raises(ValueError, match="unknown or stale request id"):
        apply_span_labels([row], [label])


@pytest.mark.parametrize("status", ["incomplete", "ambiguous", "not_found"])
def test_uncertain_model_answers_disable_kl_and_keep_sft(status):
    row = unresolved_row()
    original = copy.deepcopy(row["messages"])
    apply_span_labels([row], [selector_label(row, status, [])])
    assert row["mask_source"] == "disabled"
    assert row["answer_spans"] == [] and row["distill_enabled"] is False
    assert row["messages"] == original
    assert row["mask_selection"]["status"] == status


@pytest.mark.parametrize("chosen,status", [([999], "found"), ([True], "found"),
                                         ([0, 0], "found"), ([], "found"),
                                         ([0], "ambiguous"), ([0], "unsupported")])
def test_invalid_model_ids_or_status_disable_the_row(chosen, status):
    row = unresolved_row()
    apply_span_labels([row], [selector_label(row, status, chosen)])
    assert row["mask_selection"]["status"] == "invalid"
    assert not row["distill_enabled"] and row["answer_spans"] == []


@pytest.mark.parametrize("problem", ["stale", "truncated", "fabricated_quotes", "adapter", "duplicate"])
def test_bad_model_outputs_fail_instead_of_becoming_masks(problem):
    row = unresolved_row()
    label = selector_label(row)
    if problem == "stale":
        label["id"] += "stale"
    elif problem == "truncated":
        label["finish_reason"] = "length"
    elif problem == "fabricated_quotes":
        label["response"] = '{"status":"found","quotes":["Invented sentence"],"reason":"test"}'
    elif problem == "adapter":
        label["adapter"] = "warm-adapter"
    labels = [label, label] if problem == "duplicate" else [label]
    if problem in ("stale", "duplicate"):
        with pytest.raises(ValueError):
            apply_span_labels([row], labels)
    else:
        apply_span_labels([row], labels)
        assert row["mask_source"] == "disabled"
        assert row["distill_reason"] == "selection_invalid"


def test_model_flag_overrides_an_exact_match():
    row = build_rows(*fixture_rows())[0]
    assert row["rule_match_source"] == "exact_match"
    apply_span_labels([row], [selector_label(row, "ambiguous", [])])
    assert row["mask_source"] == "disabled"
    assert not row["distill_enabled"] and row["answer_spans"] == []


def test_cli_imports_model_results_and_exports_flagged_cases(tmp_path):
    inputs = fixture_rows()
    for i, question in enumerate(inputs[2]):
        question["answer"] = f"Unmatched answer {i}"
    names = ("m1", "m3", "questions")
    for name, rows in zip(names, inputs):
        (tmp_path / f"{name}.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    out = tmp_path / "out"
    script = Path(__file__).resolve().parents[1] / "scripts/data/build_m2.py"
    command = [sys.executable, str(script), "--skip-token-stats", "--out-dir", str(out),
               *[arg for name in names for arg in (f"--{name}", str(tmp_path / f"{name}.jsonl"))]]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert len((out / "m2_span_requests.jsonl").read_text().splitlines()) == 2
    unresolved = build_rows(*inputs)
    labels = [selector_label(unresolved[0]), selector_label(unresolved[1], "incomplete", [])]
    path = tmp_path / "labels.jsonl"
    path.write_text("\n".join(json.dumps(label) for label in labels))
    result = subprocess.run(command + ["--span-labels", str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    stats = json.loads((out / "M2_STATS.json").read_text())
    assert stats["mask_sources"]["pending_verification"] == 1 and stats["distill_disabled"] == 1
    assert stats["pending_span_requests"] == 0
    assert stats["selection_statuses"] == {"found": 1, "incomplete": 1}
    flagged = json.loads((out / "M2_DISABLED.jsonl").read_text())
    assert flagged["distill_reason"] == "selection_incomplete"
    assert flagged["mask_selection"]["reason"] == "Test selection."
    assert (out / "m2_span_requests.jsonl").read_text() == ""
    assert len((out / "m2_verify_requests.jsonl").read_text().splitlines()) == 1
    apply_span_labels(unresolved, labels)
    verify = tmp_path / "verify.jsonl"
    verify.write_text(json.dumps(verifier_label(unresolved[0])) + "\n")
    result = subprocess.run(command + ["--span-labels", str(path), "--verification-labels", str(verify)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    stats = json.loads((out / "M2_STATS.json").read_text())
    assert stats["distill_enabled"] == 1 and stats["pending_verification_requests"] == 0


@pytest.mark.parametrize("status", ["rejected", "invalid"])
def test_verifier_rejection_or_invalid_output_cannot_enable_a_mask(status):
    row = build_rows(*fixture_rows())[0]
    apply_span_labels([row], [selector_label(row)])
    label = verifier_label(row, "rejected")
    if status == "invalid":
        label["response"] = "not json"
    apply_verification_labels([row], [label])
    assert row["distill_reason"] == "verification_" + status
    assert distillation_spans(row) == distillation_spans(row, all_tokens=True) == []


def test_all_token_ablation_uses_identical_verified_eligibility():
    rows = build_rows(*fixture_rows())
    apply_span_labels(rows, [selector_label(r) for r in rows])
    apply_verification_labels(rows, [verifier_label(rows[0]), verifier_label(rows[1], "rejected")])
    assert distillation_spans(rows[0]) == rows[0]["answer_spans"]
    assert distillation_spans(rows[0], all_tokens=True) == [[0, len(rows[0]["y_B"])]]
    assert distillation_spans(rows[1], all_tokens=True) == []


def test_verification_id_binds_to_the_proposed_selection_and_instructions(monkeypatch):
    import build_m2

    row = unresolved_row()
    apply_span_labels([row], [selector_label(row)])
    old_label = verifier_label(row)
    row["mask_selection"]["sentence_ids"] = [1]
    with pytest.raises(ValueError, match="stale"):
        apply_verification_labels([row], [old_label])
    current_label = verifier_label(row)
    monkeypatch.setattr(build_m2, "VERIFIER_INSTRUCTIONS", "Changed verifier instructions")
    with pytest.raises(ValueError, match="stale"):
        apply_verification_labels([row], [current_label])


def test_contradictory_exact_match_can_be_automatically_disabled():
    m1, m3, questions = fixture_rows()
    response = "It is not acting out. The answer is acting out."
    m3[0]["messages"][-1]["content"] = response
    questions[0]["b1_answers"]["neutral"] = response
    row = build_rows(m1, m3, questions)[0]
    assert row["rule_match_source"] == "exact_match"
    assert len(row["rule_answer_spans"]) == 2
    apply_span_labels([row], [selector_label(row, "ambiguous", [])])
    assert row["distill_enabled"] is False and row["answer_spans"] == []
    assert row["messages"] == m1[0]["messages"]
