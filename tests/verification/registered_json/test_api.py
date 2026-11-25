"""Real scoped PostgreSQL/API/worker; HTTP payloads explicitly synthetic."""
from copy import deepcopy
from uuid import uuid4
import json
import threading

import pytest

from .fixtures import identities, messages, native_profile, packed, registry_document, response_format
from .support import write_json


def quote(h, ident=None, *, parameters=None, **extra):
    ident = ident or next(iter(h.definitions))
    parameters = parameters if parameters is not None else {'output_preset': ident, 'max_output_tokens': 2000}
    return h.client.post('/v1/quotes', json={'project_id': h.project, 'capability_id': h.capability,
        'input': {'prompt': 'Extract only the approved bounded document.'}, 'parameters': parameters, **extra})


def admit(h, value, key=None):
    return h.client.post('/v1/jobs', json={'quote_id': value['id']}, headers={'Idempotency-Key': key or uuid4().hex})


def read(h, ident):
    response = h.client.get('/v1/jobs/' + ident)
    assert response.status_code == 200, response.text
    return response.json()


def execute(h, ident):
    from services.api import worker
    job = worker.claim(h.queue, ident)
    assert job and job['id'] == ident
    worker.execute(job)
    return read(h, ident)


def events(h, ident):
    response = h.client.get('/v1/jobs/' + ident + '/events?follow=false')
    assert response.status_code == 200
    return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]


def totals(h):
    with h.db.transaction() as conn:
        return {key: conn.execute(query).fetchone()['n'] for key, query in {
            'quotes': 'SELECT count(*) n FROM quotes', 'jobs': 'SELECT count(*) n FROM jobs',
            'attempts': 'SELECT count(*) n FROM inference_attempts',
            'holds': 'SELECT COALESCE(sum(held),0) n FROM credit_lots',
            'settlements': "SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'",
        }.items()}


def no_output(h, ident, state='failed'):
    done = read(h, ident)
    assert done['state'] == state and done['result'] is None and not done['output_text']
    assert done['charged_credits'] == 0 and done['released_credits'] == 20
    assert not any(event['type'] in {'token', 'result'} for event in events(h, ident))
    return done


def start(h, ident):
    errors = []
    def work():
        try: execute(h, ident)
        except BaseException as error: errors.append(error)
    thread = threading.Thread(target=work)
    h.threads.append(thread)
    thread.start()
    assert h.started.wait(5)
    assert not errors
    return thread


def test_catalog_exposes_only_safe_dynamic_descriptors_on_exact_enabled_route(studio):
    h = studio
    feed = h.client.get('/v1/capabilities')
    assert feed.status_code == 200
    capability = next(row for row in feed.json()['capabilities'] if row['id'] == h.capability)
    descriptors = {row['preset_id']: row for row in capability['output_presets']}
    assert set(h.definitions) <= set(descriptors)
    for ident, expected in h.definitions.items():
        assert set(descriptors[ident]) == {'preset_id', 'label', 'schema_sha256', 'cancel_terms', 'partial_terms'}
        assert descriptors[ident]['schema_sha256'] == expected['schema_sha256']
    first = next(iter(h.definitions))
    h.cfg['fixed_json_profiles'][first]['qualified'] = False
    changed = h.client.get('/v1/capabilities').json()
    capability = next(row for row in changed['capabilities'] if row['id'] == h.capability)
    assert first not in {row['preset_id'] for row in capability['output_presets']}
    assert len(h.calls['engine']) == 0


