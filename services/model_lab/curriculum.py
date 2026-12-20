"""Finite curriculum definitions and fail-closed qualification derivation.

These records describe evidence. They do not schedule CUDA work, establish
external rights, expose sealed prompts or allow an agent to mark itself passed.
"""
from copy import deepcopy
import hashlib
import json
import re

SCHEMA = 'ltx-model-lab-curriculum-v1'
SHA = re.compile(r'^[0-9a-f]{64}$')
DATASETS = (
    {'id': 'kubric5d-tiny-v1', 'label': 'Kubric-5D Tiny', 'target': 'Controlled camera movement'},
    {'id': 'multiface-subset-v1', 'label': 'Multiface subset', 'target': 'Reference identity across expressions and viewpoints'},
    {'id': 'dl3dv-selected-v1', 'label': 'Selected DL3DV scenes', 'target': 'Camera behavior on real footage'},
    {'id': 'finevideo-subset-v1', 'label': 'FineVideo subset', 'target': 'Actions, order and scene adherence'},
)
TECHNIQUES = (
    ('T0', 'Baseline and prompt controls'), ('T1', 'Caption quality'),
    ('T2', 'LoRA capacity'), ('T3', 'Trainable modules'),
    ('T4', 'Optimization and regularization'), ('T5', 'Sampling and curriculum'),
    ('T6', 'Temporal and spatial context'), ('T7', 'Native reference conditioning'),
    ('T8', 'Objective and noise sampling'), ('T9', 'Combination and reproducibility'),
)
PREREQUISITES = (
    ('dataset_import', 'Verified source and media import'),
    ('split_audit', 'Grouped splits and leakage audit'),
    ('resource_profile', 'Measured native resource profile'),
    ('baseline', 'Matched production baseline'),
    ('metric_qualification', 'Qualified evaluator and rights'),
    ('matrix_freeze', 'Frozen recipes, cohorts and budgets'),
)
POLICY = {
    'schema_version': SCHEMA, 'plan_version': 'ltx25-sequential-datasets-v1',
    'devices': [0, 4], 'base_revision': '49b093a39c19169a8a81721dcc541e07e945232f',
    'source_revision': 'f0f2f8607189c78a72420b2b63cb1975b5eca179',
    'dataset_order': [row['id'] for row in DATASETS],
    'techniques': [item[0] for item in TECHNIQUES],
    'max_screening_configurations': 24, 'final_training_seed_repetitions': 2,
    'later_dataset_preprocessing_locked': True,
    'distribution_scope': 'noncommercial_research_pending_release_review',
    'native_training_admitted': False,
}


def policy():
    return deepcopy(POLICY)


def _accepted(rows, kind):
    sources = {'dataset_import': 'importer', 'split_audit': 'verifier',
        'resource_profile': 'native_controller', 'baseline': 'native_controller',
        'metric_qualification': 'verifier', 'matrix_freeze': 'verifier',
        'technique_result': 'native_controller', 'final_evaluation': 'verifier',
        'independent_review': 'independent_human', 'distribution_rights': 'release_controller',
        'release_publication': 'release_controller', 'no_release_report': 'verifier'}
    return [row['content'] for row in rows if row['kind'] == kind
            and row.get('source') == sources.get(kind)
            and row['content'].get('status') == 'verified']


