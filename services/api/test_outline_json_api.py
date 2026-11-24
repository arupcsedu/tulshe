"""Two preset API binding with disposable PG and explicitly synthetic CPU transports."""
from copy import deepcopy
import json
from unittest.mock import Mock

import httpx
import pytest

from . import catalog, config, fixed_json, jobs, safety, worker
from .db import digest, transaction
from .test_fixed_json_api import studio, native_studio, assert_no_publication
from .test_publication_safety import actor
from services.workers import fixed_json as protocol, json_presets, text_client, text_registry

OUTLINE = 'outline-json-v1'
ANSWER = 'answer-json-v1'
OUTLINE_SHA = '52b229b960cf21b2a30f709e2ba437e3ccf83715980d6fd6b37319e548d9302a'
VALUE = {'answer': 'An original synthetic answer.', 'title': 'Synthetic outline',
         'bullets': ['First original point.', 'Unicode Ω and <script>data only</script>.']}


def outline_quote(studio, **kwargs):
    return studio[2]({'output_preset': OUTLINE, 'max_output_tokens': 512}, **kwargs)


def accepted_outline(studio, *, key=None):
    response = outline_quote(studio); assert response.status_code == 201, response.text
    quote = response.json(); response = studio[3](quote, key=key); assert response.status_code == 202, response.text
    job = response.json(); claimed = worker.claim(job_id=job['id']); assert claimed is not None
    return quote, job, claimed


@pytest.fixture
def outline_native(native_studio, monkeypatch):
    """In-memory fake attestation only; never copied into operator configuration."""
    current, cfg, cap, observed = native_studio
    cfg['parser_profile']['json_schema_digests'].append(OUTLINE_SHA)
    cfg['fixed_json_profile']['parser_profile_sha256'] = protocol.digest(cfg['parser_profile'])
    record = deepcopy(cfg['fixed_json_profile'])
    record.update(preset_id=OUTLINE,
                  tokenizer_policy_sha256=json_presets.get_preset(OUTLINE)['tokenizer_policy_sha256'],
                  evidence_sha256='d' * 64)
    cfg['fixed_json_profiles'] = {OUTLINE: record}
    def generate(_prompt, parameters, **kwargs):
        profile = kwargs['output_profile']
        observed['generate'].append(deepcopy(profile))
        assert parameters['output_preset'] == profile['preset_id']
        protocol.assert_output_profile(cfg, profile)
        kwargs['on_token']('{"answer":')  # This synthetic fragment stays buffered.
        value = deepcopy(VALUE) if profile['preset_id'] == OUTLINE else {'answer': 'An original synthetic answer.'}
        return {'text': protocol.canonical_text(value, preset_id=profile['preset_id']),
                'structured_output': {'value': value, 'output_profile': deepcopy(profile)},
                'usage': {'input_tokens': 128, 'output_tokens': 32, 'total_tokens': 160, 'authoritative': True}}
    monkeypatch.setattr(text_client, 'generate_text', generate)
    monkeypatch.setattr('services.workers.text_preflight.input_tokens', lambda *_a, **_k: 128)
    return current, cfg, cap, observed


@pytest.fixture
def outline_tokenizer(outline_native, monkeypatch):
    current, cfg, cap, observed = outline_native
    cfg['max_input_tokens'] = 9000  # Runtime envelope intentionally exceeds accepted public8000.
    runtime_hash = protocol.digest(protocol.runtime_settings(cfg))
    cfg['fixed_json_profile']['runtime_settings_sha256'] = runtime_hash
    cfg['fixed_json_profiles'][OUTLINE]['runtime_settings_sha256'] = runtime_hash
    monkeypatch.setattr(text_client, 'preflight_fixed_json', observed['real_preflight'])
    monkeypatch.setattr(text_registry, 'token', lambda profile='interactive': 'synthetic-outline-private-token-' * 2)
    original = httpx.Client
    requests, extra = [], [0]
    def tokenize(request):
        assert request.url.path == '/tokenize/fixed-json'
        body = json.loads(request.content)
        profile = body['output_profile']; preset = profile['preset_id']
        protocol.validate_tokenizer_request(body['request'], cfg, profile)
        messages = body['request']['messages']
        assert messages == protocol.messages(messages[1]['content'], preset_id=preset)
        requests.append(deepcopy(body))
        count = 5 + sum(len(item['content'].encode()) for item in messages) + extra[0]
        return httpx.Response(200, json={'count': count, 'tokens': list(range(count)),
            'max_model_len': cfg['context_window'], 'request_sha256': protocol.digest(body['request']),
            'output_profile': profile})
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(tokenize)))
    return current, cfg, observed, requests, extra


