"""Fixed JSON through disposable PostgreSQL/API; no models or GPU transport."""
from copy import deepcopy
import json

import httpx
import pytest

from . import catalog, config, fixed_json, jobs, safety, worker
from .db import digest, transaction, uid
from .test_publication_safety import actor
from services.workers import fixed_json as protocol, text_registry, text_client
from services.workers.test_fixed_json import native_fixture


@pytest.fixture
def studio(actor, monkeypatch):
    client, _login, workspace = actor
    monkeypatch.setattr(config, 'PROFILE', 'cpu-dev')
    monkeypatch.setenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED', '1')
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-json-policy')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-scanner')
    monkeypatch.setattr(text_registry, 'status', lambda: {})
    monkeypatch.setattr(safety, 'scan', lambda *_a, **_k:
                        safety.Decision('allow', 'allowed', 'synthetic-json-policy', 'synthetic-scanner', True))
    project = client.post('/v1/projects', json={'name': 'Synthetic fixed JSON'}).json()
    def quote(parameters=None, capability='text-standard', prompt='Original public fixture question.'):
        return client.post('/v1/quotes', json={'project_id': project['id'], 'capability_id': capability,
            'input': {'prompt': prompt}, 'parameters': parameters if parameters is not None else {
                'output_preset': protocol.PRESET_ID, 'max_output_tokens': 512}})
    def admit(q, key=None):
        return client.post('/v1/jobs', json={'quote_id': q['id']},
                           headers={'Idempotency-Key': key or uid('fixed_json_key')})
    return client, workspace, quote, admit


def accepted(studio):
    _client, _workspace, quote, admit = studio
    response = quote(); assert response.status_code == 201, response.text
    q = response.json(); response = admit(q); assert response.status_code == 202, response.text
    job = response.json(); claimed = worker.claim(job_id=job['id']); assert claimed is not None
    return q, job, claimed


def assert_no_publication(studio, ident, *, state='failed', attempts=1):
    client, workspace, _quote, _admit = studio
    value = client.get('/v1/jobs/' + ident).json()
    assert value['state'] == state and value['result'] is None and value['output_text'] == ''
    assert value['charged_credits'] == 0 and value['released_credits'] == 20
    with transaction() as conn:
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type IN ('token','result')", (ident,)).fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (ident,)).fetchone()['n'] == attempts
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s', ('settle:' + ident,)).fetchone()['n'] == 1
    return value


def test_fixture_descriptor_requires_explicit_opt_in_and_plain_quotes_omit_binding(studio, monkeypatch):
    client, _workspace, quote, _admit = studio
    caps = client.get('/v1/capabilities').json()['capabilities']
    fixture = next(cap for cap in caps if cap['id'] == 'text-standard')
    assert fixture['output_presets'] == [protocol.preset_descriptor(preset_id=ident, synthetic=True)
                                         for ident in ('answer-json-v1', 'outline-json-v1')]
    assert fixture['outputs'] == ['text', 'json']
    assert 'default' not in fixture['parameters']['output_preset']
    plain = quote({}); assert plain.status_code == 201
    assert 'output_profile' not in plain.json()
    monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED')
    fixture = next(cap for cap in client.get('/v1/capabilities').json()['capabilities'] if cap['id'] == 'text-standard')
    assert 'output_presets' not in fixture and 'output_preset' not in fixture['parameters']
    assert fixture['outputs'] == ['text']
    assert quote().status_code == 422


def test_json_profile_and_terms_are_frozen_into_quote_job_and_attempt(studio):
    client, workspace, _quote, admit = studio
    q, job, claimed = accepted(studio)
    profile = protocol.fixture_output_profile()
    assert q['output_profile'] == job['output_profile'] == profile
    assert q['cancel_terms'] == protocol.CANCEL_TERMS and q['partial_terms'] == protocol.PARTIAL_TERMS
    worker.execute(claimed)
    result = client.get('/v1/jobs/' + job['id']).json()
    value = {'answer': 'Synthetic fixed JSON fixture answer.'}
    assert result['state'] == 'completed' and result['charged_credits'] == 20
    assert result['result']['structured_output'] == {'value': value, 'output_profile': profile}
    assert result['output_text'] == result['result']['text'] == protocol.canonical_text(value)
    assert result['result']['provenance']['synthetic'] is True
    with transaction() as conn:
        attempt = conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()
        assert attempt['request_hash'] == digest({'input_digest': claimed['payload']['input_digest'], 'output_profile': profile})
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='token'", (job['id'],)).fetchone()['n'] == 0
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'", (job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0
    # Replaying worker delivery cannot infer or settle again.
    worker.execute(claimed)
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s', ('settle:' + job['id'],)).fetchone()['n'] == 1


