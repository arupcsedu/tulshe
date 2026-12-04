"""Synthetic signed rubric contracts; zero actual human listening observations."""
import copy
import json
import wave

import pytest

from . import quality_review as q
from .test_quality_review import world


@pytest.fixture
def music_factory(world, tmp_path):
    def make(rubric='instrumental-music-v1', *, reviewer_scope=True):
        w = world
        manifest = copy.deepcopy(w['manifest'])
        case = copy.deepcopy(next(c for c in manifest['cases'] if c['kind'] == 'listening'))
        case.update(id='original-music', locale='und' if rubric.startswith('instrumental') else 'en-US',
                    listening_rubric=rubric, duration_ms=1000,
                    tasks=sorted(q.music_scores(rubric) | {'vocal-presence'}))
        audio = w['root'] / ('original-' + rubric + '.wav')
        with wave.open(str(audio), 'wb') as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(8000)
            stream.writeframes(b'\x00\x00' * 8000)
        prompt = w['root'] / ('original-' + rubric + '.txt')
        prompt.write_text('Original evaluation-only music instruction; synthetic PCM is not a model output.')
        case['fixture_sha256'] = q.promotion.sha(prompt.read_bytes())
        case['artifacts'] = [
            {'path': audio.name, 'sha256': q.promotion.sha(audio.read_bytes()), 'mime_type': 'audio/wav', 'role': 'output'},
            {'path': prompt.name, 'sha256': case['fixture_sha256'], 'mime_type': 'text/plain', 'role': 'reference'}]
        manifest['cases'] = [case]
        reviewers = copy.deepcopy(w['reviewers'])
        for who in ('r1', 'r2'):
            principal = reviewers['principals'][who]
            # Retain test-fixture identities; no actual human registry is made.
            assert principal['kind'] == 'test-fixture'
            principal['modalities'] = ['listening']
            principal['native_locales'] = [] if rubric.startswith('instrumental') else ['en-US']
            if reviewer_scope:
                principal['listening_rubrics'] = [rubric]
        policy = {**w['policy'], 'minimum_cases_by_kind': {'listening': 1},
                  'required_locales': [case['locale']]}
        folder = tmp_path / ('music-packet-' + str(len(list(tmp_path.glob('music-packet-*')))))
        packet = q.freeze(manifest, policy, reviewers, root=w['root'], destination=folder)
        item = packet['cases'][0]
        detail = {'listened_complete': True, 'vocal_presence': 'none' if rubric.startswith('instrumental') else 'vocals',
                  'scores': {name: 4 for name in q.music_scores(rubric)}}
        if rubric == 'vocal-music-v1':
            detail.update(native_speaker=True, text_reviewed=True)
        observation = {'schema_version': q.VERSION, 'packet_sha256': q.digest(packet),
                       'case_id': item['case_id'], 'case_sha256': q.digest(item),
                       'completed_at': w['now'].isoformat(),
                       'tasks': {name: True for name in case['tasks']}, 'details': detail}
        return {**w, 'manifest': manifest, 'reviewers': reviewers, 'policy': policy,
                'folder': folder, 'packet': packet, 'observation': observation}
    return make


def audit(w, value=None):
    value = w['observation'] if value is None else value
    signed = [q.promotion.sign(value, who, w['keys'][who]) for who in ('r1', 'r2')]
    return q.audit(w['folder'], signed, w['reviewers'], w['policy'], now=w['now'])


def test_instrumental_music_needs_no_fictitious_native_language_or_speech_scores(music_factory):
    w = music_factory()
    assert w['packet']['cases'][0]['locale'] == 'und'
    assert q.checked_packet(w['folder'])[0] == w['packet']
    assert set(w['observation']['details']) == {'listened_complete', 'vocal_presence', 'scores'}
    result = audit(w)
    assert result['signed_observations'] == 2 and result['human_attested_observations'] == 0
    assert result['coverage']['listening']['human_reviewed_cases'] == 0
    assert all(r['listening_rubric'] == 'instrumental-music-v1' and r['listened_complete']
               and r['vocal_presence'] == 'none' for r in result['observations'])
    assert not result['human_coverage_complete'] and not result['quality_qualified'] and not result['production_eligible']


def test_vocal_music_keeps_native_text_checks_and_adds_music_ratings(music_factory):
    w = music_factory('vocal-music-v1')
    result = audit(w)
    assert set(result['observations'][0]['listening_scores']) == q.MUSIC_SCORES | q.SPEECH_SCORES
    assert result['human_attested_observations'] == 0 and not result['quality_qualified']
    # Music ratings never stand in for separately timed lyric-order evidence.
    assert 'lyric_order' not in result['observations'][0]


@pytest.mark.parametrize('change', ['native', 'text', 'locale'])
def test_vocal_music_cannot_skip_declared_native_language_evidence(music_factory, tmp_path, change):
    w = music_factory('vocal-music-v1')
    value = copy.deepcopy(w['observation'])
    if change == 'native':
        value['details']['native_speaker'] = False
    elif change == 'text':
        value['details']['text_reviewed'] = False
    else:
        # A new frozen packet has a different approved registry binding, rather
        # than silently editing a principal after signatures were made.
        reviewers = copy.deepcopy(w['reviewers'])
        reviewers['principals']['r1']['native_locales'] = ['bn-BD']
        folder = tmp_path / 'vocal-locale'
        packet = q.freeze(w['manifest'], w['policy'], reviewers, root=w['root'], destination=folder)
        item = packet['cases'][0]
        value.update(packet_sha256=q.digest(packet), case_id=item['case_id'], case_sha256=q.digest(item))
        w = {**w, 'folder': folder, 'packet': packet, 'reviewers': reviewers}
    with pytest.raises(q.Error, match='competence'):
        audit(w, value)