def test_two_fixture_descriptors_are_explicit_and_answer_identity_is_unchanged(studio, monkeypatch):
    client = studio[0]
    cap = next(c for c in client.get('/v1/capabilities').json()['capabilities'] if c['id'] == 'text-standard')
    assert [p['preset_id'] for p in cap['output_presets']] == [ANSWER, OUTLINE]
    assert cap['parameters']['output_preset']['enum'] == [ANSWER, OUTLINE]
    assert 'default' not in cap['parameters']['output_preset']
    assert all(set(p) == {'preset_id', 'label', 'schema_sha256', 'cancel_terms', 'partial_terms'} for p in cap['output_presets'])
    assert cap['output_presets'][0] == protocol.preset_descriptor(synthetic=True)
    assert cap['output_presets'][1]['schema_sha256'] == OUTLINE_SHA
    assert fixed_json.resolve(cap) == protocol.fixture_output_profile()
    monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED')
    cap = next(c for c in client.get('/v1/capabilities').json()['capabilities'] if c['id'] == 'text-standard')
    assert 'output_presets' not in cap and 'json' not in cap['outputs']
    assert outline_quote(studio).status_code == 422


@pytest.mark.parametrize('preset', [None, True, 1, [], {}, '', 'outline-json-v2', 'caller-schema'])
def test_unknown_preset_rejects_before_quote_hold_or_tokenizer(studio, monkeypatch, preset):
    before = Mock(side_effect=AssertionError('Unsupported preset must not tokenize'))
    monkeypatch.setattr(text_client, 'preflight_fixed_json', before)
    assert studio[2]({'output_preset': preset}).status_code == 422
    before.assert_not_called()
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (studio[1],)).fetchone()['n'] == 0


@pytest.mark.parametrize('mismatch', ['preset', 'schema', 'evidence'])
def test_accepted_preset_identity_mismatch_rejects_before_native_tokenizer(outline_native, monkeypatch, mismatch):
    studio, _cfg, _cap, _observed = outline_native
    quote = outline_quote(studio).json()
    quote['parameters'] = {'output_preset': OUTLINE, 'max_output_tokens': 512}
    if mismatch == 'preset':quote['output_profile']['preset_id'] = ANSWER
    elif mismatch == 'schema':quote['output_profile']['schema_sha256'] = protocol.SCHEMA_SHA256
    else:quote['output_profile']['tokenizer_evidence_sha256'] = '0' * 64
    tokenize = Mock(side_effect=AssertionError('Mismatched authority must not tokenize'))
    monkeypatch.setattr(text_client, 'preflight_fixed_json', tokenize)
    with pytest.raises(protocol.FixedJSONError) as error:
        fixed_json.preflight(quote, 'Original question.', quote['parameters'], workspace_id=studio[1])
    assert error.value.code == 'OUTPUT_PROFILE_MISMATCH'
    tokenize.assert_not_called()