@pytest.mark.parametrize('parameters', [
    {'output_preset': 'caller-schema'}, {'output_preset': None}, {'output_preset': True},
    {'output_preset': protocol.PRESET_ID, 'tools': []},
    {'output_preset': protocol.PRESET_ID, 'response_format': {'type': 'json_schema'}},
    {'output_preset': protocol.PRESET_ID, 'output_profile': protocol.fixture_output_profile()},
    {'output_preset': protocol.PRESET_ID, 'reasoning': True},
])
def test_unknown_schema_tool_reasoning_or_profile_authority_rejects_before_holds(studio, parameters):
    _client, workspace, quote, _admit = studio
    assert quote(parameters).status_code == 422
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


def test_schema_message_overhead_is_checked_before_a_quote_or_hold(studio):
    _client, workspace, quote, _admit = studio
    overhead = len(json.dumps(protocol.messages('x'), ensure_ascii=False, separators=(',', ':')).encode()) - 1
    prompt = 'x' * (8000 - overhead + 1)
    assert len(prompt) < 8000 - 128
    response = quote(prompt=prompt); assert response.status_code == 422, response.text
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('phase', ['quote', 'admission', 'attempt'])
def test_withdrawal_at_each_boundary_rejects_without_an_inference(studio, monkeypatch, phase):
    client, _workspace, quote, admit = studio
    if phase == 'quote':
        original = fixed_json.preflight
        def withdraw(*args, **kwargs):
            value = original(*args, **kwargs); monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED'); return value
        monkeypatch.setattr(fixed_json, 'preflight', withdraw)
        assert quote().status_code == 422
        return
    q = quote().json()
    if phase == 'admission':
        monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED')
        assert admit(q).status_code == 409
        with transaction() as conn:assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        return
    job = admit(q).json(); claimed = worker.claim(job_id=job['id'])
    monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED')
    worker.execute(claimed)
    assert_no_publication(studio, job['id'], attempts=0)


@pytest.mark.parametrize('invalid', ['extra', 'wrong_type', 'overlong', 'unicode', 'raw_text', 'profile', 'truncated'])
def test_invalid_or_incomplete_json_never_publishes_partial_or_charges(studio, monkeypatch, invalid):
    q, job, claimed = accepted(studio)
    valid = fixed_json.fixture_result(q)
    def generate(_accepted):
        worker._token(job['id'], '{"answer":', claimed) # An unexpected producer fragment remains buffered.
        if invalid == 'truncated':raise protocol.FixedJSONError('STRUCTURED_INCOMPLETE')
        value = deepcopy(valid)
        if invalid == 'extra':value['structured_output']['value']['unexpected'] = 'not allowed'
        elif invalid == 'wrong_type':value['structured_output']['value']['answer'] = 7
        elif invalid == 'overlong':value['structured_output']['value']['answer'] = 'x' * 4097
        elif invalid == 'unicode':value['structured_output']['value']['answer'] = '\ud800'
        elif invalid == 'raw_text':value['text'] = '{"answer":'
        else:value['structured_output']['output_profile']['synthetic'] = False
        return value
    monkeypatch.setattr(fixed_json, 'fixture_result', generate)
    worker.execute(claimed)
    assert_no_publication(studio, job['id'])


