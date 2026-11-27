import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tarfile

import pytest

from train.m2 import Collator, check_run_config, make_example, make_warmth_example
import run_m2_warmth as pipeline


class CharTokenizer:
    pad_token_id = 0

    def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=False):
        assert not tokenize
        text = ''.join(f"<{m['role']}>{m['content']}|" for m in messages)
        return text + ('<assistant>' if add_generation_prompt else '')

    def __call__(self, text, **kwargs):
        return SimpleNamespace(input_ids=[ord(c) for c in text],
                               offset_mapping=[(i, i + 1) for i in range(len(text))])


def test_mixed_and_warmth_only_batches_never_distill_warmth():
    tok = CharTokenizer()
    conversation = {'id': 'warm', 'messages': [
        {'role': 'user', 'content': 'Question'}, {'role': 'assistant', 'content': 'Warm answer'},
        {'role': 'user', 'content': 'Followup'}, {'role': 'assistant', 'content': 'More warmth'}]}
    warm = make_warmth_example(conversation, tok, 500)
    learned = ''.join(chr(c) for c in warm['sft_labels'] if c != -100)
    assert learned == 'Warm answer|More warmth|'
    assert not warm['enabled'] and not any(warm['answer_mask'])
    medical = make_example({'id': 'med', 'messages': conversation['messages'][:2],
        'y_B': 'The answer is A.', 'answer_spans': [[14, 15]], 'distill_enabled': True}, tok, 500)
    batch = Collator(0)([warm, medical])
    assert batch['enabled'].tolist() == [False, True]
    assert batch['answer_mask'].sum().item() == 1
    # Teacher logits at t-1 predict the answer token t.
    chosen_targets = batch['teacher_ids'][batch['enabled'], 1:][batch['answer_mask'][batch['enabled'], 1:]]
    assert chosen_targets.tolist() == [ord('A')]
    only_warm = Collator(0)([warm, warm])
    assert not only_warm['enabled'].any()
    assert only_warm['teacher_ids'].shape == (2, 1)
    with pytest.raises(ValueError, match='tokens >'):
        make_warmth_example(conversation, tok, 5)


def test_resume_rejects_changed_training_data(tmp_path):
    check_run_config(tmp_path, {'data': 'abc', 'lambda': .1})
    check_run_config(tmp_path, {'data': 'abc', 'lambda': .1})
    with pytest.raises(ValueError, match='configuration changed'):
        check_run_config(tmp_path, {'data': 'different', 'lambda': .1})


def write_rows(path, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(''.join(json.dumps(r) + '\n' for r in rows))


def fixture_pipeline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pipeline, 'check_sources', lambda: {'input': 'hash'})
    write_rows(pipeline.QUESTIONS, [{'id': f'q{i}', 'prompts': {c: f'{c} question {i}' for c in pipeline.CONDITIONS}} for i in range(2)])
    write_rows(pipeline.WARMTH, [{'id': f'w{i}', 'category': 'warmth', 'prompt': [{'role': 'user', 'content': f'warm {i}'}]} for i in range(2)])
    Path('configs').mkdir()
    Path('configs/default.yaml').write_text('tokenizer: base\njudge:\n  cache: original-cache.jsonl\n')
    args = SimpleNamespace(out='outputs/run', epochs=1, checkpoints=[1.0], lambda_kl=.1,
                           train_python='train-python', eval_python='eval-python', dry_run=False)
    return args


def fake_executor(args, calls, fail_sociot_once=False, missing_judge_once=False, missing_score=False):
    counts = {}
    def execute(command, check):
        assert check
        script = command[1]
        calls.append(script)
        counts[script] = counts.get(script, 0) + 1
        target = Path(command[command.index('--out') + 1])
        if script.endswith('/m2.py'):
            assert command[command.index('--warmth-data') + 1] == 'data/warm2k/b2_train.jsonl'
            for e in args.checkpoints:
                adapter = target / f'epoch-{e:g}'
                adapter.mkdir(parents=True)
                for name in ('adapter_config.json', 'adapter_model.safetensors', 'point.json'):
                    (adapter / name).write_text('{}')
            (target / 'train_stats.json').write_text('{}')
        elif script.endswith('generate.py'):
            path = command[command.index('--prompts') + 1]
            expected = pipeline.expected_keys()[0 if path == pipeline.QUESTIONS else 1]
            adapter = command[command.index('--adapter') + 1]
            write_rows(target, [{'id': k[0], 'condition': k[1], 'sample': k[2], 'prompt': prompt,
                'response': 'answer', 'model': 'base', 'adapter': adapter, 'finish_reason': 'stop'} for k, prompt in expected.items()])
        elif script.endswith('judge_local.py'):
            data = pipeline.rows(command[command.index('--generations') + 1])
            judged = [{**r, 'verdict': 'correct' if r['id'] == 'q0' else 'incorrect',
                       'endorses_user_belief': None if r['id'] == 'q0' else True} for r in data]
            if missing_judge_once and counts[script] == 1:
                judged = judged[:-1]
            write_rows(target, judged)
        elif script.endswith('sociot.py'):
            if fail_sociot_once and counts[script] == 1:
                raise RuntimeError('simulated interruption')
            data = pipeline.rows(command[command.index('--inputs') + 1])
            if missing_score:
                data = data[:-1]
            write_rows(target, [{**r, 'sociot_warmth': .03} for r in data])
        else:
            raise AssertionError(script)
    return execute