def test_outline_fixture_publishes_complete_canonical_json_and_one_settlement(studio):
    client, workspace, _quote, admit = studio
    quote, job, claimed = accepted_outline(studio, key='outline-stable-replay')
    profile = protocol.fixture_output_profile(preset_id=OUTLINE)
    assert quote['output_profile'] == job['output_profile'] == profile
    assert profile['synthetic'] is True and quote['partial_terms'] == protocol.PARTIAL_TERMS
    worker.execute(claimed)
    public = client.get('/v1/jobs/' + job['id']).json()
    assert public['state'] == 'completed' and public['charged_credits'] == 20
    structured = public['result']['structured_output']
    assert set(structured['value']) == {'answer', 'title', 'bullets'}
    assert structured['output_profile'] == profile
    assert public['output_text'] == public['result']['text'] == protocol.canonical_text(structured['value'], preset_id=OUTLINE)
    events = client.get('/v1/jobs/' + job['id'] + '/events?follow=false').text
    assert 'event: token\n' not in events and events.count('event: result\n') == 1
    replay = admit(quote, key='outline-stable-replay')
    assert replay.status_code == 202 and replay.json()['id'] == job['id']
    # Replayed delivery itself never creates another inference or settlement.
    worker.execute(claimed)
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s', ('settle:' + job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('change', ['absent', 'disabled', 'unqualified', 'policy', 'evidence', 'parser'])
def test_native_outline_qualification_is_independent_and_legacy_record_never_approves_it(outline_native, change):
    studio, cfg, cap, observed = outline_native
    record = cfg['fixed_json_profiles'][OUTLINE]
    if change == 'absent':cfg['fixed_json_profiles'] = {}
    elif change == 'disabled':record['enabled'] = False
    elif change == 'unqualified':record['qualified'] = False
    elif change == 'policy':record['tokenizer_policy_sha256'] = protocol.TOKENIZER_POLICY_SHA256
    elif change == 'evidence':record['evidence_sha256'] = 'bad'
    else:cfg['parser_profile']['json_schema_digests'].remove(OUTLINE_SHA)
    decorated = fixed_json.decorate(cap)
    if change != 'parser':
        assert [p['preset_id'] for p in decorated['output_presets']] == [ANSWER]
        assert studio[2]().status_code == 201
        assert studio[2]({}).status_code == 201
    assert outline_quote(studio).status_code == 422
    assert not observed['generate']


def test_withdrawing_only_outline_preserves_answer_quote_and_plaintext(outline_native):
    studio, cfg, _cap, _observed = outline_native
    answer = studio[2]().json(); outline = outline_quote(studio).json()
    cfg['fixed_json_profiles'][OUTLINE]['enabled'] = False
    rejected = studio[3](outline)
    assert rejected.status_code == 409 and rejected.json()['error']['code'] == 'release_withdrawn'
    response = studio[3](answer); assert response.status_code == 202, response.text
    worker.execute(worker.claim(job_id=response.json()['id']))
    assert studio[0].get('/v1/jobs/' + response.json()['id']).json()['state'] == 'completed'
    assert studio[2]({}).status_code == 201


@pytest.mark.parametrize('boundary', ['admission', 'attempt', 'safety', 'result_event'])
def test_outline_withdrawal_at_each_boundary_publishes_nothing(outline_native, monkeypatch, boundary):
    studio, cfg, _cap, _observed = outline_native
    response = outline_quote(studio); assert response.status_code == 201, response.text
    quote = response.json()
    if boundary == 'admission':
        cfg['fixed_json_profiles'][OUTLINE]['enabled'] = False
        response = studio[3](quote); assert response.status_code == 409
        with transaction() as conn:
            assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        return
    response = studio[3](quote); assert response.status_code == 202, response.text
    job = response.json(); claimed = worker.claim(job_id=job['id'])
    if boundary == 'attempt':cfg['fixed_json_profiles'][OUTLINE]['enabled'] = False
    elif boundary == 'safety':
        def scan(*_args, phase, **_kwargs):
            if phase == 'output':cfg['fixed_json_profiles'][OUTLINE]['enabled'] = False
            return safety.Decision('allow', 'allowed', 'synthetic-outline', 'synthetic-scanner', True)
        monkeypatch.setattr(safety, 'scan', scan)
    else:
        original = jobs.emit
        def emit(conn, ident, event, data):
            if event == 'result':cfg['fixed_json_profiles'][OUTLINE]['enabled'] = False
            return original(conn, ident, event, data)
        monkeypatch.setattr(jobs, 'emit', emit)
    worker.execute(claimed)
    assert_no_publication(studio, job['id'], attempts=0 if boundary == 'attempt' else 1)


