"""SELECT-only dependency intake and unsigned requests, never an admission grant.

Configuration presence, eligible accounts and draft requests are deliberately
separate from authenticated evidence. No provider, media or resource probe is
performed by this endpoint.
"""
import os

from . import model_lab_curriculum as core, model_lab_pipeline as pipeline
from .db import digest
from .errors import fail
from services.model_lab import curriculum

SCHEMA = 'ltx-campaign-dependency-intake-v1'
PROTOCOLS = {'physical_v1', 'perceived_camera_v1'}
PROFILE_ENV = {
    'moderation': 'TULSHE_MODEL_LAB_SAFETY_PROFILE',
    'finance': 'TULSHE_MODEL_LAB_ECONOMICS_AUTHORITY_FILE',
    'comparison_bootstrap': 'TULSHE_MODEL_LAB_COMPARISON_BOOTSTRAP_CATALOG_FILE',
    'critical_bootstrap': 'TULSHE_MODEL_LAB_CRITICAL_BOOTSTRAP_CATALOG_FILE',
    'qualification_enrollment': 'TULSHE_MODEL_LAB_QUALIFICATION_ENROLLMENT_CATALOG_FILE',
}


def profile_headers(row, protocol, dataset_digest):
    """Validate only issuer header metadata. This does not validate its evidence."""
    env = ('TULSHE_MODEL_LAB_GROUNDED_ISSUER_FILE' if protocol == 'physical_v1'
           else 'TULSHE_MODEL_LAB_PERCEIVED_ISSUER_FILE')
    issuer = {'state': 'missing', 'header_sha256': None}
    if os.environ.get(env) or os.environ.get(env+'_SHA256'):
        try:
            if protocol == 'physical_v1':
                from .model_lab_grounded_qualification import issuer_profile
            else:
                from .model_lab_perceived_qualification import issuer_profile
            header, checksum = issuer_profile(row)
            if header['dataset_digest'] != dataset_digest:
                raise ValueError('DATASET_SCOPE')
            issuer = {'state': 'header_valid_unverified', 'header_sha256': checksum}
        except (OSError, ValueError, KeyError, TypeError, ImportError):
            issuer = {'state': 'invalid', 'header_sha256': None}
    return {
        'metric_issuer': issuer,
        **{key: {'state': 'configured_unverified' if os.environ.get(env) else 'missing'}
           for key, env in PROFILE_ENV.items()},
        'required_safety': {'state': 'configured_unverified' if (
            os.environ.get('TULSHE_SAFETY_MODE') == 'required'
            and os.environ.get('TULSHE_SAFETY_URL')
            and os.environ.get('TULSHE_SAFETY_TOKEN_FILE')) else 'missing'},
    }


def timing_approvals(conn, snapshot):
    """Reuse canonical human decision checks, bound to current source metadata."""
    source = snapshot.one('official_evaluation_import')
    if not source:
        return False
    ids = conn.execute("SELECT id FROM model_lab_campaign_assessments WHERE campaign_id=%s AND workspace_id=%s AND head_epoch=%s AND kind='source_timing' AND evidence_digest=%s ORDER BY id LIMIT 33",
                       (snapshot.row['id'],snapshot.row['workspace_id'],snapshot.row['head_epoch'],source['content_sha256'])).fetchall()
    from .model_lab_power_registration import _assessments
    try:
        _assessments(conn,snapshot.row,[r['id'] for r in ids],kind='source_timing',binding=source['content_sha256'])
        return True
    except (ValueError,KeyError,TypeError):
        return False


