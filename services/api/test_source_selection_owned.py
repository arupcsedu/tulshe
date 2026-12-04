"""Disposable-PG live-route contracts with synthetic sources/model/scanner.

The normal quote, admission, worker, encrypted checkpoint, publication and
settlement paths run against an owned test schema. The inherited source fixture
never performs network requests; the local model returns synthetic metering and
ID selections. No live-source, CUDA, model-quality or moderation approval follows.
"""
from copy import deepcopy
import hashlib
import json

import pytest

from .test_operations import environment  # Registers the imported fixture's dependency.
from .test_curated_primary_owned import primary_world
from . import billing, crypto, db, jobs, operations, research_reasoning, worker
from services.research import source_selection, web_reasoning
from services.research.engine import ResearchError
from services.workers import sglang_text, text_client


PROMPT = 'How do original solar collectors use energy?'
USAGE = {'input_tokens': 211, 'output_tokens': 17, 'total_tokens': 228, 'authoritative': True}


@pytest.fixture
def selected_world(primary_world, monkeypatch):
    env = primary_world
    monkeypatch.setenv(web_reasoning.FLAG, '1')
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'two-a100')
    # The inherited required-mode scanner returns these same policy/release pins.
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION', 'policy-v1')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE', 'scanner-v1')
    profile_sha = '1' * 64

    def configuration(expected=None):
        assert expected in (None, profile_sha)
        return {'text_profile_sha256': profile_sha}

    # The catalog also exposes the direct text capability. Preserve its real
    # complete shape, while forcing its original discovery to stop before any
    # profile read, credential lookup or HTTP call.
    with monkeypatch.context() as disabled:
        disabled.setenv(sglang_text.ENABLE_FLAG, '0')
        blocked_capability = sglang_text.capability(2)
    assert blocked_capability['id'] == sglang_text.CAPABILITY_ID
    assert blocked_capability['available'] is False

    def capability(retention_days):
        return {**deepcopy(blocked_capability), 'available': True, 'readiness': 'dev_ready',
                'unavailable_code': None, 'unavailable_reason': None,
                'retention_days': retention_days, 'text_profile_sha256': profile_sha}

    monkeypatch.setattr(web_reasoning, 'model_configuration', configuration)
    monkeypatch.setattr(sglang_text, 'capability', capability)
    calls = []
    behavior = {'prose': False}

    def model(prompt, parameters, **kwargs):
        assert parameters == {'max_output_tokens': 1024, 'temperature': 0.0}
        assert kwargs['limits'] == {'input_tokens': 4000, 'output_tokens': 1024}
        assert kwargs['workspace_id'] == 'workspaceA'
        assert kwargs['runtime_profile'] == 'research'
        assert kwargs['request_id'] == kwargs['job_id'] + ':research:synthesis'
        assert kwargs['text_profile_sha256'] == profile_sha
        payload = json.loads(prompt.rsplit('\n', 1)[1])
        assert payload['question'] == PROMPT and payload['evidence']
        assert payload['output_schema'] == source_selection.SCHEMA
        choice = payload['evidence'][0]['claim_id']
        calls.append({'job_id': kwargs['job_id'], 'evidence': deepcopy(payload['evidence'])})
        if behavior['prose']:
            value = {'sections': [{'kind': 'overview', 'paragraphs': [
                {'text': 'Unsupported invented machinery creates unlimited energy.', 'claim_ids': [choice]}]}],
                'open_questions': []}
        else:
            value = {'sections': [{'kind': 'overview', 'claim_ids': [choice]}], 'open_questions': []}
        return {'text': json.dumps(value), 'usage': dict(USAGE)}

    monkeypatch.setattr(text_client, 'generate_text', model)

    def quote():
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn, workspace, {'user_id': 'owner'}, {
                'project_id': 'primary_project', 'capability_id': 'research-primary-reasoned-brief',
                'mode_group': 'research', 'task_type': 'research', 'selection': 'explicit',
                'input': {'prompt': PROMPT}, 'parameters': {'max_searches': 1, 'max_pages': 1}})

    with db.transaction() as conn:
        initial_available = billing.credits(conn, 'workspaceA', 'creator')['available_credits']
    return {**env, 'quote': quote, 'calls': calls, 'behavior': behavior,
            'initial_available': initial_available}