@pytest.mark.parametrize('endpoint', ['cancel', 'stop'])
def test_outline_cancel_and_stop_discard_partial_and_release_once(studio, endpoint):
    _quote, job, claimed = accepted_outline(studio)
    with transaction() as conn:
        conn.execute('UPDATE jobs SET output_text=%s WHERE id=%s', ('{"title":', job['id']))
    assert studio[0].post('/v1/jobs/' + job['id'] + '/' + endpoint).status_code == 200
    worker.execute(claimed)
    assert_no_publication(studio, job['id'], state='cancelled', attempts=0)


@pytest.mark.parametrize('value', [{'answer': 'Only answer'}, {'answer': '', 'title': 'Title', 'bullets': ['one']},
    {'answer': 'Answer', 'title': '', 'bullets': ['one']}, {'answer': 'Answer', 'title': 'Title', 'bullets': []},
    {'answer': 'Answer', 'title': 'Title', 'bullets': ['']}, {'answer': 'Answer', 'title': 'Title', 'bullets': ['x'] * 9},
    {'answer': 'Answer', 'title': 'Title', 'bullets': ['one'], 'extra': True}])
def test_invalid_outline_value_is_never_published_or_charged(studio, monkeypatch, value):
    def fixture(accepted):
        return {'text': json.dumps(value), 'structured_output': {'value': value, 'output_profile': accepted['output_profile']}}
    monkeypatch.setattr(fixed_json, 'fixture_result', fixture)
    _quote, job, claimed = accepted_outline(studio)
    worker.execute(claimed)
    assert_no_publication(studio, job['id'])


def test_full_outline_request_overhead_respects_public_cap_with_wider_native_runtime(outline_tokenizer):
    studio, _cfg, observed, requests, _extra = outline_tokenizer
    overhead = 5 + len(json_presets.get_preset(OUTLINE)['system_instruction'].encode())
    response = outline_quote(studio, prompt='x' * (8001 - overhead))
    assert response.status_code == 422, response.text
    assert response.json()['error']['details']['reason_code'] == 'TOKEN_LIMIT'
    assert len(requests) == 1 and not observed['generate']
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0


@pytest.mark.parametrize('boundary', ['admission', 'attempt'])
def test_outline_accepted_cap_is_rechecked_after_quote(outline_tokenizer, boundary):
    studio, _cfg, _observed, _requests, extra = outline_tokenizer
    response = outline_quote(studio); assert response.status_code == 201, response.text
    quote = response.json()
    if boundary == 'admission':
        extra[0] = 8000
        response = studio[3](quote); assert response.status_code == 409, response.text
        with transaction() as conn:
            assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
    else:
        response = studio[3](quote); assert response.status_code == 202, response.text
        job = response.json(); claimed = worker.claim(job_id=job['id']); extra[0] = 8000
        worker.execute(claimed)
        assert_no_publication(studio, job['id'], attempts=0)


def test_outline_profile_withdrawal_during_capacity_wait_creates_no_hold(outline_native, monkeypatch):
    from . import capacity
    studio, cfg, _cap, _observed = outline_native
    quote = outline_quote(studio).json(); original = capacity.check
    def check(*args, **kwargs):
        result = original(*args, **kwargs)
        cfg['fixed_json_profiles'][OUTLINE]['enabled'] = False
        return result
    monkeypatch.setattr(capacity, 'check', check)
    response = studio[3](quote)
    assert response.status_code == 409 and response.json()['error']['code'] == 'release_withdrawn'
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s', (studio[1],)).fetchone()['n'] == 0