def activation_snapshot(rows, *, campaign_id, workspace_id, campaign_config_sha256, runtime, recipe_digests, head_epoch=1):
    """Bind exact existing evidence; this function alone grants no authority.

    Signature/source/profile verification is performed by the local registrar
    and again by the admission fence. Probe receipts can satisfy a resource
    prerequisite but cannot substitute for the qualified full execution proof.
    """
    state = derive(rows)
    if state['closed'] or any(p['status'] != 'completed' for p in state['prerequisites']):
        raise ValueError('ACTIVATION_PREREQUISITES')
    checksum = lambda value: hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    matrix_rows = [r for r in rows if r['kind']=='matrix_freeze' and r['source']=='verifier'
        and r['content'].get('status')=='verified' and r['content'].get('dataset_digest')==state['dataset_manifest_digest']]
    if len(matrix_rows)!=1: raise ValueError('ACTIVATION_MATRIX')
    matrix = matrix_rows[0]['content']
    if type(matrix.get('execution_envelope')) is not dict: raise ValueError('ACTIVATION_RESOURCE_ENVELOPE')
    allowed = {s['recipe_digest'] for s in matrix['comparisons']}
    for comparison in matrix['comparisons']:
        config=comparison.get('native_config')
        if type(config)is dict and config.get('schema_version')=='ltx-campaign-validation-repeat-policy-v1':
            alternatives=config.get('alternatives',{})
            if type(alternatives)is not dict or len(alternatives)!=24:raise ValueError('ACTIVATION_REPEAT_POLICY')
            allowed.update(value['recipe_digest']for value in alternatives.values())
    if (type(recipe_digests) is not list or not recipe_digests or len(recipe_digests)>26
        or any(type(r) is not str or not SHA.fullmatch(r) for r in recipe_digests)
        or len(recipe_digests)!=len(set(recipe_digests)) or not set(recipe_digests)<=allowed):
        raise ValueError('ACTIVATION_RECIPE_SCOPE')
    prerequisite_receipts = {}
    for kind,_ in PREREQUISITES:
        accepted = _accepted(rows,kind)
        if kind=='dataset_import': accepted = [r for r in accepted if r.get('manifest_digest')==state['dataset_manifest_digest']]
        else: accepted = [r for r in accepted if r.get('dataset_digest')==state['dataset_manifest_digest']]
        matched = [row for row in rows if row['kind']==kind and row['content'] in accepted]
        if not matched or any(row.get('content_sha256')!=checksum(row['content']) for row in matched):
            raise ValueError('ACTIVATION_RECEIPT_CHANGED')
        prerequisite_receipts[kind] = sorted(row['content_sha256'] for row in matched)
    return {'schema_version':'ltx-campaign-native-activation-v1','campaign_id':campaign_id,
        'workspace_id':workspace_id,'campaign_config_sha256':campaign_config_sha256,'head_epoch':head_epoch,
        'dataset_digest':state['dataset_manifest_digest'],'matrix_digest':matrix['matrix_digest'],
        'runtime':deepcopy(runtime),'recipe_digests':sorted(recipe_digests),
        'prerequisite_receipts':prerequisite_receipts,
        'resource_envelope_digest':checksum(matrix.get('execution_envelope'))}