def assemble(snapshot, known, profiles, accounts, protocol, source_sha256, source_timing_approved=False):
    from . import model_lab_endpoint_protocol as endpoints
    from .model_lab_grounded_qualification import require_input_shapes, CAMPAIGN_INPUT_SHAPES
    row = snapshot.row
    refs = lambda kind: [{'evidence_id': r['id'], 'digest': r['content_sha256']}
                         for r in snapshot.matching(kind)]
    requirements = []

    def need(ident, owner, description, kinds=(), ready=False):
        evidence = [ref for kind in kinds for ref in refs(kind)]
        requirements.append({'id': ident, 'owner': owner, 'description': description,
                             'state': 'registered_current' if ready else 'missing',
                             'evidence': evidence})

    reviews = snapshot.reviews
    source_ok = reviews['approve'] >= 3 and not reviews['reject'] and not reviews['needs_correction']
    need('source_reviews', 'independent_reviewers',
         'Three current-packet independent human approvals; unresolved objections require correction.', ready=source_ok)
    need('source_independence', 'independent_reviewers',
         'Independent source-independence assessments and typed source/design records.',
         ('split_audit', 'statistical_design_review'),
         bool(snapshot.one('split_audit') and snapshot.one('statistical_design_review')))
    need('source_timing', 'independent_reviewers',
         'Three canonical independent timing approvals bound to the current validation-source digest.',
         ('official_evaluation_import',), source_timing_approved)
    metric = snapshot.one('metric_qualification')
    content = (metric or {}).get('content', {})
    proposed = endpoints.PHYSICAL if protocol == 'physical_v1' else endpoints.PERCEIVED
    metric_selected = endpoints.qualified(content) and endpoints.primary(content) == proposed
    need('qualified_scoring', 'independent_issuer',
         'Qualify the selected metric using original observations, blind independent judges and the approved protocol.',
         ('metric_qualification',), metric_selected)
    shapes_qualified = False
    if metric_selected:
        try:
            require_input_shapes(content, CAMPAIGN_INPUT_SHAPES)
            shapes_qualified = True
        except (ValueError,KeyError,TypeError):
            pass
    need('native_input_coverage', 'independent_issuer',
         'Genuine qualification must cover private pairs, baseline-only, protected safety and final-heldout input shapes.',
         ('metric_qualification',), shapes_qualified)
    for ident, kinds, owner, text in [
        ('engineering_calibration', ('engineering_calibration', 'budget_calibration'), 'operator',
         'Complete authenticated comparison and critical-case engineering calibration.'),
        ('actual_costs', ('operating_cost_qualification',), 'finance',
         'Supply approved actual pricing and authenticated usage; credits and elapsed time are not USD cost.'),
        ('powered_cohort', ('power_design',), 'independent_statistician',
         'Approve the endpoint, effect size, uncertainty, multiplicity, independent-group cohort and compute budget.'),
        ('funded_budget', ('campaign_budget',), 'finance',
         'Approve the complete bounded campaign budget and its authenticated funding scope.'),
        ('safety_evaluation', ('critical_safety_evaluation_record',), 'moderation_provider',
         'Configure qualified required moderation and approve the genuine critical-case inventory.'),
        ('campaign_activation', ('matrix_freeze',), 'operator',
         'Freeze the approved matrix and obtain current bounded activation after all dependencies validate.'),
    ]:
        need(ident, owner, text, kinds, all(snapshot.one(kind) for kind in kinds))
    source_inventory = None if known is None else {
        'publisher_validation_groups': known.publisher_validation_groups,
        'reserved_qualification_groups': known.reserved_qualification_groups,
        'available_validation_tuning_groups': len(known.validation_groups),
        'final_publisher_groups': len(known.final_groups),
        'evidence_digests': list(known.evidence_sha256),
        'media_opened': False, 'source_independence_verified': False,
    }
    scope = {'workspace_id': row['workspace_id'], 'campaign_id': row['id'],
             'head_epoch': row['head_epoch'], 'dataset_id': row['dataset_id'],
             'dataset_digest': snapshot.state.get('dataset_manifest_digest'),
             'source_sha256': source_sha256, 'proposed_method_protocol': protocol,
             'proposed_primary_endpoint': 'perceived_camera_adherence' if protocol == 'perceived_camera_v1' else 'camera_compliance'}
    unsigned = {'schema_version': SCHEMA+'-unsigned-request', 'scope': scope,
                'source_inventory': source_inventory, 'requirements': requirements,
                'unprovided_inputs': {
                    'approved_protocol_records': None, 'independent_human_records': None,
                    'issuer_profile_location': None, 'moderation_profile_location': None,
                    'actual_pricing_and_usage_location': None, 'funding_approval_location': None,
                    'operator_activation_location': None,
                },
                'approval_granted': False, 'registration_payload': False,
                'instructions': 'Provide genuine records through their existing typed registrars. This unsigned request cannot authorize work or register evidence.'}
    return {'schema_version': SCHEMA, 'scope': scope, 'profiles': profiles,
            'source_reviews': {key: reviews[key] for key in ('approve','reject','needs_correction')},
            'eligible_other_accounts': accounts, 'accounts_are_independent_people': False,
            'assessment_submitter_counts': snapshot.assessment_counts,
            'source_inventory': source_inventory, 'requirements': requirements,
            'unsigned_request': unsigned, 'unsigned_request_sha256': digest(unsigned),
            'admission_granted': False, 'providers_probed': False,
            'dataset_media_read': False, 'resources_observed': False,
            'notice': 'Registered metadata and profile headers do not grant execution. Admission revalidates all original evidence and current resource safety.'}


def get(conn, request, campaign_id, method_protocol='physical_v1'):
    if method_protocol not in PROTOCOLS:
        fail(400, 'model_lab_method_protocol', 'Choose an explicitly supported measurement protocol.')
    from . import model_lab_campaigns as campaigns, model_lab_campaign_evidence as evidence
    from . import model_lab_planning_preview as planning
    _, workspace = pipeline.readonly_scope(conn, request)
    row = core._find(conn, campaign_id, workspace['id'], lock=False)
    core.require_current(conn, row, lock=False)
    receipts = core._receipts(conn, row['id']); state = curriculum.derive(receipts)
    snapshot = pipeline.collect(conn, row, receipts, state, campaigns._source_reviews(conn, row))
    accounts = conn.execute("SELECT count(*) n FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.user_id<>%s AND m.role IN('owner','admin','editor') AND u.deleted_at IS NULL",
                            (row['workspace_id'], row['operator_id'])).fetchone()['n']
    return assemble(snapshot, planning.inventory(conn, row), profile_headers(row, method_protocol, state.get('dataset_manifest_digest')),
                    accounts, method_protocol, evidence.source_digest(), timing_approvals(conn,snapshot))