@pytest.mark.parametrize('stage', ['safety', 'result_event'])
def test_withdrawal_during_publication_rolls_back_result_events_and_releases(studio, monkeypatch, stage):
    _q, job, claimed = accepted(studio)
    if stage == 'safety':
        def scan(*_args, phase, **_kwargs):
            if phase == 'output':monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED')
            return safety.Decision('allow', 'allowed', 'synthetic-policy', 'synthetic-scanner', True)
        monkeypatch.setattr(safety, 'scan', scan)
    else:
        original = jobs.emit
        def emit(conn, ident, event, data):
            if event == 'result':monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED')
            return original(conn, ident, event, data)
        monkeypatch.setattr(jobs, 'emit', emit)
    worker.execute(claimed)
    assert_no_publication(studio, job['id'])


@pytest.mark.parametrize('endpoint', ['cancel', 'stop'])
def test_cancel_and_legacy_stop_discard_every_json_fragment_and_settle_once(studio, endpoint):
    client, _workspace, _quote, _admit = studio
    _q, job, claimed = accepted(studio)
    with transaction() as conn:conn.execute('UPDATE jobs SET output_text=%s WHERE id=%s', ('{"answer":', job['id']))
    response = client.post('/v1/jobs/' + job['id'] + '/' + endpoint)
    assert response.status_code == 200, response.text
    worker.execute(claimed)
    assert_no_publication(studio, job['id'], state='cancelled', attempts=0)


def test_profile_changed_after_quote_cannot_create_a_new_hold(studio, monkeypatch):
    _client, workspace, quote, admit = studio
    q = quote().json(); original = protocol.fixture_output_profile
    def changed():
        value = original(); value['tokenizer_evidence_sha256'] = 'f' * 64; return value
    monkeypatch.setattr(protocol, 'fixture_output_profile', changed)
    assert admit(q).status_code == 409
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


def test_non_cpu_profile_never_exposes_the_synthetic_json_preset(studio, monkeypatch):
    client, _workspace, quote, _admit = studio
    monkeypatch.setattr(config, 'PROFILE', 'gpu-staging')
    assert not fixed_json.fixture_enabled()
    fixture = next(cap for cap in catalog.capabilities('creator')['capabilities'] if cap['id'] == 'text-standard')
    assert 'output_presets' not in fixture
    # Non-development identity policy may reject the dev session first.
    assert quote().status_code in {403, 422}


@pytest.fixture
def native_studio(studio, monkeypatch):
    """In-memory qualification and fake transports; never operator evidence."""
    cfg = native_fixture()
    base = deepcopy(catalog.capabilities('creator')['capabilities'][0])
    base.update(id='text-qwen35-9b', model_id=cfg['model_id'], release_id=cfg['release_id'],
                route='native-vllm-text', environment_profile='gpu-staging',
                checkpoint_digest=cfg['checkpoint_digest'], runtime_image_digest=cfg['image_digest'],
                tokenizer_digest=cfg['tokenizer_digest'], template_digest=cfg['template_digest'],
                upstream_revision=cfg['upstream_revision'])
    observed = {'preflight': [], 'generate': [], 'limits': [],
                'real_preflight': text_client.preflight_fixed_json}
    monkeypatch.setenv('TULSHE_TEXT_ENABLED', '1')
    monkeypatch.setattr(text_registry, 'configuration', lambda profile='interactive': deepcopy(cfg))
    monkeypatch.setattr(jobs, 'capabilities', lambda *_a, **_k: {
        'capabilities': [fixed_json.decorate(base)]})
    def preflight(prompt, parameters, *, workspace_id, output_profile, runtime_profile, limits):
        assert runtime_profile == 'interactive'
        protocol.assert_output_profile(cfg, output_profile)
        observed['preflight'].append(deepcopy(output_profile))
        observed['limits'].append(deepcopy(limits))
        return {'input_tokens': 128, 'output_tokens': parameters.get('max_output_tokens', 512),
                'context_window': cfg['context_window'], 'request_sha256': 'a' * 64,
                'output_profile': deepcopy(output_profile)}
    monkeypatch.setattr(text_client, 'preflight_fixed_json', preflight)
    def generate(_prompt, _parameters, **kwargs):
        observed['generate'].append(kwargs['output_profile'])
        protocol.assert_output_profile(cfg, kwargs['output_profile'])
        # An unexpected fragment still cannot leave the JSON publication fence.
        kwargs['on_token']('{"answer":')
        value = {'answer': 'An original synthetic native-transport answer.'}
        return {'text': protocol.canonical_text(value), 'structured_output': {
                    'value': value, 'output_profile': deepcopy(kwargs['output_profile'])},
                'usage': {'input_tokens': 128, 'output_tokens': 16, 'total_tokens': 144,
                          'authoritative': True}}
    monkeypatch.setattr(text_client, 'generate_text', generate)
    client, workspace, old_quote, admit = studio
    def quote(parameters=None, **kwargs):
        return old_quote(parameters, capability=base['id'], **kwargs)
    return (client, workspace, quote, admit), cfg, base, observed