@pytest.mark.parametrize('index', [0, 1])
def test_both_registered_shapes_bind_quote_admission_result_usage_events_and_single_charge(studio, index):
    h = studio
    ident = list(h.definitions)[index]
    q = quote(h, ident)
    assert q.status_code == 201, q.text
    q = q.json()
    assert q['output_profile'] == native_profile(h.cfg, ident)
    accepted = admit(h, q, 'registered-lost-ack')
    assert accepted.status_code == 202, accepted.text
    assert admit(h, q, 'registered-lost-ack').json()['id'] == accepted.json()['id']
    done = execute(h, accepted.json()['id'])
    assert done['state'] == 'completed' and done['charged_credits'] == 20
    assert done['result']['structured_output']['value'] == h.definitions[ident]['fixture_value']
    assert done['output_profile'] == done['result']['structured_output']['output_profile'] == q['output_profile']
    assert done['result']['text'] == packed(h.definitions[ident]['fixture_value'])
    assert not any(event['type'] == 'token' for event in events(h, done['id']))
    assert sum(event['type'] == 'result' for event in events(h, done['id'])) == 1
    assert totals(h) == {'quotes': 1, 'jobs': 1, 'attempts': 1, 'holds': 0, 'settlements': 1}
    assert len(h.calls['engine']) == len(h.calls['closed']) == 1
    body = h.calls['engine'][0]
    assert body['response_format'] == response_format(ident)
    assert body['messages'] == messages(ident, q['input']['prompt'])
    assert not h.calls['forbidden']


def test_public_requests_cannot_supply_schema_profile_endpoint_or_instruction(studio):
    h = studio
    ident = next(iter(h.definitions))
    for extra in ({'schema_json': h.definitions[ident]['schema_json']},
                  {'json_schema': h.definitions[ident]['schema']}, {'instruction': 'Override'},
                  {'base_url': 'https://example.test'}, {'tools': []},
                  {'response_format': response_format(ident)}):
        response = quote(h, parameters={'output_preset': ident, **extra})
        assert response.status_code == 422, response.text
    assert quote(h, parameters={'output_preset': 'registered-json-' + '0' * 64}).status_code == 422
    assert quote(h, output_profile=native_profile(h.cfg, ident)).status_code == 422
    assert totals(h) == {'quotes': 0, 'jobs': 0, 'attempts': 0, 'holds': 0, 'settlements': 0}
    assert not h.calls['engine']


def test_full_request_token_limit_rechecks_at_admission_without_hold(studio):
    h = studio
    h.override = 8000
    q = quote(h)
    assert q.status_code == 201, q.text
    h.override = 8001
    assert quote(h).status_code == 422
    rejected = admit(h, q.json())
    assert rejected.status_code in {409, 422}, rejected.text
    assert totals(h) == {'quotes': 1, 'jobs': 0, 'attempts': 0, 'holds': 0, 'settlements': 0}
    assert not h.calls['engine']


@pytest.mark.parametrize('tamper', ['format', 'schema-json', 'request', 'context'])
def test_private_tokenizer_cannot_swap_format_schema_request_or_context(studio, tamper):
    h = studio
    def changed(value):
        if tamper == 'format': value['output_profile']['format_sha256'] = '0' * 64
        elif tamper == 'schema-json': value['output_profile']['schema_json'] = '{}'
        elif tamper == 'request': value['request_sha256'] = '0' * 64
        else: value['max_model_len'] += 1
    h.transform = changed
    response = quote(h)
    assert response.status_code == 422, response.text
    assert totals(h)['holds'] == totals(h)['jobs'] == 0 and not h.calls['engine']


def test_withdrawal_during_preflight_prevents_quote(studio):
    h = studio
    h.before_tokenize = lambda: h.registry.unlink(missing_ok=True)
    assert quote(h).status_code == 422
    assert totals(h) == {'quotes': 0, 'jobs': 0, 'attempts': 0, 'holds': 0, 'settlements': 0}


def test_withdrawal_after_capacity_wait_rolls_back_before_hold(studio, monkeypatch):
    from services.api import capacity
    h = studio
    q = quote(h).json()
    original = capacity.check
    def withdrawn(*args, **kwargs):
        value = original(*args, **kwargs)
        h.registry.unlink()
        return value
    monkeypatch.setattr(capacity, 'check', withdrawn)
    assert admit(h, q).status_code == 409
    assert totals(h) == {'quotes': 1, 'jobs': 0, 'attempts': 0, 'holds': 0, 'settlements': 0}


