"""Canonical release bundle/transport bridge; HTTP callers supply stable IDs only.

Improvement, rights, reviewer eligibility and original training custody are
recomputed before transport. This module does not provide an approval upload.
"""
from copy import deepcopy
import json
import math
from pathlib import Path

from services.model_lab import github_release as github
from . import model_lab_campaign_evidence as evidence, model_lab_campaign_results as results
from . import model_lab_campaign_final as final, model_lab_power_registration as power
from . import model_lab_curriculum as core
from .db import digest, now

REQUEST_FIELDS = {'final_evaluation', 'rights_reference', 'review_ids', 'critical_safety_reference'}


def require(value, code):
    if not value: raise ValueError(code)


def authorize(conn, row, payload, authority):
    """Resolve current canonical final result and every pre-publication gate."""
    require(type(payload) is dict and set(payload) == REQUEST_FIELDS, 'DELIVERY_STABLE_REFERENCES_ONLY')
    current = core._find(conn, row['id'], row['workspace_id'])
    require(current['head_epoch'] == row['head_epoch'] and type(row['head_epoch']) is int
            and current.get('is_current') is True,
            'DELIVERY_CURRENT_CAMPAIGN_HEAD_REQUIRED')
    record = evidence._ref(conn, row, payload['final_evaluation'], kinds={'final_evaluation'})
    original = record['content']
    replay = {'run_id': original['run_id'], 'unit_digests': original['unit_digests'],
        'critical_safety_reference': payload['critical_safety_reference'],
        'economics_reference': original['economics']['pricing_reference']}
    if original.get('accepted_cost_exception') is not None:
        replay['exception_reference'] = original['accepted_cost_exception']
    actual = results.final_evaluation(conn, row, replay, authority)
    actual.pop('_attempt_completion', None)
    require(original == {'status': 'verified', **actual}
            and actual['outcome'] == 'improved' and actual['all_release_gates_passed'] is True
            and actual['paired_media_count'] >= 200 and actual['critical_safety']['cases'] >= 300
            and actual['reviewer_count'] >= 3 and actual['quality_qualified'] is True
            and (actual['economics']['within_ten_percent'] is True or actual['accepted_cost_exception'] is not None),
            'DELIVERY_CURRENT_FINAL_GATES_REQUIRED')
    rights_record = evidence._ref(conn, row, payload['rights_reference'], kinds={'release_rights'})
    rights = rights_record['content']
    binding, claims = results.release_approval_binding(conn, row, {
        'approval_record_sha256': rights['approval_record_sha256'], 'candidate_digest': actual['candidate_digest'],
        'evidence_digest': actual['evaluation_digest'], 'scope': 'noncommercial_adapter_redistribution'}, authority)
    power._assessments(conn, row, rights['assessment_ids'], kind='rights', binding=binding)
    require(rights.get('distribution_approved') is True and rights.get('commercial_distribution_approved') is False
            and rights['candidate_digest'] == actual['candidate_digest']
            and rights['final_evaluation_digest'] == actual['evaluation_digest']
            and power._utc(rights['expires_at']) > now(), 'DELIVERY_REDISTRIBUTION_RIGHTS_REQUIRED')
    reviews = power._assessments(conn, row, payload['review_ids'], kind='release', binding=actual['evaluation_digest'])
    require(all(r['reviewer_id'] in actual['independent_reviewer_ids'] for r in reviews), 'DELIVERY_CURRENT_BLINDED_REVIEWERS')
    # The signed legal approval identifies the exact distribution text. A
    # browser path or a generic statement that a license was accepted cannot
    # become the release's LICENSE asset.
    license_doc = evidence._proof(authority, claims['document_sha256'])
    require(type(license_doc) is dict and set(license_doc) == {'schema_version', 'base_revision', 'scope',
        'license_text', 'redistribution_notice'} and license_doc['schema_version'] == 'ltx-release-license-document-v1'
        and license_doc['base_revision'] == core.definitions.POLICY['base_revision']
        and license_doc['scope'] == 'noncommercial_adapter_redistribution'
        and all(type(license_doc[k]) is str and 20 <= len(license_doc[k]) <= 65536
                for k in ['license_text', 'redistribution_notice']), 'DELIVERY_APPROVED_LICENSE_DOCUMENT_REQUIRED')
    bound = final.resolve_final_evaluation(conn, row, actual['run_id'])
    source, attempt = final._source_training(conn, bound['run'], row, bound['selection'])
    dispatch = conn.execute('SELECT * FROM model_lab_campaign_dispatches WHERE action_id=%s AND run_id=%s AND attempt_id=%s',
        (attempt['native_action_id'], source['id'], attempt['id'])).fetchone()
    from services.model_lab import campaign_native
    receipt = campaign_native.verify_host_receipt(dispatch['receipt'], source, attempt)
    require(receipt['adapter_sha256'] == actual['candidate_digest'] and receipt['qualification_only'] is False,
            'DELIVERY_CANONICAL_TRAINING_REQUIRED')
    adapter = Path(dispatch['receipt']['training_directory']) / campaign_native.ADAPTER_FILENAME
    authorization = digest({'campaign_id': row['id'], 'workspace_id': row['workspace_id'], 'head_epoch': row['head_epoch'],
        'final_evaluation': payload['final_evaluation'], 'rights_reference': payload['rights_reference'],
        'review_ids': sorted(payload['review_ids']), 'critical_safety_reference': payload['critical_safety_reference'],
        'rights_binding': binding, 'source_run': source['id'], 'source_attempt': attempt['id'],
        'native_receipt_sha256': dispatch['receipt']['receipt_sha256'], 'license_document_sha256': claims['document_sha256']})
    return {'row': row, 'result': actual, 'adapter': adapter, 'recipe': deepcopy(attempt['config']['native_config']['recipe']),
            'license': license_doc, 'authorization_digest': authorization}