def terminal(env, job, *, charged, state='partial'):
    """Canonical accounting and closed logical allocation; no CUDA claim."""
    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM jobs WHERE id=%s', (job['id'],)).fetchone()
        assert row['state'] == state, row.get('error')
        assert row['charged_credits'] == charged
        assert row['released_credits'] == row['max_credits'] - charged
        assert row['charge_state'] == ('settled' if charged else 'released')
        wallet = billing.credits(conn, 'workspaceA', 'creator')
        assert wallet['held_credits'] == 0
        assert wallet['available_credits'] == env['initial_available'] - charged
        for prefix in ('reserve:', 'settle:'):
            assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',
                                (prefix + job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM fiat_events').fetchone()['n'] == 0
        leases = conn.execute('SELECT * FROM execution_leases WHERE job_id=%s', (job['id'],)).fetchall()
        assert len(leases) == 1
        lease = leases[0]
        assert lease['route'] == web_reasoning.ROUTE and lease['task_queue'] == 'research'
        assert lease['physical_device'] == 0 and lease['gpu_policy_profile'] == 'two-a100'
        assert lease['closed_at'] is not None and lease['effective_end_at'] is not None
        assert lease['close_reason'] == state
        assert conn.execute('SELECT done FROM outbox WHERE job_id=%s', (job['id'],)).fetchone()['done'] is True
        metrics = operations.database_metrics(conn)
        assert all(metrics[key] == 0 for key in ('unbalanced_journals', 'wallet_projection_drift', 'terminal_unsettled'))
        return row


def stage(conn, job):
    rows = conn.execute('SELECT * FROM research_stages WHERE job_id=%s', (job['id'],)).fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row['workspace_id'] == 'workspaceA' and row['stage_id'] == 'synthesis'
    assert row['state'] == 'completed' and row['usage'] == USAGE
    parsed = crypto.open_json(row['result_ciphertext'],
                             context='research-stage:workspaceA:' + job['id'] + ':synthesis')
    assert row['result_ciphertext'] != parsed and 'value' not in row['result_ciphertext']
    return row, parsed


def completed(env):
    quote = env['quote']()
    assert quote['capability_id'] == 'research-primary-reasoned-brief'
    assert quote['route'] == web_reasoning.ROUTE and quote['release_id'] == web_reasoning.RELEASE
    assert quote['research_model_pins']['semantic_policy'] == source_selection.POLICY
    assert quote['research_model_pins']['web_source_pins'] == quote['research_web_pins']
    model_pins = quote['research_model_pins']['language_model']
    for key in ('model_id', 'checkpoint_digest', 'runtime_image_digest',
                'tokenizer_digest', 'template_digest', 'upstream_revision'):
        assert quote[key] == model_pins[key]
    assert quote['max_credits'] == 80 and env['seen'] == [] and env['calls'] == []
    job = env['admit'](quote)
    assert env['admit'](quote)['id'] == job['id']
    assert worker.run_once('research')
    return quote, job, terminal(env, job, charged=80)


def test_primary_selected_quotes_publish_encrypted_stage_and_settle_once(selected_world):
    env = selected_world
    quote, job, row = completed(env)
    result = row['result']
    report = result['report']
    assert report['reasoning']['status'] == 'completed'
    assert report['reasoning']['version'] == source_selection.VERSION
    assert report['qualification']['qualified'] is False and report['qualification']['human_audited'] is False
    assert result['usage'] == {**USAGE, 'scope': 'all_model_stages', 'unknown_stages': []}
    with db.transaction() as conn:
        saved, parsed = stage(conn, job)
        assert parsed == {'ok': True, 'value': report['reasoning']['value']}
        assert saved['pins'] == quote['research_model_pins']
        assert saved['request_hash'] == report['reasoning']['request_sha256']
        research_reasoning.validate_publication(quote, result, conn=conn, job_id=job['id'])
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'",
                            (job['id'],)).fetchone()['n'] == 1
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='terminal'",
                            (job['id'],)).fetchone()['n'] == 1
    offered = {x['claim_id']: x['quote'] for x in env['calls'][0]['evidence']}
    for section in report['reasoning']['value']['sections']:
        for paragraph in section['paragraphs']:
            assert paragraph['text'] == offered[paragraph['claim_ids'][0]]
            assert paragraph['text'] not in json.dumps(saved['result_ciphertext'])
    assert len(env['calls']) == 1
    assert env['admit'](quote)['id'] == job['id']
    assert not worker.run_once('research') and len(env['calls']) == 1
    terminal(env, job, charged=80)


