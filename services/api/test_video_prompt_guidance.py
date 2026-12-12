"""CPU/read-only HTTP guidance boundaries; no DB/server/native resources."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from . import jobs, video_prompt_guidance as guidance

VECTORS = json.loads((Path(__file__).resolve().parents[2] /
                     'contracts/video_prompt_guidance_vectors.json').read_text())['cases']


@pytest.mark.parametrize('vector', VECTORS, ids=lambda row: row['id'])
def test_shared_multilingual_subject_and_motion_vectors(vector):
    result = guidance.analyze_video_prompt(vector['prompt'], has_reference=vector.get('has_reference', False),
                                           has_master=vector.get('has_master', False))
    assert result['missing_cues'] == vector['missing_cues']
    assert result['sufficient'] is (not vector['missing_cues'])
    assert result['requires_user_approval'] is bool(vector['missing_cues'])
    assert [row['cue'] for row in result['added_defaults']] == vector['missing_cues']
    assert result['suggested_prompt'].startswith(vector['prompt'])
    assert result['original_prompt_preserved'] is True and result['quality_qualified'] is False
    if not result['sufficient']:
        assert all(row['label'].startswith('Suggested ') for row in result['added_defaults'])
        # Using a proposed default is a deliberate next action, and should not
        # land the user in a second guidance loop for these scoped examples.
        used = guidance.analyze_video_prompt(result['suggested_prompt'],
            has_reference=vector.get('has_reference', False), has_master=vector.get('has_master', False))
        assert used['sufficient'] is (not vector.get('suggestion_requires_edit', False))
        if vector.get('suggestion_requires_edit'):
            assert 'subject_scene' in used['missing_cues']
    else:
        assert result['suggested_prompt'] == vector['prompt'] and result['added_defaults'] == []


def test_exact_original_whitespace_unicode_negations_and_sources_are_preserved():
    prompt = '  No people.\nকোনো লেখা নয়।\tDo not add camera movement.  '
    result = guidance.analyze_video_prompt(prompt, has_master=True)
    assert result['suggested_prompt'].startswith(prompt + '\n\n')
    assert result['selected_sources'] == {'reference': False, 'master': True}
    assert result['missing_cues'] == ['subject_scene']
    assert [row['cue'] for row in result['added_defaults']] == ['subject_scene']
    assert 'Suggested subject/scene default' == result['added_defaults'][0]['label']


def test_no_minimum_length_and_long_boilerplate_cannot_replace_required_cues():
    assert guidance.analyze_video_prompt('Cat sits')['sufficient']
    result = guidance.analyze_video_prompt(('beautiful cinematic video ' * 150).strip())
    assert result['missing_cues'] == ['subject_scene', 'action_motion_or_still']


@pytest.mark.parametrize('prompt', ['A cat in continuous motion.', 'A cat with constant movement.', 'A cat; do not stop it.'])
def test_explicit_motion_and_anti_stop_intent_never_receive_opposing_still_defaults(prompt):
    result = guidance.analyze_video_prompt(prompt)
    assert result['sufficient'] is True and result['missing_cues'] == []
    assert result['suggested_prompt'] == prompt and result['added_defaults'] == []
    assert result['requires_user_approval'] is False


def test_excluded_default_categories_are_not_silently_proposed():
    shapes = guidance.analyze_video_prompt('no shapes')
    assert shapes['added_defaults'][0]['text'] == 'A simple natural landscape fills the scene.'
    for prompt in ('no objects or shapes', 'no geometric shapes, no landscapes, no plants', 'কোনো বস্তু নয়।'):
        result = guidance.analyze_video_prompt(prompt)
        assert result['suggested_prompt'].startswith(prompt + '\n\n')
        assert result['added_defaults'][0]['text'] == guidance.SUBJECT_PLACEHOLDER
        assert 'placeholder' in result['added_defaults'][0]['label']
        assert guidance.analyze_video_prompt(result['suggested_prompt'])['sufficient'] is False
    edited = result['suggested_prompt'].replace(guidance.SUBJECT_PLACEHOLDER, 'A soft beam of light fills the frame.')
    assert guidance.analyze_video_prompt(edited)['sufficient'] is True


def test_unfilled_placeholder_cannot_count_as_a_subject_even_with_other_words_or_reference():
    for prompt in (guidance.SUBJECT_PLACEHOLDER, guidance.SUBJECT_PLACEHOLDER + ' Cat sits.'):
        result = guidance.analyze_video_prompt(prompt, has_reference=True)
        assert result['sufficient'] is False and 'subject_scene' in result['missing_cues']


def test_unicode_letters_and_marks_are_not_split_into_english_tokens():
    assert list(guidance._words('বিড়াল হাঁটছে')) == ['বিড়াল', 'হাঁটছে']
    assert guidance.analyze_video_prompt('猫走る')['sufficient']
    assert guidance.analyze_video_prompt('静止した猫')['sufficient']


@pytest.mark.parametrize('prompt,reference,master', [(None, False, False), (1, False, False), ('x', 'yes', False), ('x', False, 1), ('\ud800', False, False)])
def test_pure_function_refuses_invalid_advisory_types(prompt, reference, master):
    with pytest.raises(ValueError):
        guidance.analyze_video_prompt(prompt, has_reference=reference, has_master=master)


def body(prompt='A cat', **fields):
    return {'project_id': 'synthetic-project', 'capability_id': 'video-wan22',
            'input': {'prompt': prompt}, 'parameters': {'duration_seconds': 5}, **fields}


@pytest.mark.parametrize('payload', [body(capability_id='video-kandinsky6-lite'), body(), body(capability_id='auto', mode_group='video', task_type='video')])
def test_unapproved_sparse_new_quote_refuses_before_validation_or_any_database_call(monkeypatch, payload):
    class NoDatabase:
        def execute(self, *_):
            raise AssertionError('Sparse input must not query or mutate the database')
    monkeypatch.setattr(jobs, 'validate_quote', lambda *_args, **_kwargs: pytest.fail('No model resolution, readiness or quote validation'))
    before = deepcopy(payload)
    with pytest.raises(HTTPException) as error:
        jobs.quote(NoDatabase(), {}, {}, payload)
    assert error.value.status_code == 422
    if payload['capability_id']=='video-kandinsky6-lite':
        assert error.value.detail['code']=='video_prompt_needs_detail'
        assert error.value.detail['details']['video_prompt_guidance']==guidance.analyze_video_prompt('A cat')
    else:assert error.value.detail['code']=='video_plan_required'
    assert payload == before


def test_nonstandard_provider_video_is_also_guarded_before_safety_billing_or_quote(monkeypatch):
    monkeypatch.setattr(jobs, 'validate_quote', lambda *_args, **_kwargs: ({'mode': 'video'}, {}))
    with pytest.raises(HTTPException) as error:
        jobs.quote(None, {}, {}, body(capability_id='approved-provider-profile'))
    assert error.value.detail['code'] == 'video_prompt_needs_detail'


@pytest.mark.parametrize('prompt', ['x' * 32001, '\ud800'])
def test_new_quote_guard_keeps_existing_transport_bounds_and_invalid_unicode_safe(monkeypatch, prompt):
    monkeypatch.setattr(jobs, 'validate_quote', lambda *_args, **_kwargs: pytest.fail('Invalid transport must stop early'))
    with pytest.raises(HTTPException) as error:
        jobs.quote(None, {}, {}, body(prompt,capability_id='video-kandinsky6-lite'))
    assert error.value.status_code == 422 and error.value.detail['code'] == 'input_limit_exceeded'


@pytest.mark.parametrize('payload', [body('Cat sits.',capability_id='video-kandinsky6-lite'), body('hi', capability_id='text-standard', mode_group='text'),
                                    body('Export project', capability_id='export-mp4')])
def test_sufficient_video_and_other_modes_keep_original_validation_path(monkeypatch, payload):
    class OriginalValidation(Exception):
        pass
    def validate(*_args, **_kwargs):
        assert _args[2] == payload
        raise OriginalValidation
    monkeypatch.setattr(jobs, 'validate_quote', validate)
    with pytest.raises(OriginalValidation):
        jobs.quote(None, {}, {}, payload)


def test_accepted_quote_validation_does_not_acquire_new_guidance_policy(monkeypatch):
    # jobs.admit reuses validate_quote for accepted immutable quotes. Keep that
    # path independent of the new jobs.quote-only prompt guidance decision.
    from . import model_preparation, operations, provider_runtime, routing, story_video
    cap = {'id': 'video-wan22', 'mode': 'video', 'route': 'native-story-video'}
    monkeypatch.setattr(guidance, 'assert_video_prompt', lambda *_: pytest.fail('Accepted input must not acquire the new policy'))
    monkeypatch.setattr(jobs, 'project', lambda *_: None)
    monkeypatch.setattr(jobs, 'capabilities', lambda *_args, **_kwargs: {'capabilities': [cap]})
    monkeypatch.setattr(operations, 'filter_capabilities', lambda _conn, feed: feed)
    monkeypatch.setattr(operations, 'assert_route', lambda *_: None)
    monkeypatch.setattr(routing, 'resolve', lambda *_: (cap, {}))
    monkeypatch.setattr(model_preparation, 'assert_live_for_quote', lambda *_: None)
    monkeypatch.setattr(jobs, 'assert_text_quote', lambda *_: None)
    monkeypatch.setattr(provider_runtime, 'is_live', lambda *_: False)
    monkeypatch.setattr(story_video, 'validate_quote', lambda *_: {})
    assert jobs.validate_quote(None, {'id': 'synthetic-workspace', 'plan': 'creator'}, body()) == cap


@pytest.fixture
def readonly_http(monkeypatch):
    from . import main
    queries, authentications = [], []
    class ReadOnly:
        def execute(self, query, *_):
            assert query == 'SET TRANSACTION READ ONLY'
            queries.append(query)
    connection = ReadOnly()
    @contextmanager
    def transaction():
        yield connection
    def authenticate(conn, request):
        assert conn is connection
        authentications.append(request.url.path)
        if request.headers.get('authorization') != 'Bearer synthetic-session':
            from .errors import fail
            fail(401, 'unauthenticated', 'Sign in to continue.')
        return {'user_id': 'synthetic-user'}
    monkeypatch.setattr(main, 'transaction', transaction)
    monkeypatch.setattr(main.identity, 'authenticate', authenticate)
    return TestClient(main.app), queries, authentications


def test_authenticated_analysis_is_read_only_guidance_without_model_or_source_calls(readonly_http):
    client, queries, authentications = readonly_http
    response = client.post('/v1/video-prompts/analyze', headers={'Authorization': 'Bearer synthetic-session'},
                           json={'prompt': 'A cat', 'has_reference': False, 'has_master': True})
    assert response.status_code == 200, response.text
    assert response.json() == guidance.analyze_video_prompt('A cat', has_master=True)
    assert response.headers['cache-control'] == 'private, no-store'
    assert queries == ['SET TRANSACTION READ ONLY'] and authentications == ['/v1/video-prompts/analyze']


def test_analysis_requires_authenticated_session(readonly_http):
    client, queries, _ = readonly_http
    response = client.post('/v1/video-prompts/analyze', json={'prompt': 'Cat sits.'})
    assert response.status_code == 401 and queries == ['SET TRANSACTION READ ONLY']


def test_analysis_invalid_unicode_returns_a_safe_error_without_echoing_it(readonly_http):
    client, _, _ = readonly_http
    response = client.post('/v1/video-prompts/analyze', headers={'Authorization': 'Bearer synthetic-session', 'Content-Type': 'application/json'},
                           content=b'{"prompt":"\\ud800"}')
    assert response.status_code == 422 and response.json()['error']['code'] in {'invalid_input', 'invalid_request'}


@pytest.mark.parametrize('payload', [{'prompt': '', 'unknown': True}, {'prompt': 'cat', 'has_reference': 'yes'},
                                    {'prompt': 'cat', 'has_master': 1}, {'prompt': 'a' * 32001}, {}])
def test_analysis_strict_wire_validation_runs_before_readonly_transaction(readonly_http, payload):
    client, queries, authentications = readonly_http
    response = client.post('/v1/video-prompts/analyze', headers={'Authorization': 'Bearer synthetic-session'}, json=payload)
    assert response.status_code == 422 and not queries and not authentications


def test_skipping_analysis_endpoint_does_not_bypass_new_quote_http_guard(readonly_http, monkeypatch):
    from . import main
    client, queries, _ = readonly_http
    monkeypatch.setattr(main.identity, 'scoped', lambda *_args, **_kwargs: (
        {'user_id': 'synthetic-user'}, {'id': 'synthetic-workspace', 'plan': 'creator'}))
    monkeypatch.setattr(jobs, 'validate_quote', lambda *_args, **_kwargs: pytest.fail('No preparation or existing quote validation'))
    response = client.post('/v1/quotes', json=body())
    assert response.status_code == 422, response.text
    error = response.json()['error']
    assert error['code'] == 'video_plan_required'
    assert queries == []


def test_declared_wire_guidance_matches_all_vectors_and_rejects_contradictions():
    import jsonschema
    from tools.contracts import schemas
    schema = {'$ref': '#/components/schemas/VideoPromptGuidance', 'components': {'schemas': schemas}}
    validator = jsonschema.Draft202012Validator(schema)
    for vector in VECTORS:
        response = guidance.analyze_video_prompt(vector['prompt'], has_reference=vector.get('has_reference', False),
                                                 has_master=vector.get('has_master', False))
        validator.validate(response)
        invalid = deepcopy(response)
        invalid['requires_user_approval'] = not invalid['requires_user_approval']
        assert not validator.is_valid(invalid)
    result = guidance.analyze_video_prompt('A cat')
    for patch in ({'quality_qualified': True}, {'original_prompt_preserved': False}, {'unknown': True},
                  {'missing_cues': ['action_motion_or_still', 'subject_scene']},
                  {'added_defaults': [{'cue': 'subject_scene', 'text': 'Other subject', 'label': 'Suggested default'}]}):
        assert not validator.is_valid({**result, **patch})


def test_central_analysis_request_and_operation_declare_readonly_authenticated_bounds():
    import jsonschema
    from tools.contracts import schemas, paths
    schema = schemas['VideoPromptAnalysisRequest']
    for valid in ({'prompt': ''}, {'prompt': 'Cat sits.'}, {'prompt': 'A cat', 'has_reference': True, 'has_master': False}):
        jsonschema.validate(valid, schema)
    for invalid in ({'prompt': 'x' * 32001}, {'prompt': 'cat', 'has_master': 1}, {'prompt': 'cat', 'has_reference': 'yes'},
                    {'prompt': '', 'unknown': True}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(invalid, schema)
    operation = paths['/v1/video-prompts/analyze']['post']
    assert operation['security'] == [{'SessionCookie': []}, {'BearerSession': []}]
    assert not any(row.get('$ref', '').endswith('/WorkspaceId') for row in operation['parameters'])
    assert operation['responses']['200']['content']['application/json']['schema']['$ref'].endswith('/VideoPromptGuidance')


def test_generated_authentic_responses_cover_every_shared_vector_and_all_placeholder_source_flags():
    import jsonschema
    from tools.contracts import schemas
    path = Path(__file__).resolve().parents[2] / 'contracts/video_prompt_guidance_responses.json'
    responses = json.loads(path.read_text())['cases']
    assert [row['id'] for row in responses] == [row['id'] for row in VECTORS]
    schema = {'$ref': '#/components/schemas/VideoPromptGuidance', 'components': {'schemas': schemas}}
    validator = jsonschema.Draft202012Validator(schema)
    source_flags = set()
    for row in responses:
        assert row['guidance'] == guidance.analyze_video_prompt(**row['input'])
        validator.validate(row['guidance'])
        if row['id'].startswith('unfilled-subject-placeholder'):
            source_flags.add((row['input']['has_reference'], row['input']['has_master']))
            assert row['guidance']['missing_cues'] == ['subject_scene']
            assert row['guidance']['sufficient'] is False
    assert source_flags == {(False, False), (True, False), (False, True), (True, True)}


def test_legacy_combat_prompt_never_receives_an_opposing_still_default():
    for text in ('create a video of d-day fighting in Omaha beach.','Two fictional armies fought on a beach.'):
        result=guidance.analyze_video_prompt(text)
        assert result['sufficient']is True and result['added_defaults']==[]