def _public_evaluation(value):
    """Export aggregate evidence; exclude identities, raw media and private paths."""
    endpoints = {}
    for name, item in value['endpoint_results'].items():
        require(type(name) is str and name in {'primary', 'blinded_preference', 'prompt_adherence', 'temporal_stability', 'visual_quality'},
                'DELIVERY_ENDPOINT_SCOPE')
        mean, ci = item['mean'], item['ci95']
        require(type(mean) in {int, float} and math.isfinite(mean) and type(ci) is list and len(ci) == 2
                and all(type(x) in {int, float} and math.isfinite(x) for x in ci), 'DELIVERY_FINITE_PUBLIC_EVALUATION')
        endpoints[name] = {'mean': mean, 'ci95': ci, 'interval_method': item['interval_method'],
                           'independent_scene_groups': len(item['scene_means'])}
    return {'schema_version': 'ltx-public-release-evaluation-v1', 'candidate_sha256': value['candidate_digest'],
        'evaluation_digest': value['evaluation_digest'], 'dataset_digest': value['dataset_digest'],
        'matrix_digest': value['matrix_digest'], 'selection_split': 'validation', 'evaluation_split': 'test',
        'paired_media_count': value['paired_media_count'], 'independent_reviewer_count': value['reviewer_count'],
        'endpoint_results': endpoints, 'critical_safety_cases': value['critical_safety']['cases'],
        'candidate_to_baseline_operating_cost_ratio': value['economics']['candidate_to_baseline_ratio'],
        'operating_cost_exception_used': value['accepted_cost_exception'] is not None,
        'base_weights_included': False, 'raw_dataset_included': False}