def test_music_scope_must_be_explicit_in_the_pre_frozen_registry(music_factory):
    w = music_factory(reviewer_scope=False)
    with pytest.raises(q.Error, match='rubric scope'):
        audit(w)


@pytest.mark.parametrize('presence', ['vocals', 'uncertain'])
def test_heard_or_uncertain_vocals_cannot_claim_an_instrumental_presence_pass(music_factory, presence):
    w = music_factory()
    value = copy.deepcopy(w['observation'])
    value['details']['vocal_presence'] = presence
    with pytest.raises(q.Error, match='contradicts'):
        audit(w, value)
    value['tasks']['vocal-presence'] = False
    result = audit(w, value)
    assert result['failed_attested_tasks'] == 2
    assert all(r['vocal_presence'] == presence for r in result['observations'])
    assert not result['quality_qualified']


@pytest.mark.parametrize('change', ['bool-score', 'missing-score', 'speech-score', 'out-of-range', 'incomplete', 'invented-native-field'])
def test_music_rubric_is_closed_and_requires_full_observed_listening(music_factory, change):
    w = music_factory()
    value = copy.deepcopy(w['observation'])
    detail = value['details']
    if change == 'bool-score':
        detail['scores']['audio-quality'] = True
    elif change == 'missing-score':
        del detail['scores']['musical-coherence']
    elif change == 'speech-score':
        detail['scores']['pronunciation'] = 4
    elif change == 'out-of-range':
        detail['scores']['audio-quality'] = 6
    elif change == 'incomplete':
        detail['listened_complete'] = False
    else:
        detail['native_speaker'] = True
    with pytest.raises(q.Error):
        audit(w, value)


@pytest.mark.parametrize('change', ['scores', 'case', 'packet'])
def test_actual_signature_and_exact_case_binding_still_protect_music_observations(music_factory, change):
    w = music_factory()
    envelope = q.promotion.sign(w['observation'], 'r1', w['keys']['r1'])
    if change == 'scores':
        envelope['value']['details']['scores']['audio-quality'] = 5
    elif change == 'case':
        envelope['value']['case_sha256'] = '0' * 64
    else:
        envelope['value']['packet_sha256'] = '0' * 64
    with pytest.raises(q.Error):
        q.audit(w['folder'], [envelope], w['reviewers'], w['policy'], now=w['now'])


def test_adding_rubric_to_an_old_case_or_relabelling_music_requires_a_new_packet(music_factory):
    w = music_factory()
    packet = copy.deepcopy(w['packet'])
    packet['cases'][0]['listening_rubric'] = 'vocal-music-v1'
    (w['folder'] / 'packet.json').write_text(json.dumps(packet))
    with pytest.raises(q.Error, match='rubric changed'):
        q.checked_packet(w['folder'])


@pytest.mark.parametrize('change', ['missing-reference', 'speech-tasks', 'unknown-rubric', 'lyric-kind', 'lyric-locale'])
def test_new_music_case_contract_cannot_be_downgraded_or_mislabelled(music_factory, tmp_path, change):
    w = music_factory()
    manifest = copy.deepcopy(w['manifest'])
    case = manifest['cases'][0]
    if change == 'missing-reference':
        case['artifacts'] = case['artifacts'][:1]
    elif change == 'speech-tasks':
        case['tasks'] = ['intelligibility', 'pronunciation', 'naturalness']
    elif change == 'unknown-rubric':
        case['listening_rubric'] = 'unreviewed-music-v3'
    elif change == 'lyric-kind':
        case['kind'] = 'lyrics'
    else:
        case['locale'] = 'en-US'
    with pytest.raises(q.Error):
        q.freeze(manifest, w['policy'], w['reviewers'], root=w['root'], destination=tmp_path / 'bad-music-case')


def test_legacy_speech_case_remains_fieldless_and_requires_speech_competence(world):
    item = next(c for c in world['packet']['cases'] if c['kind'] == 'listening')
    assert 'listening_rubric' not in item
    value = next(e['value'] for e in world['observations']() if 'scores' in e['value']['details']
                 and 'intelligibility' in e['value']['details']['scores'])
    assert 'listened_complete' not in value['details']
    principal = world['reviewers']['principals']['r1']
    q.details(value['details'], item, principal, value['tasks'], receipt_sha256='e' * 64)
    bad = copy.deepcopy(value['details'])
    bad['native_speaker'] = False
    with pytest.raises(q.Error, match='competence'):
        q.details(bad, item, principal, value['tasks'], receipt_sha256='e' * 64)


@pytest.mark.parametrize('change', ['agent', 'duplicate', 'unknown', 'modality'])
def test_music_registry_scope_cannot_be_agent_or_malformed(world, change):
    reviewers = copy.deepcopy(world['reviewers'])
    principal = reviewers['principals']['r1']
    principal.update(modalities=['listening'], listening_rubrics=['instrumental-music-v1'])
    if change == 'agent':
        principal['kind'] = 'agent-evaluator'
    elif change == 'duplicate':
        principal['listening_rubrics'] *= 2
    elif change == 'unknown':
        principal['listening_rubrics'] = ['unreviewed-music-v3']
    else:
        principal['modalities'] = 1
    with pytest.raises(q.Error):
        q.registry(reviewers)