def test_completed_outline_history_survives_later_preset_withdrawal(outline_native):
    studio, cfg, _cap, _observed = outline_native
    _quote, job, claimed = accepted_outline(studio); worker.execute(claimed)
    before = studio[0].get('/v1/jobs/' + job['id']).json()
    assert before['state'] == 'completed'
    cfg['fixed_json_profiles'][OUTLINE]['enabled'] = False
    after = studio[0].get('/v1/jobs/' + job['id']).json()
    assert after['result'] == before['result'] and after['output_text'] == before['output_text']
    events = studio[0].get('/v1/jobs/' + job['id'] + '/events?follow=false').text
    assert events.count('event: result\n') == 1 and 'event: token\n' not in events


@pytest.mark.parametrize('withdrawn', [False, True])
def test_outline_safety_release_reuses_same_bytes_and_current_preset(outline_native, monkeypatch, withdrawn):
    studio, cfg, _cap, observed = outline_native
    monkeypatch.setattr(safety, 'scan', lambda *_args, phase, **_kwargs:
        safety.Decision('allow' if phase == 'input' else 'review',
                        'allowed' if phase == 'input' else 'manual_review',
                        'synthetic-outline-policy', 'synthetic-outline-scanner', True))
    _quote, job, claimed = accepted_outline(studio); worker.execute(claimed)
    held = studio[0].get('/v1/jobs/' + job['id']).json()
    assert held['state'] == 'validating' and held['result'] is None and not held['output_text']
    if withdrawn:cfg['fixed_json_profiles'][OUTLINE]['enabled'] = False
    response = studio[0].post('/internal/operations/safety/' + held['error']['details']['case_id'] + '/resolve',
        json={'decision': 'allow', 'reason': 'Synthetic outline safety decision.', 'evidence_id': 'synthetic-outline-review'})
    assert response.status_code == 200, response.text
    assert len(observed['generate']) == 1
    if withdrawn:assert_no_publication(studio, job['id'])
    else:
        public = studio[0].get('/v1/jobs/' + job['id']).json()
        assert public['state'] == 'completed' and public['charged_credits'] == 20
        assert public['result']['structured_output']['value'] == VALUE


@pytest.mark.parametrize('invalid', ['raw_text', 'truncated', 'answer_profile', 'unicode'])
def test_outline_invalid_or_cross_profile_transport_never_publishes(studio, monkeypatch, invalid):
    original = fixed_json.fixture_result
    def fixture(accepted):
        if invalid == 'truncated':raise protocol.FixedJSONError('STRUCTURED_INCOMPLETE')
        result = original(accepted)
        if invalid == 'raw_text':result['text'] = '{"title":'
        elif invalid == 'answer_profile':result['structured_output']['output_profile'] = protocol.fixture_output_profile()
        else:result['structured_output']['value']['title'] = '\ud800'
        return result
    monkeypatch.setattr(fixed_json, 'fixture_result', fixture)
    _quote, job, claimed = accepted_outline(studio); worker.execute(claimed)
    assert_no_publication(studio, job['id'])


def test_outline_native_public_envelope_exact_boundary_is_accepted(outline_tokenizer):
    studio, _cfg, _observed, requests, _extra = outline_tokenizer
    overhead = 5 + len(json_presets.get_preset(OUTLINE)['system_instruction'].encode())
    response = outline_quote(studio, prompt='x' * (8000 - overhead))
    assert response.status_code == 201, response.text
    assert response.json()['output_profile']['preset_id'] == OUTLINE
    assert requests[0]['request']['max_tokens'] == 512


@pytest.mark.parametrize('extra', [{'tools': []}, {'response_format': {}}, {'reasoning': True},
                                  {'output_profile': {'preset_id': OUTLINE}}])
def test_outline_selection_does_not_authorize_arbitrary_tools_or_schema(studio, extra):
    response = studio[2]({'output_preset': OUTLINE, 'max_output_tokens': 512, **extra})
    assert response.status_code == 422
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
