"""Synthetic canonical bridge tests; no genuine reviews, DB, token or network."""
from copy import deepcopy
from datetime import timedelta
import json

import pytest

from services.api import model_lab_campaign_delivery as delivery
from services.model_lab import github_release as gh, campaign_native
from services.model_lab.test_github_release import prepared, Remote, client
from ml.ltx_lab import campaign


@pytest.fixture
def science(prepared, monkeypatch):
    w = prepared
    row = {'id': 'campaign_synthetic', 'workspace_id': 'ws_synthetic', 'head_epoch': 1, 'is_current': True}
    result = {'dataset_digest': 'a' * 64, 'matrix_digest': 'b' * 64, 'run_id': 'run_F01',
        'attempt_id': 'attempt_F01', 'candidate_digest': w['manifest']['candidate_digest'],
        'evaluation_digest': 'e' * 64, 'unit_digests': ['f' * 64], 'outcome': 'improved',
        'all_release_gates_passed': True, 'quality_qualified': True, 'release_qualified': False,
        'paired_media_count': 200, 'reviewer_count': 3, 'independent_reviewer_ids': ['human1', 'human2', 'human3'],
        'critical_safety': {'cases': 300}, 'economics': {'within_ten_percent': True,
            'pricing_reference': {'evidence_id': 'pricing', 'digest': '1' * 64}, 'candidate_to_baseline_ratio': 1.01},
        'accepted_cost_exception': None,
        'endpoint_results': {name: {'mean': .8, 'ci95': [.6, .9], 'interval_method': 'registered_synthetic',
            'scene_means': {'synthetic_scene1': .8, 'synthetic_scene2': .8}} for name in
            ['primary', 'blinded_preference', 'prompt_adherence', 'temporal_stability', 'visual_quality']}}
    rights = {'approval_record_sha256': '2' * 64, 'assessment_ids': ['rights1', 'rights2', 'rights3'],
        'distribution_approved': True, 'commercial_distribution_approved': False,
        'candidate_digest': result['candidate_digest'], 'final_evaluation_digest': result['evaluation_digest'],
        'expires_at': (delivery.now() + timedelta(days=1)).isoformat()}
    request = {'final_evaluation': {'evidence_id': 'final', 'digest': '3' * 64},
        'rights_reference': {'evidence_id': 'rights', 'digest': '4' * 64},
        'review_ids': ['release1', 'release2', 'release3'],
        'critical_safety_reference': {'evidence_id': 'safety', 'digest': '5' * 64}}
    records = {'final': {'content': {'status': 'verified', **deepcopy(result)}}, 'rights': {'content': rights}}
    calls = []
    monkeypatch.setattr(delivery.core, '_find', lambda *_: row)
    def ref(_conn, actual_row, reference, *, kinds):
        assert actual_row == row
        ident = reference['evidence_id']; assert kinds == {records[ident].get('kind', 'final_evaluation' if ident == 'final' else 'release_rights')}
        return records[ident]
    monkeypatch.setattr(delivery.evidence, '_ref', ref)
    def replay(_conn, actual_row, payload, _authority):
        calls.append(('final', deepcopy(payload)))
        return {**deepcopy(result), '_attempt_completion': {'run_id': 'run_F01', 'attempt_id': 'attempt_F01'}}
    monkeypatch.setattr(delivery.results, 'final_evaluation', replay)
    monkeypatch.setattr(delivery.results, 'release_approval_binding', lambda *_: ('6' * 64, {'document_sha256': '7' * 64}))
    def reviews(_conn, actual_row, ids, *, kind, binding):
        calls.append((kind, ids, binding)); assert len(ids) >= 3
        return [{'reviewer_id': 'human' + str(i + 1)} for i in range(len(ids))]
    monkeypatch.setattr(delivery.power, '_assessments', reviews)
    license_doc = {'schema_version': 'ltx-release-license-document-v1',
        'base_revision': delivery.core.definitions.POLICY['base_revision'], 'scope': 'noncommercial_adapter_redistribution',
        'license_text': 'Synthetic public legal text approved only in this fixture.',
        'redistribution_notice': 'Synthetic noncommercial redistribution notice for CPU tests.'}
    monkeypatch.setattr(delivery.evidence, '_proof', lambda _authority, checksum: license_doc if checksum == '7' * 64 else None)
    source = {'id': 'original_run'}
    attempt = {'id': 'original_attempt', 'native_action_id': 'original_action',
        'config': {'native_config': {'recipe': campaign.recipe()}}}
    monkeypatch.setattr(delivery.final, 'resolve_final_evaluation', lambda *_: {'run': {'id': 'run_F01'}, 'selection': {'id': 'selection'}})
    monkeypatch.setattr(delivery.final, '_source_training', lambda *_: (source, attempt))
    training = w['root'] / 'original-training'; training.mkdir(mode=0o700)
    gh.write(training / campaign_native.ADAPTER_FILENAME, w['assets']['adapter'])
    dispatch = {'receipt': {'training_directory': str(training), 'receipt_sha256': '8' * 64}}
    class Conn:
        def execute(self, sql, args):
            assert args == ('original_action', 'original_run', 'original_attempt')
            return self
        def fetchone(self): return dispatch
    native = {'adapter_sha256': result['candidate_digest'], 'qualification_only': False}
    monkeypatch.setattr(campaign_native, 'verify_host_receipt', lambda *_: native)
    w.update(row=row, result=result, rights=rights, request=request, records=records, calls=calls,
        conn=Conn(), license=license_doc, native=native, original_attempt=attempt, authority={'synthetic': True})
    return w