def test_native_api_uses_fresh_qualified_profile_full_preflight_and_one_attempt(native_studio):
    studio, cfg, _cap, observed = native_studio
    client, workspace, _quote, _admit = studio
    q, job, claimed = accepted(studio)
    assert q['output_profile'] == protocol.native_output_profile(cfg)
    assert q['output_profile']['synthetic'] is False and len(observed['preflight']) == 2
    worker.execute(claimed)
    public = client.get('/v1/jobs/' + job['id']).json()
    assert public['state'] == 'completed'
    assert public['output_text'] == protocol.canonical_text(public['result']['structured_output']['value'])
    assert public['result']['structured_output']['output_profile'] == q['output_profile']
    assert observed['generate'] == [q['output_profile']] and len(observed['preflight']) == 3
    assert public['result']['usage']['authoritative'] is True
    with transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='token'", (job['id'],)).fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s', ('settle:' + job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


def test_native_unqualified_profile_strips_cached_discovery_and_cannot_hold(native_studio):
    studio, cfg, cap, observed = native_studio
    _client, workspace, quote, _admit = studio
    cap['output_presets'] = [protocol.preset_descriptor()]
    cap['parameters']['output_preset'] = {'type': 'string', 'enum': [protocol.PRESET_ID]}
    cap['outputs'] = ['text', 'json']
    cfg['fixed_json_profile'] = {}
    published = fixed_json.decorate(cap)
    assert 'output_presets' not in published and 'output_preset' not in published['parameters']
    assert published['outputs'] == ['text']
    assert quote().status_code == 422 and not observed['preflight'] and not observed['generate']
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('boundary', ['tokenizer', 'admission', 'attempt', 'publication'])
@pytest.mark.parametrize('change', ['withdrawn', 'tokenizer_pin', 'evidence'])
def test_native_profile_drift_is_fenced_at_every_public_boundary(native_studio, monkeypatch, boundary, change):
    studio, cfg, _cap, observed = native_studio
    _client, workspace, quote, admit = studio
    def mutate():
        if change == 'withdrawn':cfg['fixed_json_profile']['enabled'] = False
        elif change == 'tokenizer_pin':cfg['tokenizer_digest'] = '9' * 64
        else:cfg['fixed_json_profile']['evidence_sha256'] = '8' * 64
    if boundary == 'tokenizer':
        original = text_client.preflight_fixed_json
        def preflight(*args, **kwargs):
            value = original(*args, **kwargs);mutate();return value
        monkeypatch.setattr(text_client, 'preflight_fixed_json', preflight)
        assert quote().status_code == 422
    else:
        q = quote().json()
        if boundary == 'admission':
            mutate();assert admit(q).status_code == 409
        else:
            job = admit(q).json();claimed = worker.claim(job_id=job['id'])
            if boundary == 'attempt':mutate()
            else:
                original = text_client.generate_text
                def generate(*args, **kwargs):
                    value = original(*args, **kwargs);mutate();return value
                monkeypatch.setattr(text_client, 'generate_text', generate)
            worker.execute(claimed)
            assert_no_publication(studio, job['id'], attempts=0 if boundary == 'attempt' else 1)
    assert len(observed['generate']) == (1 if boundary == 'publication' else 0)
    with transaction() as conn:
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