def manifest(grant, profile):
    """Server constructs all five roles; callers never supply file paths/names."""
    p = profile['value']; row, result = grant['row'], grant['result']
    from ml.ltx_lab import campaign
    require(campaign.recipe(grant['recipe']) == grant['recipe'], 'DELIVERY_FROZEN_RECIPE_FIELDS')
    adapter = github.read(grant['adapter'], p['max_asset_bytes'])
    require(github.sha(adapter) == result['candidate_digest'], 'DELIVERY_ADAPTER_BYTES_CHANGED')
    base = core.definitions.POLICY['base_revision']
    evaluation = _public_evaluation(result)
    configuration = {'schema_version': 'ltx-public-adapter-configuration-v1', 'base_model': 'Lightricks/LTX-2.5',
        'base_revision': base, 'adapter_sha256': result['candidate_digest'], 'training_recipe': grant['recipe'],
        'matching_base_and_text_encoder_required': True, 'scope': 'noncommercial_adapter_redistribution'}
    card = ('# Tulshe LTX-2.5 adapter\n\nNoncommercial adapter distribution.\n\n'
        'Base: Lightricks/LTX-2.5 at ' + base + '. Base weights and dataset media are not included.\n\n'
        'Adapter SHA256: ' + result['candidate_digest'] + '\n\nEvaluation digest: ' + result['evaluation_digest']
        + '\n\nValidation selected the seed-42 candidate before held-out evaluation. '
        + 'The evaluation uses at least 200 matched pairs, 300 safety cases and three independent reviewers. '
        + 'Results qualify this frozen protocol; they do not establish all face identity, lip sync, long-video '
        + 'coherence, historical accuracy or commercial release rights. See evaluation.json and LICENSE.txt.\n')
    texts = {'configuration': github.packed(configuration), 'model_card': card.encode(),
        'evaluation': github.packed(evaluation), 'license': (grant['license']['license_text'] + '\n\n'
        + grant['license']['redistribution_notice'] + '\n').encode()}
    content = {'adapter': adapter, **texts}
    require(all(len(raw) <= (p['max_asset_bytes'] if role == 'adapter' else 1024**2) for role, raw in content.items()),
            'DELIVERY_PUBLIC_METADATA_CAP')
    tag = 'tulshe-ltx25-' + result['candidate_digest'][:12] + '-' + result['evaluation_digest'][:12]
    m = {'schema_version': github.SCHEMA + '-manifest', 'campaign_id': row['id'], 'workspace_id': row['workspace_id'],
        'head_epoch': row['head_epoch'], 'dataset_digest': result['dataset_digest'], 'candidate_digest': result['candidate_digest'],
        'final_evaluation_digest': result['evaluation_digest'], 'base_revision': base,
        'authorization_digest': grant['authorization_digest'], 'repository': p['repository'],
        'target_commit_sha': p['target_commit_sha'], 'tag_name': tag, 'release_name': tag,
        'assets': [{'role': role, 'name': github.ROLES[role], 'sha256': github.sha(content[role]),
                    'size': len(content[role])} for role in sorted(github.ROLES)]}
    github.validate_manifest(m, p)
    return m, content


def _bundle(profile, m, content):
    root = github.bundle_directory(profile, m)
    if root.exists() or root.is_symlink():
        github.verify_bundle(profile, m)
        return
    root.mkdir(mode=0o700); github.sync(root.parent)
    for role in sorted(content): github.write(root / github.ROLES[role], content[role])
    github.write(root / 'manifest.json', github.packed(m))
    github.verify_bundle(profile, m)


def publish(conn, row, payload, authority, *, guard, observe_only=False, client=None):
    """Local operator/coordinator entry point; never exposed as a path uploader."""
    require(type(observe_only) is bool, 'DELIVERY_OBSERVATION_MODE')
    guard()
    # Missing final evidence or profile must cause zero transport requests.
    grant = authorize(conn, row, payload, authority)
    profile = github.load_profile(); m, content = manifest(grant, profile); _bundle(profile, m, content)
    def current():
        guard()
        return manifest(authorize(conn, row, payload, authority), profile)[0]
    return (github.observe if observe_only else github.submit)(profile, m, current, client=client)


def validate(conn, row, payload, authority):
    """Scientific registrar: authenticate only the original server transport proof."""
    require(type(payload) is dict and set(payload) == {'request', 'receipt_sha256'}, 'DELIVERY_REGISTRATION_SCHEMA')
    grant = authorize(conn, row, payload['request'], authority)
    profile = github.load_profile(); m, _ = manifest(grant, profile)
    claims = github.verify_receipt(profile, m, payload['receipt_sha256'])
    require(claims['published'] is True and profile['value']['publication_mode'] == 'publish',
            'DELIVERY_ACTUAL_PUBLICATION_REQUIRED')
    return {**claims, 'transport_receipt_sha256': payload['receipt_sha256']}