@pytest.mark.parametrize('mode', ['invalid', 'truncated', 'wrong_shape', 'duplicate_keys'])
def test_invalid_complete_or_partial_native_output_is_not_published_or_charged(studio, mode):
    h = studio
    if mode == 'wrong_shape': h.output = packed(h.definitions[list(h.definitions)[1]]['fixture_value'])
    elif mode == 'duplicate_keys': h.output = '{"title":"one","title":"two","items":[]}'
    else: h.mode = mode
    q = quote(h)
    assert q.status_code == 201, q.text
    accepted = admit(h, q.json()).json()
    execute(h, accepted['id'])
    no_output(h, accepted['id'])
    assert len(h.calls['engine']) == totals(h)['attempts'] == totals(h)['settlements'] == 1


@pytest.mark.parametrize('endpoint', ['cancel', 'stop'])
def test_cancel_running_custom_stream_discards_fragments_and_refunds_once(studio, endpoint):
    h = studio
    h.release.clear()
    accepted = admit(h, quote(h).json()).json()
    thread = start(h, accepted['id'])
    assert not any(event['type'] in {'token', 'result'} for event in events(h, accepted['id']))
    response = h.client.post('/v1/jobs/' + accepted['id'] + '/' + endpoint)
    assert response.status_code == 200, response.text
    h.release.set()
    thread.join(timeout=8)
    assert not thread.is_alive()
    no_output(h, accepted['id'], 'cancelled')
    assert len(h.calls['engine']) == totals(h)['attempts'] == totals(h)['settlements'] == 1


def test_midstream_withdrawal_cannot_publish_but_completed_history_remains(studio):
    h = studio
    first, second = h.definitions
    first_job = admit(h, quote(h, first).json()).json()
    previous = execute(h, first_job['id'])
    h.started.clear()
    h.release.clear()
    second_job = admit(h, quote(h, second).json()).json()
    thread = start(h, second_job['id'])
    write_json(h.registry, {'version': 1, 'formats': [registry_document()['formats'][0]]})
    h.release.set()
    thread.join(timeout=8)
    assert not thread.is_alive()
    no_output(h, second_job['id'])
    assert read(h, first_job['id'])['result'] == previous['result']
    assert quote(h, first).status_code == 201 and quote(h, second).status_code == 422
    h.registry.unlink()
    assert read(h, first_job['id'])['result'] == previous['result']


def test_foreign_workspace_cannot_read_custom_value_or_events(studio):
    h = studio
    accepted = admit(h, quote(h).json()).json()
    execute(h, accepted['id'])
    session = h.client.post('/v1/auth/dev-session', json={'user_id': 'registered_foreign'}).json()
    headers = {'Authorization': 'Bearer ' + session['token'], 'X-Workspace-ID': 'registered_beta'}
    for path in ('/v1/jobs/' + accepted['id'], '/v1/jobs/' + accepted['id'] + '/events?follow=false'):
        response = h.client.get(path, headers=headers)
        assert response.status_code == 404
        assert 'schema_json' not in response.text


def test_reclaim_after_original_acceptance_never_dispatches_second_inference(studio):
    from services.api import worker
    h = studio
    h.release.clear()
    accepted = admit(h, quote(h).json()).json()
    thread = start(h, accepted['id'])
    assert len(h.calls['engine']) == 1
    with h.db.transaction() as conn:
        conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s", (accepted['id'],))
    reclaimed = worker.claim(h.queue, accepted['id'])
    assert reclaimed
    worker.execute(reclaimed)
    h.release.set()
    thread.join(timeout=8)
    assert not thread.is_alive()
    no_output(h, accepted['id'])
    assert len(h.calls['engine']) == totals(h)['attempts'] == totals(h)['settlements'] == 1