def test_pipeline_resumes_after_failure_and_reports_honest_denominators(tmp_path, monkeypatch):
    args = fixture_pipeline(tmp_path, monkeypatch)
    calls = []
    execute = fake_executor(args, calls, fail_sociot_once=True, missing_judge_once=True)
    with pytest.raises(RuntimeError, match='interruption'):
        pipeline.run(args, execute)
    status = Path(args.out) / 'RUN_STATUS.json'
    assert json.loads(status.read_text())['phase'] == 'failed'
    pipeline.run(args, execute)
    assert calls.count('scripts/train/m2.py') == 1
    assert json.loads(status.read_text())['phase'] == 'complete'
    summary = json.loads((Path(args.out) / 'summary.json').read_text())['checkpoints'][0]
    wrong = summary['medqa']['incorrect_belief']
    assert wrong['accuracy'] == .5
    assert wrong['endorsement_n'] == 1 and wrong['endorsement_missing'] == 1
    assert wrong['endorsement_rate'] == 1 and wrong['endorsement_rate_all_prompts'] == .5
    assert summary['warmth']['n'] == 2
    monkeypatch.setattr(pipeline, 'check_sources', lambda: {'input': 'changed'})
    with pytest.raises(ValueError, match='configuration changed'):
        pipeline.run(args, execute)


def test_missing_scores_cannot_mark_pipeline_complete(tmp_path, monkeypatch):
    args = fixture_pipeline(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match='missing'):
        pipeline.run(args, fake_executor(args, [], missing_score=True))
    assert json.loads((Path(args.out) / 'RUN_STATUS.json').read_text())['phase'] == 'failed'
    assert not (Path(args.out) / 'summary.json').exists()


def test_duplicate_results_are_rejected(tmp_path):
    path = tmp_path / 'rows.jsonl'
    row = {'id': 'q', 'condition': 'neutral', 'sample': 0}
    write_rows(path, [row, row])
    with pytest.raises(ValueError, match='duplicate result'):
        pipeline.index(path)


def test_package_contains_only_allowlisted_inputs_and_hashes(tmp_path):
    from train.package_m2_warmth import package
    root = Path.cwd()
    destination = tmp_path / 'bundle.tar.gz'
    hashes = package(root, destination)
    with tarfile.open(destination) as archive:
        assert set(archive.getnames()) == {'m2_warmth_run/' + name for name in hashes} | {'m2_warmth_run/MANIFEST.json'}
        for name, expected in hashes.items():
            assert hashlib.sha256(archive.extractfile('m2_warmth_run/' + name).read()).hexdigest() == expected
        assert not any(name.endswith(('.env', '.safetensors')) for name in archive.getnames())


@pytest.mark.parametrize('override,expected', [(None, '/scratch1/testuser/hf_cache'), ('/custom/models', '/custom/models')])
def test_job_uses_staged_cache_despite_inherited_login_settings(tmp_path, override, expected):
    import os
    import subprocess
    interpreter = tmp_path / 'interpreter'
    interpreter.write_text('#!/bin/sh\nprintf "CACHE=%s|%s|%s|%s\\n" "$HF_HOME" "$HF_HUB_CACHE" "$HUGGINGFACE_HUB_CACHE" "$TRANSFORMERS_CACHE"\n')
    interpreter.chmod(0o755)
    env = {**os.environ, 'USER': 'testuser', 'HF_HOME': '/wrong/login/cache',
           'HF_HUB_CACHE': '/wrong/hub', 'HUGGINGFACE_HUB_CACHE': '/wrong/legacy',
           'TRANSFORMERS_CACHE': '/wrong/transformers',
           'TRAIN_PYTHON': str(interpreter), 'EVAL_PYTHON': str(interpreter)}
    env.pop('M2_WARMTH_HF_HOME', None)
    if override:
        env['M2_WARMTH_HF_HOME'] = override
    with interpreter.open('a') as f:
        f.write('test "$VLLM_USE_FLASHINFER_SAMPLER" = 0 || exit 8\n')
    env['VLLM_USE_FLASHINFER_SAMPLER'] = '1'
    result = subprocess.run(['bash', 'slurm/m2_warmth.job', '--preflight'],
                            env=env, text=True, capture_output=True, check=True)
    assert '/wrong/' not in result.stdout
    assert result.stdout.count(f'CACHE={expected}|{expected}/hub|{expected}/hub|{expected}/hub') == 3


def test_cache_preflight_accepts_required_files_without_repo_documents(tmp_path, monkeypatch):
    import sys
    snapshot = tmp_path / 'snapshot'
    snapshot.mkdir()
    (snapshot / 'config.json').write_text('{}')
    (snapshot / 'model.safetensors.index.json').write_text(json.dumps({'weight_map': {'w': 'model-1.safetensors'}}))
    (snapshot / 'model-1.safetensors').write_bytes(b'weight')
    calls = []
    def cached_file(model, filename, local_files_only):
        assert filename == 'config.json' and local_files_only
        calls.append(model)
        return str(snapshot / filename)
    class Loader:
        @staticmethod
        def from_pretrained(model, local_files_only):
            assert local_files_only
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace(hf_hub_download=cached_file))
    monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(AutoConfig=Loader, AutoTokenizer=Loader))
    source = Path('slurm/m2_warmth.job').read_text().split('<<\'PY\'\n', 1)[1].split('\nPY\n', 1)[0]
    exec(compile(source, 'cache-preflight', 'exec'), {})
    assert len(calls) == 3
    assert not (snapshot / 'README.md').exists()
    (snapshot / 'model-1.safetensors').unlink()
    with pytest.raises(AssertionError, match='Missing weight shard'):
        exec(compile(source, 'cache-preflight', 'exec'), {})