def grant(w):
    return delivery.authorize(w['conn'], w['row'], w['request'], w['authority'])


def test_canonical_authorization_replays_final_rights_humans_and_original_training(science):
    w = science; value = grant(w)
    assert value['adapter'].name == campaign_native.ADAPTER_FILENAME
    assert value['authorization_digest'] and value['result']['candidate_digest'] == w['result']['candidate_digest']
    assert [c[0] for c in w['calls']] == ['final', 'rights', 'release']
    assert w['calls'][0][1]['critical_safety_reference'] == w['request']['critical_safety_reference']
    assert w['calls'][0][1]['economics_reference'] == w['result']['economics']['pricing_reference']


@pytest.mark.parametrize('damage', ['changed-final', 'no-gain', 'few-pairs', 'few-safety', 'few-reviewers',
    'unqualified', 'cost', 'rights', 'expired', 'wrong-candidate', 'commercial', 'license', 'engineering'])
def test_missing_science_or_rights_gates_prevent_any_transport(science, monkeypatch, damage):
    w = science
    if damage == 'changed-final': w['result']['matrix_digest'] = 'f' * 64
    elif damage in {'no-gain', 'few-pairs', 'few-safety', 'few-reviewers', 'unqualified', 'cost'}:
        if damage == 'no-gain': w['result']['outcome'] = 'no_gain'
        elif damage == 'few-pairs': w['result']['paired_media_count'] = 199
        elif damage == 'few-safety': w['result']['critical_safety']['cases'] = 299
        elif damage == 'few-reviewers': w['result']['reviewer_count'] = 2
        elif damage == 'unqualified': w['result']['quality_qualified'] = False
        else: w['result']['economics']['within_ten_percent'] = False
        w['records']['final']['content'] = {'status': 'verified', **deepcopy(w['result'])}
    elif damage == 'rights': w['rights']['distribution_approved'] = False
    elif damage == 'expired': w['rights']['expires_at'] = (delivery.now() - timedelta(seconds=1)).isoformat()
    elif damage == 'wrong-candidate': w['rights']['candidate_digest'] = 'f' * 64
    elif damage == 'commercial': w['rights']['commercial_distribution_approved'] = True
    elif damage == 'license': w['license']['scope'] = 'training_only'
    else: w['native']['qualification_only'] = True
    monkeypatch.setattr(gh, 'load_profile', lambda: pytest.fail('gates must fail before loading credentials/profile'))
    with pytest.raises(ValueError): delivery.publish(w['conn'], w['row'], w['request'], w['authority'], guard=lambda: None)


def test_missing_approved_profile_causes_zero_http_requests(science, monkeypatch):
    w = science; monkeypatch.delenv(gh.PROFILE_ENV)
    monkeypatch.setattr(gh, '_client', lambda *_: pytest.fail('missing profile cannot create HTTP client'))
    with pytest.raises(ValueError, match='APPROVED_PROFILE_UNAVAILABLE'):
        delivery.publish(w['conn'], w['row'], w['request'], w['authority'], guard=lambda: None)


@pytest.mark.parametrize('extra', ['path', 'candidate_digest', 'qualified', 'published', 'target_repository'])
def test_browser_paths_candidates_or_approval_flags_are_never_an_authorization(science, extra):
    w = science; w['request'][extra] = True
    with pytest.raises(ValueError, match='STABLE_REFERENCES_ONLY'): grant(w)


