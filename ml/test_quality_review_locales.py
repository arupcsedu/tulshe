"""Synthetic signed locale contracts; no human registry or listening claims."""
import copy
import json

import pytest

from . import quality_review as q
from .test_quality_review import world
from .test_quality_music_rubrics import music_factory


BENGALI_LOCALES = ('bn', 'bn-BD', 'bn-IN')


def campaign(world, tmp_path, locale, *, kind='listening', competence=None, music=None):
    w = world if music is None else music
    manifest = copy.deepcopy(w['manifest'])
    case = copy.deepcopy(next(c for c in manifest['cases'] if c['kind'] == kind))
    case['locale'] = locale
    manifest['cases'] = [case]
    reviewers = copy.deepcopy(w['reviewers'])
    for who in ('r1', 'r2'):
        assert reviewers['principals'][who]['kind'] == 'test-fixture'
        reviewers['principals'][who]['native_locales'] = [locale if competence is None else competence]
    policy = {**w['policy'], 'minimum_cases_by_kind': {kind: 1}, 'required_locales': [locale]}
    folder = tmp_path / 'locale-packet'
    packet = q.freeze(manifest, policy, reviewers, root=w['root'], destination=folder)
    item = packet['cases'][0]
    if music is None:
        original = next(c for c in w['packet']['cases'] if c['kind'] == kind)
        original_id = original['case_id']
        value = copy.deepcopy(next(e['value'] for e in w['observations']()
                                   if e['value']['case_id'] == original_id))
        if kind in {'lyrics', 'dialogue'}:
            # Each fresh freeze deliberately issues new opaque timed-unit IDs.
            unit_mapping = dict(zip(original['unit_ids'], item['unit_ids']))
            for row in value['details']['sections' if kind == 'lyrics' else 'events']:
                row['unit_id'] = unit_mapping[row['unit_id']]
    else:
        value = copy.deepcopy(w['observation'])
    value.update(packet_sha256=q.digest(packet), case_id=item['case_id'], case_sha256=q.digest(item))
    signed = [q.promotion.sign(value, who, w['keys'][who]) for who in ('r1', 'r2')]
    return {**w, 'folder': folder, 'packet': packet, 'policy': policy, 'reviewers': reviewers,
            'signed': signed}


def audit(w):
    return q.audit(w['folder'], w['signed'], w['reviewers'], w['policy'], now=w['now'])


@pytest.mark.parametrize('locale', BENGALI_LOCALES)
@pytest.mark.parametrize('kind', ['listening', 'lyrics', 'dialogue'])
def test_explicit_bengali_locale_roundtrips_without_invented_country_or_humans(world, tmp_path, locale, kind):
    w = campaign(world, tmp_path, locale, kind=kind)
    assert q.checked_packet(w['folder'])[0]['cases'][0]['locale'] == locale
    result = audit(w)
    assert result['signed_observations'] == 2
    assert result['human_attested_observations'] == 0
    assert not result['quality_qualified'] and not result['production_eligible']
    assert locale + ':human_coverage_incomplete' in result['blockers']


@pytest.mark.parametrize('locale', BENGALI_LOCALES)
def test_vocal_music_permits_exact_declared_bengali_locale(world, music_factory, tmp_path, locale):
    w = campaign(world, tmp_path, locale, music=music_factory('vocal-music-v1'))
    result = audit(w)
    assert all(row['listening_rubric'] == 'vocal-music-v1' for row in result['observations'])
    assert result['human_attested_observations'] == 0 and not result['quality_qualified']


@pytest.mark.parametrize('locale,competence', [(a, b) for a in BENGALI_LOCALES for b in BENGALI_LOCALES if a != b])
@pytest.mark.parametrize('vocal_music', [False, True])
def test_neutral_and_country_locales_never_grant_each_other_competence(world, music_factory, tmp_path, locale, competence, vocal_music):
    music = music_factory('vocal-music-v1') if vocal_music else None
    w = campaign(world, tmp_path, locale, competence=competence, music=music)
    with pytest.raises(q.Error, match='native-locale competence'):
        audit(w)


@pytest.mark.parametrize('locale', ['Bengali', 'BN', 'bn-bd', 'bn_IN', 'bn-XX', 'hi-IN'])
def test_unknown_or_normalized_aliases_are_not_new_locale_authority(world, tmp_path, locale):
    policy = {**world['policy'], 'required_locales': [locale]}
    with pytest.raises(q.Error, match='locale coverage'):
        q.policy(policy)
    manifest = copy.deepcopy(world['manifest'])
    manifest['cases'][0]['locale'] = locale
    with pytest.raises(q.Error, match='case identity'):
        q.freeze(manifest, world['policy'], world['reviewers'], root=world['root'], destination=tmp_path / 'invalid')


@pytest.mark.parametrize('locale', ['bn', 'bn-IN'])
def test_instrumental_music_retains_und_only(world, music_factory, tmp_path, locale):
    music = music_factory('instrumental-music-v1')
    with pytest.raises(q.Error, match='Instrumental music has no lyric locale'):
        campaign(world, tmp_path, locale, music=music)


def test_frozen_neutral_locale_cannot_be_relabelled_as_country_specific(world, tmp_path):
    w = campaign(world, tmp_path, 'bn')
    value = copy.deepcopy(w['packet'])
    value['cases'][0]['locale'] = 'bn-IN'
    (w['folder'] / 'packet.json').write_text(json.dumps(value))
    with pytest.raises(q.Error, match='Case content changed'):
        q.checked_packet(w['folder'])


def test_frozen_policy_and_reviewer_scope_cannot_gain_cross_locale_aliases(world, tmp_path):
    w = campaign(world, tmp_path, 'bn')
    changed_policy = {**w['policy'], 'required_locales': ['bn-IN']}
    with pytest.raises(q.Error, match='registry/policy changed'):
        q.audit(w['folder'], w['signed'], w['reviewers'], changed_policy, now=w['now'])
    changed_reviewers = copy.deepcopy(w['reviewers'])
    changed_reviewers['principals']['r1']['native_locales'].append('bn-IN')
    with pytest.raises(q.Error, match='registry/policy changed'):
        q.audit(w['folder'], w['signed'], changed_reviewers, w['policy'], now=w['now'])