def test_model_prose_is_checkpointed_as_rejected_and_delivers_literal_fallback_once(selected_world):
    env = selected_world
    env['behavior']['prose'] = True
    quote, job, row = completed(env)
    result = row['result']
    report = result['report']
    assert report['reasoning']['status'] == 'rejected'
    assert report['reasoning']['error_code'] == 'MODEL_REASONING_INVALID'
    assert report['qualification']['llm_synthesis'] is False
    assert report['summary'] == '\n\n'.join(claim['text'] for claim in report['claims'])
    assert 'Unsupported invented machinery' not in json.dumps(result)
    assert result['usage'] == {**USAGE, 'scope': 'all_model_stages', 'unknown_stages': []}
    with db.transaction() as conn:
        _, parsed = stage(conn, job)
        assert parsed == {'ok': False, 'error_code': 'MODEL_REASONING_INVALID'}
        research_reasoning.validate_publication(quote, result, conn=conn, job_id=job['id'])
    assert env['admit'](quote)['id'] == job['id']
    assert not worker.run_once('research') and len(env['calls']) == 1
    terminal(env, job, charged=80)


@pytest.mark.parametrize('fault', ['paragraph', 'binding'])
def test_publication_rejects_rehashed_tampering_against_real_scoped_checkpoint(selected_world, fault):
    env = selected_world
    quote, job, row = completed(env)
    original = deepcopy(row['result'])
    changed = deepcopy(original)
    reasoning = changed['report']['reasoning']
    forged = 'Unsupported invented machinery creates unlimited energy.'
    reasoning['value']['sections'][0]['paragraphs'][0]['text'] = forged
    if fault == 'binding':
        ident = reasoning['value']['sections'][0]['paragraphs'][0]['claim_ids'][0]
        binding = next(x for x in reasoning['source_quotation_bindings'] if x['claim_id'] == ident)
        binding.update(text=forged, sha256=hashlib.sha256(forged.encode()).hexdigest())
    reasoning['model_result_sha256'] = web_reasoning.digest(reasoning['value'])
    changed['report']['summary'] = web_reasoning.interpreted_summary(reasoning['value'], pins=quote['research_model_pins'])
    with db.transaction() as conn:
        _, parsed = stage(conn, job)
        assert parsed['value'] == original['report']['reasoning']['value']
        research_reasoning.validate_publication(quote, original, conn=conn, job_id=job['id'])
        with pytest.raises(ResearchError):
            research_reasoning.validate_publication(quote, changed, conn=conn, job_id=job['id'])
    assert terminal(env, job, charged=80)['result'] == original
    assert not worker.run_once('research') and len(env['calls']) == 1


def test_source_policy_withdrawal_before_dispatch_refunds_without_capture_or_model(selected_world):
    env = selected_world
    quote = env['quote']()
    job = env['admit'](quote)
    withdrawn = deepcopy(env['raw'])
    withdrawn['version'] = 'withdrawn-source-selection-fixture'
    env['file'].write_text(json.dumps(withdrawn))
    assert worker.run_once('research')
    row = terminal(env, job, charged=0, state='failed')
    assert row['result'] is None and env['seen'] == [] and env['calls'] == []
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM research_stages WHERE job_id=%s',
                            (job['id'],)).fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM research_tool_budgets WHERE job_id=%s',
                            (job['id'],)).fetchone()['n'] == 0
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'",
                            (job['id'],)).fetchone()['n'] == 0
    assert not worker.run_once('research')