def test_changed_campaign_head_rejected_before_source_reads(science, monkeypatch):
    w = science
    monkeypatch.setattr(delivery.core, '_find', lambda *_: {**w['row'], 'head_epoch': 2})
    with pytest.raises(ValueError, match='CURRENT_CAMPAIGN_HEAD_REQUIRED'): grant(w)
    assert w['calls'] == []


def test_archived_campaign_with_same_immutable_epoch_is_not_current_authority(science, monkeypatch):
    w = science
    monkeypatch.setattr(delivery.core, '_find', lambda *_: {**w['row'], 'is_current': False})
    with pytest.raises(ValueError, match='CURRENT_CAMPAIGN_HEAD_REQUIRED'): grant(w)
    assert w['calls'] == []


def test_server_manifest_and_export_have_exact_five_roles_without_private_identities(science):
    w = science; g = grant(w); manifest, content = delivery.manifest(g, w['profile'])
    assert {a['role'] for a in manifest['assets']} == set(gh.ROLES)
    evaluation = json.loads(content['evaluation'])
    assert evaluation['paired_media_count'] == 200 and evaluation['critical_safety_cases'] == 300
    combined = b'\n'.join(raw for role, raw in content.items() if role != 'adapter')
    for forbidden in [b'human1', b'rights1', b'workspace_synthetic', str(w['root']).encode(), b'original_action', b'synthetic_scene1']:
        assert forbidden not in combined
    assert b'license' not in content['adapter']
    assert json.loads(content['configuration'])['training_recipe'] == campaign.recipe()
    delivery._bundle(w['profile'], manifest, content)
    gh.verify_bundle(w['profile'], manifest)


def test_unknown_recipe_metadata_and_changed_adapter_cannot_enter_package(science):
    w = science; g = grant(w); g['recipe']['private_host_path'] = '/private/example'
    with pytest.raises(ValueError): delivery.manifest(g, w['profile'])
    g = grant(w); g['adapter'].write_bytes(b'changed')
    with pytest.raises(ValueError, match='ADAPTER_BYTES_CHANGED'): delivery.manifest(g, w['profile'])


def test_actual_mocked_delivery_registrar_accepts_only_current_signed_server_receipt(science):
    w = science; m, content = delivery.manifest(grant(w), w['profile'])
    delivery._bundle(w['profile'], m, content)
    remote = Remote({**w, 'manifest': m})
    with client(remote) as active:
        result = delivery.publish(w['conn'], w['row'], w['request'], w['authority'], guard=lambda: None, client=active)
    checked = delivery.validate(w['conn'], w['row'], {'request': w['request'], 'receipt_sha256': result['receipt_sha256']}, w['authority'])
    assert checked['published'] is True and checked['all_remote_bytes_verified'] is True
    assert checked['transport_receipt_sha256'] == result['receipt_sha256']


def test_draft_receipt_cannot_be_registered_as_release_delivery(science, monkeypatch):
    w = science; p = deepcopy(w['profile']['value']); p['publication_mode'] = 'draft'
    raw = gh.packed(p); w['profile_file'].write_bytes(raw)
    monkeypatch.setenv(gh.PROFILE_SHA_ENV, gh.sha(raw)); profile = gh.load_profile()
    m, content = delivery.manifest(grant(w), profile); delivery._bundle(profile, m, content)
    remote = Remote({**w, 'manifest': m})
    with client(remote) as active:
        result = delivery.publish(w['conn'], w['row'], w['request'], w['authority'], guard=lambda: None, client=active)
    with pytest.raises(ValueError, match='ACTUAL_PUBLICATION_REQUIRED'):
        delivery.validate(w['conn'], w['row'], {'request': w['request'], 'receipt_sha256': result['receipt_sha256']}, w['authority'])


def test_new_delivery_kind_uses_typed_hook_not_generic_signed_boolean(science, monkeypatch):
    w = science
    assert 'release_delivery' in delivery.evidence.KINDS
    monkeypatch.setattr(delivery.evidence, '_imported', lambda *_: {'manifest_digest': 'a' * 64})
    marker = {'typed': True}
    monkeypatch.setattr(delivery, 'validate', lambda *args: marker)
    assert delivery.evidence._validate(w['conn'], w['row'], 'release_delivery', {'request': {}, 'receipt_sha256': 'b' * 64}, w['authority']) is marker