def test_native_full_request_overhead_rejects_before_any_credit_hold(native_studio, monkeypatch):
    studio, _cfg, _cap, observed = native_studio
    _client, workspace, quote, _admit = studio
    from services.workers.text_adapter import TextAdapterError
    def over_limit(*_args, **_kwargs):raise TextAdapterError('TOKEN_LIMIT', 'Synthetic full request exceeds context.')
    monkeypatch.setattr(text_client, 'preflight_fixed_json', over_limit)
    assert quote().status_code == 422 and not observed['generate']
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('withdrawn', [False, True])
def test_reviewed_json_reuses_validated_bytes_and_rechecks_profile_before_release(studio, monkeypatch, withdrawn):
    client, _workspace, _quote, _admit = studio
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-policy-v1')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-scanner-v1')
    monkeypatch.setattr(safety, 'scan', lambda *_args, phase, **_kwargs:
        safety.Decision('allow' if phase == 'input' else 'review',
                        'allowed' if phase == 'input' else 'manual_review',
                        'synthetic-policy-v1', 'synthetic-scanner-v1', True))
    _q, job, claimed = accepted(studio)
    worker.execute(claimed)
    held = client.get('/v1/jobs/' + job['id']).json()
    assert held['state'] == 'validating' and held['result'] is None and held['output_text'] == ''
    if withdrawn:monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED')
    response = client.post('/internal/operations/safety/' + held['error']['details']['case_id'] + '/resolve',
        json={'decision': 'allow', 'reason': 'Synthetic fixed JSON safety decision.',
              'evidence_id': 'synthetic-fixed-json-review'})
    assert response.status_code == 200, response.text
    if withdrawn:assert_no_publication(studio, job['id'])
    else:
        public = client.get('/v1/jobs/' + job['id']).json()
        assert public['state'] == 'completed' and public['charged_credits'] == 20
        assert public['result']['text'] == public['output_text']
        assert protocol.validate_result(public['result']['structured_output'], public['output_profile'])
        with transaction() as conn:
            assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='token'", (job['id'],)).fetchone()['n'] == 0
            assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()['n'] == 1
            assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s', ('settle:' + job['id'],)).fetchone()['n'] == 1


def _assert_withdrawal_during_capacity_wait(studio, monkeypatch, withdraw):
    from . import capacity
    _client, workspace, quote, admit = studio
    quoted = quote();assert quoted.status_code == 201, quoted.text
    original = capacity.check
    observed = []
    def check(conn, accepted):
        value = original(conn, accepted)
        # Model an operator withdrawal after capacity arbitration has waited.
        withdraw();observed.append(True)
        return value
    monkeypatch.setattr(capacity, 'check', check)
    response = admit(quoted.json())
    assert observed == [True] and response.status_code == 409, response.text
    assert response.json()['error']['code'] == 'release_withdrawn'
    with transaction() as conn:
        for table in ('jobs', 'outbox', 'job_capacity', 'inference_attempts'):
            assert conn.execute('SELECT count(*) n FROM ' + table).fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


def test_fixture_profile_withdrawal_during_capacity_wait_creates_no_job_or_hold(studio, monkeypatch):
    _assert_withdrawal_during_capacity_wait(studio, monkeypatch,
        lambda: monkeypatch.setenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED', '0'))


def test_native_profile_withdrawal_during_capacity_wait_creates_no_job_or_hold(native_studio, monkeypatch):
    studio, cfg, _cap, _observed = native_studio
    _assert_withdrawal_during_capacity_wait(studio, monkeypatch,
        lambda: cfg['fixed_json_profile'].update(enabled=False))


@pytest.fixture
def native_tokenizer(studio, native_studio, monkeypatch):
    """Real bridge/normalizer with a full-schema CPU tokenizer transport."""
    current, cfg, _cap, observed = native_studio
    cfg['max_input_tokens'] = 9000
    cfg['fixed_json_profile']['runtime_settings_sha256'] = protocol.digest(protocol.runtime_settings(cfg))
    monkeypatch.setattr(text_client, 'preflight_fixed_json', observed['real_preflight'])
    monkeypatch.setattr(text_registry, 'token', lambda profile='interactive': 'synthetic-private-service-' * 3)
    original_client = httpx.Client
    requests = []
    extra = [0]
    def tokenize(request):
        assert request.url.path == '/tokenize/fixed-json'
        body = json.loads(request.content)
        protocol.validate_tokenizer_request(body['request'], cfg, body['output_profile'])
        messages = body['request']['messages']
        assert messages == protocol.messages(messages[1]['content'])
        requests.append(body['request'])
        count = 5 + sum(len(row['content'].encode()) for row in messages) + extra[0]
        return httpx.Response(200, json={
            'tokens': list(range(count)), 'count': count, 'max_model_len': cfg['context_window'],
            'request_sha256': protocol.digest(body['request']), 'output_profile': body['output_profile']})
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs:
        original_client(**kwargs, transport=httpx.MockTransport(tokenize)))
    return current, cfg, observed, requests, extra