def derive(rows):
    """Derive progression only from trusted, typed, immutable server receipts.

    Merely naming all techniques in a receipt is insufficient: a frozen matrix
    enumerates the exact comparison slots, each with its own verified result.
    Missing or blocked comparisons prevent closure, including no-release closure.
    """
    imported = _accepted(rows, 'dataset_import')
    dataset_digest = imported[0].get('manifest_digest') if imported else None
    matrix_rows = [r for r in _accepted(rows, 'matrix_freeze') if r.get('dataset_digest') == dataset_digest
                   and SHA.fullmatch(str(r.get('matrix_digest', '')))]
    matrix = matrix_rows[0] if len(matrix_rows) == 1 else None
    if matrix:
        comparisons = matrix.get('comparisons')
        if (type(comparisons) is not list or not comparisons
            or any(type(s) is not dict or not isinstance(s.get('id'), str)
                   or not s['id'] or type(s.get('techniques')) is not list or not s['techniques']
                   or any(t not in {ident for ident, _ in TECHNIQUES} for t in s['techniques'])
                   or not SHA.fullmatch(str(s.get('recipe_digest', ''))) for s in comparisons)
            or len({s['id'] for s in comparisons}) != len(comparisons)):
            matrix = None
    results = _accepted(rows, 'technique_result')
    result_by_slot = {r.get('comparison_id'): r for r in results}
    techniques = []
    matrix_complete = matrix is not None
    for ident, label in TECHNIQUES:
        slots = [item for item in (matrix or {}).get('comparisons', [])
                 if ident in item.get('techniques', [])]
        matches = [result_by_slot.get(item.get('id')) for item in slots]
        valid_results = [bool(result and result.get('outcome') in {'positive', 'negative'}
            and result.get('matrix_digest') == matrix.get('matrix_digest')
            and result.get('recipe_digest') == item.get('recipe_digest')
            and result.get('dataset_digest') == matrix.get('dataset_digest'))
            for item, result in zip(slots, matches)]
        complete = bool(slots) and all(valid_results)
        blocked = any(row['kind'] == 'technique_result'
            and row['content'].get('status') == 'blocked'
            and row['content'].get('comparison_id') in {s.get('id') for s in slots}
            for row in rows)
        state = 'completed' if complete else 'blocked' if blocked else 'pending'
        matrix_complete = matrix_complete and complete
        techniques.append({'id': ident, 'label': label, 'status': state,
                           'comparisons': len(slots), 'completed_comparisons': sum(valid_results)})
    prerequisites = []
    for kind, label in PREREQUISITES:
        accepted = _accepted(rows, kind)
        if kind == 'matrix_freeze': accepted = [matrix] if matrix else []
        elif kind != 'dataset_import': accepted = [r for r in accepted if r.get('dataset_digest') == dataset_digest]
        blocked = next((row['content'] for row in reversed(rows) if row['kind'] == kind
            and row.get('source') == 'verifier' and row['content'].get('status') == 'blocked'
            and row['content'].get('dataset_digest') == dataset_digest), None)
        prerequisites.append({'id': kind, 'label': label,
            'status': 'completed' if accepted else 'blocked' if blocked else 'pending',
            'reason': None if accepted else blocked.get('reason') if blocked else 'Executed, independently checked evidence is not registered.'})
    state = 'data_ready' if imported else 'planned'
    if imported and next(p for p in prerequisites if p['id']=='baseline')['status']=='completed': state = 'baseline_frozen'
    if imported and matrix: state = 'matrix_running'
    if any(p['status'] == 'blocked' for p in prerequisites): state = 'blocked'
    if matrix_complete and all(p['status'] == 'completed' for p in prerequisites):
        state = 'matrix_complete'
        final = [r for r in _accepted(rows, 'final_evaluation')
                 if r.get('dataset_digest') == dataset_digest
                 and r.get('matrix_digest') == matrix.get('matrix_digest')
                 and SHA.fullmatch(str(r.get('evaluation_digest', '')))]
        if final:
            final = final[0]
            if final.get('outcome') == 'improved':
                state = 'release_blocked'
                reviews = [r for r in _accepted(rows, 'independent_review')if r.get('candidate_digest')==final.get('candidate_digest')]
                rights = [r for r in _accepted(rows, 'distribution_rights')if r.get('candidate_digest')==final.get('candidate_digest')]
                published = [r for r in _accepted(rows, 'release_publication')if r.get('candidate_digest')==final.get('candidate_digest')]
                if (reviews and rights and published and SHA.fullmatch(str(final.get('candidate_digest', '')))
                    and final.get('all_release_gates_passed') is True
                    and all(r.get('independent') is True and r.get('decision') == 'approve'
                        and r.get('blinded') is True and type(r.get('reviewer_count')) is int
                        and r['reviewer_count'] >= 3 for r in reviews)
                    and all(r.get('distribution_approved') is True for r in rights)
                    and all(entry.get('candidate_digest') == final.get('candidate_digest')
                            for entry in [*reviews, *rights, *published])):
                    state = 'closed'
            elif final.get('outcome') in {'no_gain', 'inconclusive'}:
                reports = _accepted(rows, 'no_release_report')
                if any(r.get('final_evaluation_digest') == final.get('evaluation_digest') for r in reports):
                    state = 'closed_no_release'
    return {'state': state, 'closed': state in {'closed', 'closed_no_release'},
            'techniques': techniques, 'prerequisites': prerequisites,
            'matrix_complete': bool(matrix_complete),
            'dataset_manifest_digest': dataset_digest,
            'release_qualified': state == 'closed'}