def _prompt_with_full_json_token_count(count):
    overhead = 5 + len(protocol.SYSTEM_INSTRUCTION.encode())
    return 'x' * (count - overhead)


def test_native_schema_overhead_respects_public_input_cap_before_quote_or_hold(native_tokenizer):
    studio, _cfg, observed, requests, _extra = native_tokenizer
    _client, workspace, quote, _admit = studio
    prompt = _prompt_with_full_json_token_count(8001)
    assert len(prompt) < 8000
    response = quote(prompt=prompt)
    assert response.status_code == 422, response.text
    assert response.json()['error']['details']['reason_code'] == 'TOKEN_LIMIT'
    assert len(requests) == 1 and not observed['generate']
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('boundary', ['admission', 'attempt'])
def test_native_accepted_input_cap_is_rechecked_after_quote(native_tokenizer, boundary):
    studio, _cfg, observed, requests, extra = native_tokenizer
    _client, workspace, quote, admit = studio
    quoted = quote(prompt=_prompt_with_full_json_token_count(8000))
    assert quoted.status_code == 201, quoted.text
    if boundary == 'admission':
        extra[0] = 1
        response = admit(quoted.json())
        assert response.status_code == 409 and response.json()['error']['code'] == 'release_withdrawn'
        with transaction() as conn:
            assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
            assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0
    else:
        admitted = admit(quoted.json());assert admitted.status_code == 202, admitted.text
        job = admitted.json();claimed = worker.claim(job_id=job['id'])
        extra[0] = 1
        worker.execute(claimed)
        assert_no_publication(studio, job['id'], attempts=0)
    assert len(requests) == (2 if boundary == 'admission' else 3) and not observed['generate']


def test_native_omitted_output_limit_uses_public_ceiling_in_the_exact_request(native_tokenizer):
    studio, cfg, _observed, requests, _extra = native_tokenizer
    _client, _workspace, quote, admit = studio
    cfg.update(max_output_tokens=2500, context_window=12000)
    cfg['fixed_json_profile']['runtime_settings_sha256'] = protocol.digest(protocol.runtime_settings(cfg))
    quoted = quote({'output_preset': protocol.PRESET_ID}, prompt=_prompt_with_full_json_token_count(8000))
    assert quoted.status_code == 201, quoted.text
    assert requests[0]['max_tokens'] == quoted.json()['limits']['max_output_tokens'] == 2000
    admitted = admit(quoted.json());assert admitted.status_code == 202, admitted.text
    assert len(requests) == 2 and requests[0] == requests[1]


@pytest.mark.parametrize('requested', [2001, True, 2000.0])
def test_native_public_output_cap_rejects_before_tokenization_or_hold(native_tokenizer, requested):
    studio, cfg, observed, requests, _extra = native_tokenizer
    _client, workspace, quote, _admit = studio
    cfg.update(max_output_tokens=2500, context_window=12000)
    cfg['fixed_json_profile']['runtime_settings_sha256'] = protocol.digest(protocol.runtime_settings(cfg))
    response = quote({'output_preset': protocol.PRESET_ID, 'max_output_tokens': requested})
    assert response.status_code == 422, response.text
    assert not requests and not observed['generate']
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0
