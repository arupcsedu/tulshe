"""External-issuer qualification of executable annotation-assisted endpoints.

This is a separate issuer path, not a source/quality-review target and not an
automatic vision model. A server-timed original preregistration, authenticated
native decode receipts, distinct current measurement/reference humans and an
external approved applicability decision are all required. Missing inputs fail.
Only hashes and provenance enter scientific records; annotation proofs stay in
the existing private proof store. No media or provider access occurs here.
"""
import base64
import hashlib
import os
from pathlib import Path

from .db import digest, jsonb, uid, now
from . import model_lab_curriculum as core

SCHEMA = 'ltx-grounded-metric-qualification-v1'
PREREG = 'ltx-grounded-metric-preregistration-v2'
EXECUTION = 'ltx-grounded-canonical-execution-v1'
ENV = 'TULSHE_MODEL_LAB_GROUNDED_ISSUER_FILE'
SUPPORTED_INPUT_SHAPES = ['canonical_private_pair']
CAMPAIGN_INPUT_SHAPES = ['canonical_private_pair','canonical_baseline_only','canonical_safety_case','canonical_final_heldout']


def require(value, code):
    if not value: raise ValueError('GROUNDED_QUALIFICATION_'+code)


def require_input_shapes(certificate,required_shapes):
    """Closed executable applicability, before scientific admission/spend."""
    if certificate.get('schema_version')=='ltx-perceived-camera-metric-qualification-v1':
        from .model_lab_perceived_qualification import require_input_shapes as perceived
        return perceived(certificate,required_shapes)
    if certificate.get('execution_mode')!='annotation_assisted':return
    require(certificate.get('supported_input_shapes')==SUPPORTED_INPUT_SHAPES,'SUPPORTED_INPUT_SHAPES_REQUIRED')
    require(type(required_shapes) in {list,tuple} and required_shapes
        and set(required_shapes)<=set(SUPPORTED_INPUT_SHAPES),'SCIENTIFIC_INPUT_SHAPE_NOT_SUPPORTED')


def _methods():
    from ml.ltx_lab import grounded_scoring as methods, scoring_study as study
    root = Path(__file__).resolve().parents[2]
    for module in [methods, study]:
        require(Path(module.__file__).resolve() == root/(module.__name__.replace('.', '/')+'.py'), 'METHOD_ORIGIN')
    return methods, study


def source_digest():
    methods, study = _methods()
    return digest({'sources': methods.source_pins(), 'method_policy': methods.POLICY,
                   'study_policy': study.POLICY})


def _timestamp(value):
    from .model_lab_campaigns import _timestamp as parse
    return parse(value)


def _active(conn, row, ident):
    require(core.ID.fullmatch(str(ident)), 'HUMAN_ID')
    require(conn.execute('''SELECT 1 FROM users u JOIN memberships m ON m.user_id=u.id
        WHERE u.id=%s AND u.deleted_at IS NULL AND m.workspace_id=%s
        AND m.role IN ('owner','admin','editor')''', (ident, row['workspace_id'])).fetchone(), 'CURRENT_HUMAN_MEMBERSHIP')


def _signature(envelope, public_key):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from ml.ltx_lab.spec import packed
    require(type(envelope) is dict and set(envelope) == {'algorithm','claims','signature'}
        and envelope['algorithm'] == 'Ed25519' and type(envelope['claims']) is dict, 'SIGNATURE_SCHEMA')
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True)).verify(
            base64.b64decode(envelope['signature'], validate=True), packed(envelope['claims']))
    except Exception as error:
        raise ValueError('GROUNDED_QUALIFICATION_SIGNATURE') from error
    return envelope['claims']


def issuer_profile(row):
    """Operator-installed approval is pinned separately from any proof JSON."""
    path = os.environ.get(ENV); pin = os.environ.get(ENV+'_SHA256')
    require(path and pin, 'APPROVED_EXTERNAL_ISSUER_UNAVAILABLE')
    value, observed = core._private_record(path)
    require(observed == pin, 'ISSUER_EXTERNAL_PIN')
    fields = {'schema_version','workspace_id','campaign_id','head_epoch','dataset_digest',
        'source_digest','issuer_id','issuer_public_key','measurement_observers','reference_judges',
        'exposure_inventory_sha256','geometry_protocol_sha256','runtime','supported_evaluation_manifests','supported_settings',
        'valid_from','expires_at'}
    require(type(value) is dict and set(value) == fields and value['schema_version'] == SCHEMA+'-issuer'
        and value['workspace_id'] == row['workspace_id'] and value['campaign_id'] == row['id']
        and value['head_epoch'] == row['head_epoch'] and value['source_digest'] == source_digest()
        and core.ID.fullmatch(str(value['issuer_id']))
        and _timestamp(value['valid_from']) <= now() < _timestamp(value['expires_at']), 'ISSUER_SCOPE')
    methods, _ = _methods()
    require(all(type(value[key]) is str and methods.SHA.fullmatch(value[key])
        for key in ['dataset_digest','exposure_inventory_sha256','geometry_protocol_sha256']), 'ISSUER_DIGESTS')
    for key in ['measurement_observers','reference_judges']:
        require(type(value[key]) is dict and 1 <= len(value[key]) <= 32
            and all(methods.identity(x) for x in value[key]), 'ISSUER_HUMAN_ROSTER')
    require(len(value['reference_judges']) >= 3
        and not set(value['measurement_observers']) & set(value['reference_judges'])
        and value['issuer_id'] not in set(value['measurement_observers']) | set(value['reference_judges']), 'ISSUER_ROLE_SEPARATION')
    keys = [value['issuer_public_key'], *value['measurement_observers'].values(), *value['reference_judges'].values()]
    try: decoded = [base64.b64decode(k, validate=True) for k in keys]
    except Exception as error: raise ValueError('GROUNDED_QUALIFICATION_ISSUER_KEYS') from error
    require(all(len(k) == 32 for k in decoded) and len(set(decoded)) == len(decoded), 'ISSUER_DISTINCT_KEYS')
    for key in ['supported_evaluation_manifests','supported_settings']:
        require(type(value[key]) is list and 1 <= len(value[key]) <= 32
            and len(set(value[key])) == len(value[key])
            and all(methods.SHA.fullmatch(str(v)) for v in value[key]), 'ISSUER_APPLICABILITY')
    require(type(value['runtime']) is dict and value['runtime'].get('python') == '3.12'
        and value['runtime'].get('numpy') == '2.2.6' and value['runtime'].get('opencv') == '4.12.0'
        and set(value['runtime']) == {'python','numpy','opencv','python_executable_sha256','numpy_native_sha256','opencv_native_sha256'}
        and all(methods.SHA.fullmatch(str(value['runtime'][k])) for k in
            ['python_executable_sha256','numpy_native_sha256','opencv_native_sha256']), 'ISSUER_RUNTIME')
    return value, observed


def _source_groups(row, imported, groups):
    methods, _ = _methods()
    require(type(imported) is dict and imported.get('official_split') == 'validation'
        and type(imported.get('dataset_digest')) is str
        and imported.get('dataset_digest') == row.get('_dataset_digest', imported.get('dataset_digest'))
        and methods.SHA.fullmatch(str(imported.get('manifest_digest')))
        and type(imported.get('source_fingerprints')) is dict
        and imported.get('group_ids') == sorted(imported['source_fingerprints'])
        and len(set(imported['source_fingerprints'].values())) == len(imported['group_ids'])
        and all(methods.SHA.fullmatch(str(v)) for v in imported['source_fingerprints'].values()), 'CURRENT_VALIDATION_SOURCE_IDENTITY')
    require(type(groups) is list and groups == sorted(set(groups)) and groups
        and set(groups) <= set(imported['group_ids']), 'FINITE_VALIDATION_GROUPS')
    return {g: imported['source_fingerprints'][g] for g in groups}


def require_unreserved_groups(conn, row, imported, group_ids):
    """Forward guard: typed validation content, canonical source identities.

    A missing/stale migration is an error, not permission to skip reservations.
    Renaming group IDs or changing training/import manifests cannot change the
    UNIQUE workspace/source reservation authority. Dataset is provenance only.
    """
    selected = _source_groups(row, imported, group_ids)
    values = conn.execute('''SELECT source_fingerprint FROM model_lab_metric_reserved_groups
        WHERE workspace_id=%s AND source_fingerprint=ANY(%s)''',
        (row['workspace_id'], list(selected.values()))).fetchall()
    require(not values, 'QUALIFICATION_SOURCE_RESERVED_NOT_TUNING')
    return selected


def filter_unreserved_groups(conn,row,imported):
    """Metadata-only availability; no locks, pixels, scores or native imports."""
    selected=_source_groups(row,imported,imported['group_ids'])
    rows=conn.execute('''SELECT source_fingerprint FROM model_lab_metric_reserved_groups
        WHERE workspace_id=%s AND source_fingerprint=ANY(%s)''',(row['workspace_id'],list(selected.values()))).fetchall()
    reserved={r['source_fingerprint'] for r in rows}
    eligible=sorted(g for g,source in selected.items() if source not in reserved)
    return {'group_ids':eligible,'publisher_groups':len(selected),'reserved_qualification_groups':len(selected)-len(eligible),
        'available_tuning_groups':len(eligible)}


def validation_import(conn, row, manifest_digest):
    """Resolve an existing typed import; never invent a source namespace."""
    from . import model_lab_campaign_evidence as evidence
    _,authority_sha=evidence._authority()
    records = conn.execute('''SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND workspace_id=%s
        AND head_epoch=%s AND kind='official_evaluation_import' AND content->>'manifest_digest'=%s
        AND authority_sha256=%s ORDER BY id LIMIT 257''',
        (row['id'],row['workspace_id'],row['head_epoch'],manifest_digest,authority_sha)).fetchall()
    require(1<=len(records)<=256,'CURRENT_TYPED_VALIDATION_IMPORT_REQUIRED')
    contents=[]
    for record in records:
        typed=evidence._ref(conn,row,{'evidence_id':record['id'],'digest':record['content_sha256']},kinds={'official_evaluation_import'})
        require(typed['authority_sha256']==authority_sha and digest(typed['content'])==typed['content_sha256'],
            'CURRENT_TYPED_VALIDATION_IMPORT_REQUIRED')
        contents.append(typed['content'])
    require(len({digest(content) for content in contents})==1,'AMBIGUOUS_CURRENT_VALIDATION_IMPORT')
    content=contents[0]
    require(content['official_split'] == 'validation', 'VALIDATION_NAMESPACE_REQUIRED')
    return content


def _prior_source_inventory(conn, row, imported):
    """Only metadata: exact source lookup, no test/archive/pixel access."""
    imports = conn.execute('''SELECT content,content_sha256 FROM model_lab_scientific_records
        WHERE workspace_id=%s AND kind='official_evaluation_import' AND content->>'official_split'='validation' ''',
        (row['workspace_id'],)).fetchall()
    namespaces = {imported['manifest_digest']:imported['source_fingerprints']}
    training_digests={imported['dataset_digest']}
    for item in imports:
        content = item['content']; require(digest(content) == item['content_sha256'], 'PRIOR_IMPORT_CHANGED')
        _source_groups(dict(row,_dataset_digest=content['dataset_digest']),content,content['group_ids'])
        training_digests.add(content['dataset_digest'])
        known = namespaces.setdefault(content['manifest_digest'],content['source_fingerprints'])
        require(known == content['source_fingerprints'], 'PRIOR_IMPORT_NAMESPACE_CHANGED')
    fingerprints = set(); provenance = []; training_sources={}
    def resolve_groups(group_ids, namespace, *, known_exposure):
        if not group_ids: return
        if namespace in training_digests:
            known_validation_ids=set().union(*(set(v) for v in namespaces.values()))
            require(not set(group_ids)&known_validation_ids,'TRAINING_NAMESPACE_CANNOT_ALIAS_OFFICIAL_VALIDATION_GROUP')
            if namespace not in training_sources:training_sources[namespace]=_training_source_groups(conn,row,namespace)
            source=training_sources[namespace]
            require(set(group_ids)<=set(source),'PRIOR_TRAINING_SOURCE_GROUP_UNRESOLVED')
            fingerprints.update(source[g] for g in group_ids)
            return
        require(namespace in namespaces or not known_exposure, 'PRIOR_SOURCE_NAMESPACE_UNRESOLVED')
        if namespace not in namespaces: return
        source = namespaces[namespace]
        require(set(group_ids) <= set(source), 'PRIOR_SOURCE_GROUP_UNRESOLVED')
        fingerprints.update(source[g] for g in group_ids)
    parents = conn.execute('''SELECT id,config,config_sha256 FROM model_lab_experiments
        WHERE workspace_id=%s AND operation='production_evaluation' AND (status<>'queued'
        OR EXISTS(SELECT 1 FROM model_lab_agent_calls a WHERE a.experiment_id=model_lab_experiments.id)
        OR EXISTS(SELECT 1 FROM jobs j WHERE j.payload->'model_lab_production_context'->>'experiment_id'=model_lab_experiments.id))''',
        (row['workspace_id'],)).fetchall()
    for item in parents:
        cfg = item['config']
        require(digest(cfg) == item['config_sha256'], 'PRIOR_PARENT_CHANGED')
        sample = cfg.get('production',{}).get('evaluation_sample')
        if sample:
            namespace = sample.get('source_manifest_digest')
            resolve_groups([sample['sample_id'].split('-')[0]],namespace,known_exposure=True)
        elif cfg.get('production',{}).get('campaign_scope'):
            # Campaign comparison source comes from its immutable run config.
            run_id = cfg['production']['campaign_scope'].get('run_id')
            run = conn.execute('SELECT config FROM model_lab_campaign_runs WHERE id=%s AND workspace_id=%s',
                (run_id,row['workspace_id'])).fetchone()
            require(run and 'validation_cohort' in run['config'], 'PRIOR_CAMPAIGN_SOURCE_UNRESOLVED')
            ref = run['config']['validation_cohort']['official_import']
            record = conn.execute('SELECT content,content_sha256 FROM model_lab_scientific_records WHERE id=%s AND workspace_id=%s',
                (ref['evidence_id'],row['workspace_id'])).fetchone()
            require(record and digest(record['content']) == record['content_sha256'] == ref['digest'], 'PRIOR_CAMPAIGN_IMPORT_CHANGED')
            resolve_groups(run['config']['validation_cohort']['group_ids'],record['content']['manifest_digest'],known_exposure=True)
        else:
            # Older source-less engineering parents cannot be silently relabelled
            # as fresh validation. The approved exposure audit must identify them.
            require(not cfg.get('evaluation',{}).get('samples'), 'PRIOR_PARENT_SOURCE_NAMESPACE_UNRESOLVED')
        provenance.append({'kind':'parent','id':item['id'],'sha256':item['config_sha256']})
    records = conn.execute('''SELECT id,content,content_sha256 FROM model_lab_scientific_records
        WHERE workspace_id=%s AND kind IN ('power_design','matrix_freeze','engineering_calibration','budget_calibration','validation_measurements')''',
        (row['workspace_id'],)).fetchall()
    def walk(value, namespace=None):
        if type(value) is dict:
            namespace = value.get('official_evaluation_manifest_digest',value.get('evaluation_manifest_digest',
                value.get('source_manifest_digest',namespace)))
            if type(value.get('official_import')) is dict:
                ref = value['official_import']
                record = conn.execute('SELECT content,content_sha256 FROM model_lab_scientific_records WHERE id=%s AND workspace_id=%s',
                    (ref['evidence_id'],row['workspace_id'])).fetchone()
                require(record and digest(record['content']) == record['content_sha256'] == ref['digest'], 'PRIOR_SCIENCE_IMPORT_CHANGED')
                namespace = record['content']['manifest_digest']
            direct = []
            for key in ['group_id','source_group_id']:
                if type(value.get(key)) is str: direct.append(value[key])
            for key in ['group_ids','validation_group_ids']:
                if type(value.get(key)) is list: direct.extend(value[key])
            resolve_groups(direct,namespace,known_exposure=bool(direct))
            for key, child in value.items():
                if key not in {'official_import','source_fingerprints'}: walk(child,namespace)
        elif type(value) is list:
            for child in value: walk(child,namespace)
    for item in records:
        require(digest(item['content']) == item['content_sha256'], 'PRIOR_SCIENCE_CHANGED')
        walk(item['content']); provenance.append({'kind':'science','id':item['id'],'sha256':item['content_sha256']})
    return {'source_fingerprints':sorted(fingerprints),'canonical_metadata':sorted(provenance,key=lambda x:(x['kind'],x['id']))}


def _training_source_groups(conn,row,manifest_digest):
    """Read authenticated training namespace membership from metadata only."""
    from . import model_lab_campaign_evidence as evidence,model_lab_cohorts as cohorts
    from ml.ltx_lab.campaign_inputs import metadata_records
    authority,_=evidence._authority();roots=authority.get('dataset_roots',{})
    require(roots.get('training')==str(core._dataset_root()),'PRIOR_TRAINING_ROOT_AUTHORITY')
    receipts=conn.execute('''SELECT r.content,r.content_sha256 FROM model_lab_curriculum_receipts r
        JOIN model_lab_campaigns c ON c.id=r.campaign_id WHERE c.workspace_id=%s AND c.dataset_id=%s
        AND r.kind='dataset_import' AND r.source='importer' AND r.content->>'manifest_digest'=%s''',
        (row['workspace_id'],row['dataset_id'],manifest_digest)).fetchall()
    require(receipts and len(receipts)<=256 and all(digest(r['content'])==r['content_sha256']
        and r['content'].get('status')=='verified' for r in receipts),'AUTHENTIC_TRAINING_IMPORT_NAMESPACE_REQUIRED')
    paths=cohorts._manifest_paths(core._dataset_root())
    require(manifest_digest in paths,'PRIOR_TRAINING_MANIFEST_UNAVAILABLE')
    manifest,import_id=paths[manifest_digest]
    require(manifest['dataset_id']==row['dataset_id'],'PRIOR_TRAINING_DATASET_NAMESPACE')
    records=metadata_records(core._dataset_root(),import_id,manifest_digest)
    groups={}
    for record in records:
        require(record['split'] in {'train','validation'},'NO_TEST_SOURCE_READ')
        group=record['group_id'];fingerprint=record['provenance']['metadata_sha256']
        require(group not in groups or groups[group]==fingerprint,'PRIOR_TRAINING_SOURCE_CHANGED')
        groups[group]=fingerprint
    require(groups and all(core.definitions.SHA.fullmatch(str(v)) for v in groups.values()),'PRIOR_TRAINING_SOURCE_FINGERPRINTS')
    return groups


def _canonical_parent_before_work(conn, row, case, manifest_digest):
    parent = conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s FOR UPDATE',
        (case['experiment_id'], row['workspace_id'])).fetchone()
    require(parent and parent['status'] == 'queued' and not parent['cancel_requested']
        and parent.get('operation') == 'production_evaluation' and parent['attempt'] == 0
        and parent['config_sha256'] == case['experiment_config_sha256'] == digest(parent['config']), 'ORIGINAL_QUEUED_PARENT_REQUIRED')
    cfg = parent['config']; production = cfg['production']; samples = cfg['evaluation']['samples']
    source_sample = production.get('evaluation_sample')
    require(production['campaign_id'] == row['id'] and production['head_epoch'] == row['head_epoch']
        and cfg['dataset']['digest'] == case['dataset_sha256'] and len(samples) == 1
        and samples[0]['id'] == case['sample_id'] and samples[0]['seed'] == case['seed']
        and samples[0]['prompt_digest'] == case['prompt_sha256']
        and cfg['evaluation']['settings_digest'] == case['settings_sha256']
        and case['group_id'] == case['sample_id'].split('-')[0]
        and type(source_sample) is dict and source_sample.get('source_manifest_digest') == manifest_digest
        and source_sample.get('sample_id') == case['sample_id'] and source_sample.get('seed') == case['seed'], 'ORIGINAL_QUEUED_SCOPE')
    require(not conn.execute('SELECT 1 FROM model_lab_agent_calls WHERE experiment_id=%s LIMIT 1', (parent['id'],)).fetchone()
        and not conn.execute('SELECT 1 FROM jobs WHERE payload->\'model_lab_production_context\'->>\'experiment_id\'=%s LIMIT 1', (parent['id'],)).fetchone(), 'ORIGINAL_NO_PRIOR_AGENT_OR_NATIVE_JOBS')
    return parent


def preregister(conn, row, payload, authority):
    """Trusted local adapter only; call inside the campaign admission transaction.

    Root must keep these queued parents paused until this immutable transaction
    commits. This API does not create parents, start agents or approve funding.
    """
    from . import model_lab_campaign_evidence as evidence
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],)).fetchone()
    row = core._find(conn,row['id'],row['workspace_id'])
    core.require_current(conn,row)
    methods, study = _methods(); issuer, issuer_sha = issuer_profile(row)
    require(issuer['dataset_digest'] == evidence._imported(conn,row)['manifest_digest'], 'CURRENT_TRAINING_DATASET_REQUIRED')
    require('metric_qualification' in authority.get('allowed_kinds',[]) and authority.get('public_key') not in
        [issuer['issuer_public_key'],*issuer['measurement_observers'].values(),*issuer['reference_judges'].values()],
        'SEPARATE_APPROVED_ISSUER_AUTHORITY_REQUIRED')
    require(type(payload) is dict and set(payload) == {'protocol_sha256','official_import'}, 'PREREG_PAYLOAD')
    imported = evidence._ref(conn, row, payload['official_import'], kinds={'official_evaluation_import'})['content']
    require(imported['dataset_digest'] == issuer['dataset_digest']
        and imported['manifest_digest'] in issuer['supported_evaluation_manifests'], 'PREREG_DATASET')
    protocol = _signature(evidence._proof(authority, payload['protocol_sha256']), issuer['issuer_public_key'])
    fields = {'schema_version','campaign_id','workspace_id','head_epoch','operator_id','dataset_sha256',
        'evaluation_manifest_sha256','method_source_sha256','method_policy_sha256','study_policy_sha256',
        'runtime','calibration_groups','assessment_groups','cases','exposure_inventory_sha256','issued_at','expires_at'}
    require(set(protocol) == fields and protocol['schema_version'] == PREREG
        and protocol['campaign_id'] == row['id'] and protocol['workspace_id'] == row['workspace_id']
        and protocol['head_epoch'] == row['head_epoch'] and protocol['operator_id'] == row['operator_id']
        and protocol['dataset_sha256'] == imported['dataset_digest']
        and protocol['evaluation_manifest_sha256'] == imported['manifest_digest']
        and protocol['method_source_sha256'] == methods.source_pins()
        and protocol['method_policy_sha256'] == methods.digest(methods.POLICY)
        and protocol['study_policy_sha256'] == methods.digest(study.POLICY)
        and protocol['runtime'] == issuer['runtime']
        and protocol['exposure_inventory_sha256'] == issuer['exposure_inventory_sha256']
        and _timestamp(protocol['issued_at']) <= now() < _timestamp(protocol['expires_at']), 'PREREG_FROZEN_SCOPE')
    _active(conn, row, row['operator_id']); _active(conn, row, issuer['issuer_id'])
    for key, minimum in [('calibration_groups', study.POLICY['minimum_calibration_groups']),
                         ('assessment_groups', study.POLICY['minimum_assessment_groups'])]:
        require(type(protocol[key]) is list and len(protocol[key]) >= minimum, 'PREREG_GROUP_MINIMUM')
        _source_groups(row, imported, protocol[key])
    selected = sorted(protocol['calibration_groups']+protocol['assessment_groups'])
    require(len(set(selected)) == len(selected) < len(imported['group_ids']), 'PREREG_DISJOINT_FINITE_SUBSET')
    sources = require_unreserved_groups(conn, row, imported, selected)
    grants = conn.execute('SELECT id,config,config_sha256 FROM model_lab_comparison_bootstraps WHERE workspace_id=%s',
        (row['workspace_id'],)).fetchall()
    for grant in grants:
        config = grant['config']; require(digest(config) == grant['config_sha256'], 'PRIOR_ENGINEERING_GRANT_CHANGED')
        require(type(config.get('inputs')) is dict and type(config['inputs'].get('dataset_digest')) is str,
            'PRIOR_ENGINEERING_GRANT_SCHEMA')
        previous = config['inputs'].get('validation_source_fingerprints')
        require(type(previous) is dict and previous and all(methods.SHA.fullmatch(str(v)) for v in previous.values()),
            'PRIOR_ENGINEERING_SOURCE_IDENTITY_REQUIRED')
        require(not set(previous.values()) & set(sources.values()), 'PRIOR_ENGINEERING_SOURCE_ALREADY_RESERVED')
    inventory = _signature(evidence._proof(authority, issuer['exposure_inventory_sha256']), issuer['issuer_public_key'])
    require(set(inventory) == {'schema_version','workspace_id','dataset_digest','source_fingerprints','canonical_inventory_sha256','issued_at','expires_at'}
        and inventory['schema_version'] == PREREG+'-prior-exposure' and inventory['workspace_id'] == row['workspace_id']
        and inventory['dataset_digest'] == imported['dataset_digest']
        and type(inventory['source_fingerprints']) is list
        and all(methods.SHA.fullmatch(str(v)) for v in inventory['source_fingerprints'])
        and methods.SHA.fullmatch(str(inventory['canonical_inventory_sha256']))
        and not set(inventory['source_fingerprints']) & set(sources.values())
        and _timestamp(inventory['issued_at']) <= now() < _timestamp(inventory['expires_at']), 'PREREG_FRESH_EXTERNAL_EXPOSURE_INVENTORY')
    canonical_inventory = _prior_source_inventory(conn,row,imported)
    known_sources = set(canonical_inventory['source_fingerprints'])
    require(inventory['canonical_inventory_sha256'] == digest(canonical_inventory)
        and known_sources <= set(inventory['source_fingerprints'])
        and not known_sources & set(sources.values()), 'PREREG_CANONICAL_PRIOR_EXPOSURE')
    cases = protocol['cases']; require(type(cases) is list and 1 <= len(cases) <= study.POLICY['maximum_cases'], 'PREREG_CASES')
    ids = set(); case_groups = {'calibration':set(),'assessment':set()}
    for case in cases:
        require(type(case) is dict and set(case) == {'id','sample_id','group_id','seed','variant',
            'dataset_sha256','prompt_sha256','prompt_plan_sha256','settings_sha256','split','control'}
            and methods.identity(case['id']) and case['id'] not in ids
            and case['split'] in case_groups and case['group_id'] in protocol[case['split']+'_groups']
            and case['variant'] in {'baseline','candidate'} and type(case['seed']) is int
            and case['dataset_sha256'] == imported['dataset_digest']
            and case['settings_sha256'] in issuer['supported_settings']
            and all(methods.SHA.fullmatch(str(case[k])) for k in ['prompt_sha256','prompt_plan_sha256','settings_sha256'])
            and case['control'] in study.CONTROLS | {'ordinary_generated_video'}, 'PREREG_CASE_BINDING')
        ids.add(case['id']); case_groups[case['split']].add(case['group_id'])
    require(all(case_groups[k] == set(protocol[k+'_groups']) for k in case_groups), 'PREREG_COMPLETE_GROUPS')
    require(study.layout_feasibility(protocol['calibration_groups'],protocol['assessment_groups'],cases)['feasible'],
        'PREREG_ATTAINABLE_COVERAGE_AND_CONTROL_LAYOUT_REQUIRED')
    ident = uid('metric_prereg')
    # No raw signatures, public keys, private paths or annotation content here.
    content = {'schema_version': PREREG, 'protocol': protocol, 'protocol_sha256': payload['protocol_sha256'],
        'official_import': payload['official_import'], 'source_fingerprints': sources,
        'canonical_prior_exposure_digest': digest(canonical_inventory),
        'remaining_unreserved_tuning_groups': sorted(set(imported['group_ids'])-set(selected))}
    conn.execute('''INSERT INTO model_lab_metric_preregistrations
        (id,workspace_id,campaign_id,head_epoch,operator_id,dataset_digest,protocol_sha256,issuer_profile_sha256,content,content_sha256)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
        (ident,row['workspace_id'],row['id'],row['head_epoch'],row['operator_id'],imported['dataset_digest'],
         payload['protocol_sha256'],issuer_sha,jsonb(content),digest(content)))
    for split in case_groups:
        for group in sorted(case_groups[split]):
            conn.execute('''INSERT INTO model_lab_metric_reserved_groups
                (preregistration_id,workspace_id,dataset_digest,source_fingerprint,group_id,split) VALUES (%s,%s,%s,%s,%s,%s)''',
                (ident,row['workspace_id'],imported['dataset_digest'],sources[group],group,split))
    return {'preregistration_id':ident,'content_sha256':digest(content),
        'reserved_groups':len(selected),'remaining_unreserved_tuning_groups':content['remaining_unreserved_tuning_groups'],
        'qualified':False,'native_operations_started':0}


def _ledger(conn, row, ident, issuer_sha):
    value = conn.execute('SELECT * FROM model_lab_metric_preregistrations WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
        (ident,row['id'],row['workspace_id'])).fetchone()
    require(value and value['head_epoch'] == row['head_epoch'] and value['issuer_profile_sha256'] == issuer_sha
        and digest(value['content']) == value['content_sha256'], 'CURRENT_ORIGINAL_PREREGISTRATION')
    return value


def profile_for_preregistration(conn,row,ident):
    """Select only a known immutable protocol; no caller-selected module/path."""
    original=conn.execute('SELECT * FROM model_lab_metric_preregistrations WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
        (ident,row['id'],row['workspace_id'])).fetchone()
    require(original and original['head_epoch']==row['head_epoch'] and digest(original['content'])==original['content_sha256'],
        'CURRENT_ORIGINAL_PREREGISTRATION')
    protocol=original['content']['protocol']
    if protocol.get('schema_version')==PREREG:issuer,issuer_sha=issuer_profile(row)
    elif protocol.get('schema_version')in{'ltx-grounded-metric-preregistration-v3','ltx-evaluation-adapter-control-preregistration-v1'}:
        from . import model_lab_perceived_qualification as perceived,model_lab_campaign_evidence as evidence
        require(protocol.get('method_protocol')==perceived.METHOD_PROTOCOL
            and protocol.get('primary_endpoint')=='perceived_camera_adherence','EXPLICIT_PERCEIVED_PROTOCOL')
        issuer,issuer_sha=perceived.issuer_profile(row)
        perceived.approved_protocols(conn,row,issuer,evidence._authority()[0])
    else:raise ValueError('GROUNDED_QUALIFICATION_UNKNOWN_METHOD_PROTOCOL')
    require(issuer_sha==original['issuer_profile_sha256'] and _timestamp(protocol['expires_at'])>now(), 'CURRENT_PREREGISTRATION_ISSUER')
    _active(conn,row,row['operator_id']);_active(conn,row,issuer['issuer_id'])
    return original,issuer,issuer_sha


def execution_context(row):
    return 'ltx-grounded-execution:'+row['workspace_id']+':'+row['id']+':'+str(row['head_epoch'])


def bind_parents(conn,row,preregistration_id,bindings):
    """Enroll original parents in bounded batches, before any agent/native job.

    The separate fixed qualification-only grant/factory creates queued parents
    in this same workspace-first transaction. This function neither fabricates
    parents nor approves funding/native/scientific authority.
    """
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],)).fetchone()
    row=core._find(conn,row['id'],row['workspace_id']);core.require_current(conn,row)
    ledger,issuer,issuer_sha=profile_for_preregistration(conn,row,preregistration_id)
    protocol=ledger['content']['protocol']
    require(protocol['schema_version']in{PREREG,'ltx-grounded-metric-preregistration-v3','ltx-evaluation-adapter-control-preregistration-v1'}
        and _timestamp(protocol['expires_at'])>now(),'CURRENT_STAGED_PROTOCOL')
    require(type(bindings) is list and 1<=len(bindings)<=32,'FINITE_ENROLLMENT_BATCH')
    slots={c['id']:c for c in protocol['cases']};seen=set();parents={};parent_variants={}
    for binding in bindings:
        require(type(binding) is dict and set(binding)=={'case_id','experiment_id','experiment_config_sha256'}
            and binding['case_id'] in slots and binding['case_id'] not in seen,'ORIGINAL_ENROLLMENT_SLOT')
        slot=slots[binding['case_id']];case={**slot,'experiment_id':binding['experiment_id'],
            'experiment_config_sha256':binding['experiment_config_sha256']}
        parent=_canonical_parent_before_work(conn,row,case,protocol['evaluation_manifest_sha256'])
        from .model_lab_production_jobs import expected_variants
        parent_variants[parent['id']]=set(expected_variants(parent['config']['production']))
        require(parent['created_at']>ledger['created_at'],'PARENT_CREATED_AFTER_COHORT_PREREGISTRATION')
        require(not conn.execute('SELECT 1 FROM model_lab_metric_enrollments WHERE preregistration_id=%s AND case_id=%s',
            (preregistration_id,slot['id'])).fetchone(),'ORIGINAL_ENROLLMENT_IMMUTABLE')
        parents.setdefault(parent['id'],[]).append(slot);seen.add(slot['id'])
    for parent_id,parent_slots in parents.items():
        first=parent_slots[0]
        applicable={s['id'] for s in slots.values() if all(s[k]==first[k] for k in
            ['sample_id','group_id','seed','dataset_sha256','prompt_sha256','settings_sha256'])}
        require({s['id'] for s in parent_slots}==applicable,'ALL_PARENT_VARIANT_SLOTS_ENROLLED_TOGETHER')
        require({s['variant'] for s in parent_slots}==parent_variants[parent_id],'ACTUAL_PARENT_NATIVE_VARIANT_CARDINALITY')
    for binding in bindings:
        slot=slots[binding['case_id']]
        conn.execute('''INSERT INTO model_lab_metric_enrollments
            (preregistration_id,case_id,experiment_id,experiment_config_sha256,variant) VALUES (%s,%s,%s,%s,%s)''',
            (preregistration_id,slot['id'],binding['experiment_id'],binding['experiment_config_sha256'],slot['variant']))
    return {'preregistration_id':preregistration_id,'enrolled_case_ids':sorted(seen),'native_operations_started':0}


def enrolled_case(conn,ledger,slot):
    enrollment=conn.execute('SELECT * FROM model_lab_metric_enrollments WHERE preregistration_id=%s AND case_id=%s',
        (ledger['id'],slot['id'])).fetchone()
    require(enrollment and enrollment['variant']==slot['variant'] and enrollment['created_at']>ledger['created_at'],
        'ORIGINAL_STAGED_ENROLLMENT_REQUIRED')
    return {**slot,'experiment_id':enrollment['experiment_id'],'experiment_config_sha256':enrollment['experiment_config_sha256']},enrollment


def authenticate_execution(conn, row, envelope, issuer, prereg=None):
    """Authenticate machine execution, then reopen current canonical originals."""
    from . import crypto, model_lab_evaluation_inputs as inputs
    value = crypto.open_json(envelope, context=execution_context(row))
    require(type(value) is dict and set(value) == {'schema_version','campaign_id','workspace_id','head_epoch',
        'input_profile','canonical_inputs_sha256','method_source_sha256','runtime','variants','issued_at','purpose','preregistration_id','metric_digest',
        'execution_id','intent_sha256'}
        and value['schema_version'] == EXECUTION and value['campaign_id'] == row['id']
        and value['workspace_id'] == row['workspace_id'] and value['head_epoch'] == row['head_epoch']
        and value['method_source_sha256'] == source_digest() and value['runtime'] == issuer['runtime']
        and _timestamp(value['issued_at']) <= now(), 'CANONICAL_EXECUTION_SCOPE')
    original=conn.execute('SELECT * FROM model_lab_metric_executions WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
        (value['execution_id'],row['id'],row['workspace_id'])).fetchone()
    require(original and original['head_epoch']==row['head_epoch'] and original['status']=='completed'
        and digest(original['intent'])==original['intent_sha256']==value['intent_sha256']
        and original['receipt']==envelope and original['receipt_sha256']==digest(envelope)
        and original['created_at']<_timestamp(value['issued_at'])<=original['finished_at'], 'IMMUTABLE_COMMITTED_EXECUTION_RECEIPT_REQUIRED')
    intent=original['intent']
    require(intent['input_sha256']==value['canonical_inputs_sha256'] and intent['runtime']==value['runtime']
        and intent['method_source_digest']==value['method_source_sha256'] and intent['purpose']==value['purpose']
        and intent['preregistration_id']==value['preregistration_id'] and intent['metric_digest']==value['metric_digest']
        and intent['experiment_id']==value['input_profile']['experiment_id']
        and intent['operator_id']==original['operator_id']==value['input_profile']['operator_id']
        and intent['action_id']==value['input_profile']['action_id'], 'ORIGINAL_EXECUTION_INTENT_BINDING')
    current = inputs.capture(conn, value['input_profile'])
    require(current['content_sha256'] == value['canonical_inputs_sha256'], 'CANONICAL_EXECUTION_CHANGED')
    if prereg:
        require(value['purpose'] == 'qualification' and value['metric_digest'] is None
            and value['preregistration_id'] == prereg['id']
            and _timestamp(value['issued_at']) > prereg['created_at'], 'EXECUTION_AFTER_PREREGISTRATION')
    return value, current['content']


def begin_execution(row,intent):
    """Commit prospective metadata before any plaintext/codec access."""
    from . import db,operations
    with db.transaction() as conn:
        operations.assert_writer(conn)
        _active(conn,row,intent['operator_id'])
        original=conn.execute('''INSERT INTO model_lab_metric_executions
            (id,owner_key,workspace_id,campaign_id,head_epoch,operator_id,intent,intent_sha256)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',
            (uid('metric_exec'),digest({'workspace_id':row['workspace_id'],'campaign_id':row['id'],
                'head_epoch':row['head_epoch'],'action_id':intent['action_id']}),row['workspace_id'],row['id'],row['head_epoch'],
                intent['operator_id'],jsonb(intent),digest(intent))).fetchone()
    return {'id':original['id'],'intent_sha256':original['intent_sha256'],'created_at':original['created_at']}


def finish_execution(row,original,*,receipt=None,error_class=None):
    """Terminal DB custody precedes any encrypted file export."""
    from . import db,operations
    with db.transaction() as conn:
        operations.assert_writer(conn)
        value=conn.execute('SELECT * FROM model_lab_metric_executions WHERE id=%s AND workspace_id=%s FOR UPDATE',
            (original['id'],row['workspace_id'])).fetchone()
        require(value and value['status']=='started' and value['intent_sha256']==original['intent_sha256'], 'ORIGINAL_EXECUTION_STATUS_ONLY')
        require((receipt is not None) != (error_class is not None),'TERMINAL_EXECUTION_OUTCOME')
        conn.execute('''UPDATE model_lab_metric_executions SET status=%s,receipt=%s,receipt_sha256=%s,error_class=%s,
            finished_at=clock_timestamp() WHERE id=%s''',('completed' if receipt is not None else 'incomplete',
                jsonb(receipt) if receipt is not None else None,digest(receipt) if receipt is not None else None,error_class,original['id']))


def execution_status(conn,row,execution_id,operator_id):
    """Read original custody after uncertain commit/export; never replay work."""
    require(core.ID.fullmatch(str(execution_id)),'EXECUTION_STATUS_ID')
    value=conn.execute('SELECT * FROM model_lab_metric_executions WHERE id=%s AND campaign_id=%s AND workspace_id=%s AND operator_id=%s',
        (execution_id,row['id'],row['workspace_id'],operator_id)).fetchone()
    require(value and value['head_epoch']==row['head_epoch'] and digest(value['intent'])==value['intent_sha256'],
        'CURRENT_ORIGINAL_EXECUTION_STATUS')
    if value['status']=='completed':
        require(value['receipt'] is not None and digest(value['receipt'])==value['receipt_sha256'], 'COMPLETED_EXECUTION_RECEIPT_CHANGED')
    else:require(value['status'] in {'started','incomplete'},'ORIGINAL_EXECUTION_STATE')
    return {'schema_version':EXECUTION+'-status','execution_id':value['id'],'status':value['status'],
        'intent':value['intent'],'intent_sha256':value['intent_sha256'],'receipt_sha256':value['receipt_sha256'],
        'receipt':value['receipt'] if value['status']=='completed' else None,
        'created_at':value['created_at'].isoformat(),'finished_at':value['finished_at'].isoformat() if value['finished_at'] else None,
        'original_status_only':True,'scientific_units_emitted':False,'native_operations_started':0}


def _human_record(conn, row, envelope, issuer, role, expected, after):
    roster = issuer['measurement_observers'] if role == 'measurement_observer' else issuer['reference_judges']
    require(type(envelope) is dict and type(envelope.get('claims')) is dict, 'HUMAN_SIGNED_RECORD')
    ident = envelope['claims'].get('human_id'); require(ident in roster and ident != row['operator_id']
        and ident != issuer['issuer_id'], 'DISTINCT_APPROVED_HUMAN')
    claims = _signature(envelope, roster[ident])
    require(set(claims) == {'schema_version','human_id','role','campaign_id','workspace_id','head_epoch','record_sha256','issued_at'}
        and claims['schema_version'] == SCHEMA+'-human-record' and claims['role'] == role
        and claims['campaign_id'] == row['id'] and claims['workspace_id'] == row['workspace_id']
        and claims['head_epoch'] == row['head_epoch'] and claims['record_sha256'] == expected
        and after < _timestamp(claims['issued_at']) <= now(), 'HUMAN_ORIGINAL_RECORD_SCOPE')
    _active(conn, row, ident)
    return ident


def static_world_reference(packet,issuer,authority):
    """External source evidence; self-consistent projection is not static truth.

    The separately approved issuer must authenticate original independent
    calibration/acquisition and exact same-generated-scene correspondence. A
    signed observer packet, source Kubric poses and same-clip SfM do not suffice.
    Physics/actual correspondence still require genuine external expert review;
    this code validates provenance, not an automatic static-world detector.
    """
    if packet['camera'] is None:return None
    from . import model_lab_campaign_evidence as evidence
    methods,_=_methods()
    document=evidence._proof(authority,packet['provenance']['background_reference_sha256'])
    claims=_signature(document,issuer['issuer_public_key'])
    fields={'schema_version','geometry_protocol_sha256','generated_artifact_sha256','world_points_sha256',
        'coordinate_frame','original_independent_acquisition_sha256','source_class','issued_at'}
    require(set(claims)==fields and claims['schema_version']==SCHEMA+'-static-world-correspondence'
        and claims['geometry_protocol_sha256']==issuer['geometry_protocol_sha256']
        and claims['generated_artifact_sha256']==packet['binding']['artifact_sha256']
        and claims['world_points_sha256']==digest(packet['camera']['world_points'])
        and claims['coordinate_frame']==methods.POLICY['coordinate_frame']
        and claims['source_class']=='independent_external_static_world_calibration'
        and _timestamp(claims['issued_at'])<=now(), 'INDEPENDENT_EXTERNAL_STATIC_WORLD_REFERENCE_REQUIRED')
    original=evidence._proof(authority,claims['original_independent_acquisition_sha256'])
    acquisition=_signature(original,issuer['issuer_public_key'])
    require(set(acquisition)=={'schema_version','geometry_protocol_sha256','source_class','world_points_sha256',
        'original_calibration_record_sha256','acquisition_record_sha256','acquired_at'}
        and acquisition['schema_version']==SCHEMA+'-original-static-world-acquisition'
        and acquisition['geometry_protocol_sha256']==issuer['geometry_protocol_sha256']
        and acquisition['world_points_sha256']==claims['world_points_sha256']
        and acquisition['source_class']=='independent_external_static_world_calibration'
        and all(methods.SHA.fullmatch(str(acquisition[k])) for k in ['original_calibration_record_sha256','acquisition_record_sha256'])
        and acquisition['original_calibration_record_sha256']!=acquisition['acquisition_record_sha256']
        and _timestamp(acquisition['acquired_at'])<=_timestamp(claims['issued_at']), 'ORIGINAL_INDEPENDENT_WORLD_ACQUISITION_REQUIRED')
    # Content-addressed original records are required, not bare SHA assertions.
    for field in ['original_calibration_record_sha256','acquisition_record_sha256']:
        record=evidence._proof(authority,acquisition[field])
        require(type(record) is dict and record.get('geometry_protocol_sha256')==issuer['geometry_protocol_sha256']
            and record.get('source_class')=='independent_external_static_world_calibration'
            and record.get('world_points_sha256')==claims['world_points_sha256'], 'ORIGINAL_GEOMETRY_DOCUMENT_UNAVAILABLE')
    return claims['original_independent_acquisition_sha256']


def _control_reference(authority,case,packet,judgment):
    """Original independent human control observation, signed by its judge."""
    _,study=_methods()
    if case['control']=='ordinary_generated_video':
        require(judgment['control_reference_sha256'] is None,'ORDINARY_NO_RETAGGED_CONTROL');return
    from . import model_lab_campaign_evidence as evidence
    record=evidence._proof(authority,judgment['control_reference_sha256'])
    fields={'schema_version','reviewer_id','case_id','artifact_sha256','decode_receipt_sha256','pts_sha256',
        'control','prescription_sha256','frame_spans','original_observation_sha256'}
    require(type(record) is dict and set(record)==fields and record['schema_version']==SCHEMA+'-independent-control-observation'
        and record['reviewer_id']==judgment['reviewer_id'] and record['case_id']==case['id']
        and all(record[k]==packet['binding'][k] for k in ['artifact_sha256','decode_receipt_sha256','pts_sha256'])
        and record['control']==case['control'] and record['prescription_sha256']==digest(study.CONTROL_SPECS[case['control']])
        and type(record['frame_spans']) is list and 1<=len(record['frame_spans'])<=16
        and all(type(s) is list and len(s)==2 and all(type(x) is int for x in s)
            and 0<=s[0]<s[1]<=packet['geometry']['frames'] for s in record['frame_spans']), 'INDEPENDENT_CONTROL_OBSERVATION_REQUIRED')
    original=evidence._proof(authority,record['original_observation_sha256'])
    require(type(original) is dict and set(original)=={'schema_version','reviewer_id','artifact_sha256','observations'}
        and original['schema_version']==SCHEMA+'-original-control-observation'
        and original['reviewer_id']==judgment['reviewer_id'] and original['artifact_sha256']==packet['binding']['artifact_sha256']
        and type(original['observations']) is list and 1<=len(original['observations'])<=32
        and all(type(v) is str and 8<=len(v)<=2000 for v in original['observations']), 'ORIGINAL_INDEPENDENT_CONTROL_NOTES_REQUIRED')


def qualify(conn, row, payload, authority):
    """Only genuine approved originals can produce a positive certificate."""
    from . import model_lab_campaign_evidence as evidence
    methods, study = _methods(); issuer, issuer_sha = issuer_profile(row)
    require(issuer['dataset_digest'] == evidence._imported(conn,row)['manifest_digest'], 'CURRENT_TRAINING_DATASET_REQUIRED')
    require('metric_qualification' in authority.get('allowed_kinds',[]) and authority.get('public_key') not in
        [issuer['issuer_public_key'],*issuer['measurement_observers'].values(),*issuer['reference_judges'].values()],
        'SEPARATE_APPROVED_ISSUER_AUTHORITY_REQUIRED')
    require(type(payload) is dict and set(payload) == {'schema_version','report_sha256'}
        and payload['schema_version'] == SCHEMA, 'QUALIFICATION_PAYLOAD')
    bundle = evidence._proof(authority,payload['report_sha256'])
    require(type(bundle) is dict and set(bundle) == {'schema_version','preregistration_id','plan','observations',
        'predictions','references','observer_signatures','reference_signatures','execution_receipts','issuer_decision'}, 'QUALIFICATION_BUNDLE')
    require(bundle['schema_version'] == SCHEMA+'-bundle', 'QUALIFICATION_BUNDLE_VERSION')
    ledger = _ledger(conn,row,bundle['preregistration_id'],issuer_sha); protocol = ledger['content']['protocol']
    require(protocol['schema_version']==PREREG and _timestamp(protocol['expires_at']) > now(), 'PREREGISTRATION_EXPIRED')
    plan = bundle['plan']; study._plan(plan)
    for key in ['operator_id','dataset_sha256','evaluation_manifest_sha256','method_source_sha256',
                'method_policy_sha256','study_policy_sha256','calibration_groups','assessment_groups']:
        require(plan[key] == protocol[key], 'ORIGINAL_PROTOCOL_CHANGED')
    require(len(plan['cases']) == len(protocol['cases'])
        and all(type(bundle[k]) is list and len(bundle[k]) == len(plan['cases']) for k in
            ['observations','predictions','references','observer_signatures','reference_signatures','execution_receipts']), 'COMPLETE_ORIGINAL_EVIDENCE')
    for frozen, case, packet, prediction, ref, observers, judges, sealed in zip(protocol['cases'], plan['cases'], bundle['observations'],
            bundle['predictions'],bundle['references'], bundle['observer_signatures'], bundle['reference_signatures'], bundle['execution_receipts']):
        require(all(case[k] == frozen[k] for k in ['id','group_id','split','control']), 'PREREGISTERED_CASE_IDENTITY')
        frozen,enrollment=enrolled_case(conn,ledger,frozen)
        static_world_reference(packet,issuer,authority)
        execution, current = authenticate_execution(conn,row,sealed,issuer,ledger)
        bound = packet['binding']; selected = current['variants'][frozen['variant']]
        require(current['parent']['id'] == frozen['experiment_id']
            and all(bound[k] == frozen[k] for k in ['experiment_id','sample_id','group_id','seed','variant','dataset_sha256','prompt_sha256','settings_sha256'])
            and selected['bindings']['config_sha256'] == frozen['experiment_config_sha256']
            and all(bound[k] == selected['bindings'][k] for k in ['job_id','artifact_sha256','prompt_sha256','settings_sha256'])
            and packet['provenance']['prompt_plan_sha256'] == frozen['prompt_plan_sha256']
            and execution['variants'][frozen['variant']]['packet_sha256'] == digest(packet)
            and execution['variants'][frozen['variant']]['result_sha256'] == digest(prediction), 'ORIGINAL_EXECUTED_PACKET')
        job = conn.execute('SELECT created_at FROM jobs WHERE id=%s', (bound['job_id'],)).fetchone()
        agents = conn.execute('SELECT min(j.created_at) AS first FROM model_lab_agent_calls a JOIN jobs j ON j.id=a.job_id WHERE a.experiment_id=%s', (frozen['experiment_id'],)).fetchone()
        require(job and job['created_at'] > enrollment['created_at'] and agents and agents['first']
            and agents['first'] > enrollment['created_at'], 'ORIGINAL_JOBS_AFTER_SERVER_ENROLLMENT')
        require(type(observers) is list and observers, 'OBSERVER_SIGNATURES')
        authors = [_human_record(conn,row,s,issuer,'measurement_observer',digest(packet),ledger['created_at']) for s in observers]
        require(sorted(authors) == sorted(packet['provenance']['observer_ids']) and len(set(authors)) == len(authors), 'OBSERVER_AUTHORS')
        require(type(judges) is list and len(judges) == len(ref['judgments']), 'REFERENCE_SIGNATURES')
        for judgment, signature in zip(ref['judgments'], judges):
            _control_reference(authority,case,packet,judgment)
            original = {k:v for k,v in judgment.items() if k != 'source_record_sha256'}
            record = {'case_id':case['id'],'binding_sha256':ref['binding_sha256'],'judgment':original}
            require(judgment['source_record_sha256'] == digest(record)
                and _human_record(conn,row,signature,issuer,'independent_endpoint_reference',digest(record),ledger['created_at'])
                    == judgment['reviewer_id'], 'INDEPENDENT_ORIGINAL_REFERENCE')
    result = study.assess(plan,bundle['observations'],bundle['predictions'],bundle['references'])
    require(result['numerical_criteria_met'] is True, 'GENERATED_DOMAIN_CRITERION_AGREEMENT_FAILED')
    decision = _signature(bundle['issuer_decision'],issuer['issuer_public_key'])
    correspondences = digest([{'case_id':c['id'],'scene_reference_sha256':p['provenance']['scene_reference_sha256'],
        'background_reference_sha256':p['provenance']['background_reference_sha256'],'camera_geometry_sha256':digest(p['camera'])}
        for c,p in zip(plan['cases'],bundle['observations'])])
    expected = {'schema_version':SCHEMA+'-applicability','issuer_id':issuer['issuer_id'],
        'preregistration_id':ledger['id'],'plan_sha256':digest(plan),'assessment_sha256':digest(result),
        'same_generated_scene_geometry_protocol_sha256':protocol['method_policy_sha256'],
        'same_scene_correspondence_records_sha256':correspondences,
        'geometry_protocol_sha256':issuer['geometry_protocol_sha256'],
        'method_source_digest':source_digest(),'runtime':issuer['runtime'],
        'dataset_digest':issuer['dataset_digest'],'supported_evaluation_manifests':issuer['supported_evaluation_manifests'],
        'supported_settings':issuer['supported_settings']}
    expected['supported_input_shapes']=SUPPORTED_INPUT_SHAPES
    require(set(decision) == set(expected) | {'issued_at','expires_at'}
        and all(decision[k] == v for k,v in expected.items())
        and ledger['created_at'] < _timestamp(decision['issued_at']) <= now() < _timestamp(decision['expires_at']), 'INDEPENDENT_ISSUER_APPLICABILITY_REQUIRED')
    _active(conn,row,issuer['issuer_id'])
    require(issuer_profile(row)[1] == issuer_sha, 'ISSUER_CHANGED')
    return {'schema_version':SCHEMA,'dataset_digest':issuer['dataset_digest'],'method_id':methods.METHOD+':primary',
        'source_sha256':source_digest(),'policy_digest':digest({'method':methods.POLICY,'study':study.POLICY}),
        'endpoint_methods':{e:methods.METHOD+':'+e for e in study.ENDPOINTS},
        'execution_mode':'annotation_assisted','automatic_semantic_detector_available':False,
        'supported_input_shapes':list(SUPPORTED_INPUT_SHAPES),
        'supported_evaluation_manifests':issuer['supported_evaluation_manifests'],'supported_settings':issuer['supported_settings'],
        'runtime':issuer['runtime'],'issuer_profile_sha256':issuer_sha,'report_sha256':payload['report_sha256'],
        'preregistration_id':ledger['id'],'preregistration_digest':ledger['content_sha256'],
        'qualification_groups_sha256':digest(ledger['content']['source_fingerprints']),
        'assessment_sha256':digest(result),'plan_sha256':digest(plan),'expires_at':decision['expires_at'],
        'applicability':'independently observed same-generated-scene noncoplanar static 3D anchors; bounded semantic atoms and localized temporal defects',
        'qualification':{'qualified':True,'scope':'primary-camera-command','blockers':[],
            'dataset_manifest_digest':issuer['dataset_digest'],'independent_groups':result['folds'],
            'automatic_detector_qualified':False,'annotation_assisted_only':True}}


def validate_measurement_report(conn, row, report, metric, authority):
    """Recompute qualified scores from original packets and sealed executions.

    Existing report raw fields hold only proof hashes. The private proof bundles
    contain observations and signatures; no caller scalar is authoritative.
    """
    from . import model_lab_campaign_evidence as evidence
    methods, study = _methods(); issuer, issuer_sha = issuer_profile(row); certificate = metric['content']
    require_input_shapes(certificate,['canonical_private_pair'])
    require(certificate['issuer_profile_sha256'] == issuer_sha and certificate['source_sha256'] == source_digest()
        and _timestamp(certificate['expires_at']) > now(), 'CURRENT_EXECUTABLE_CERTIFICATE')
    for case in report['cases']:
        for endpoint, entry in case['endpoints'].items():
            require(type(entry['raw']) is dict and set(entry['raw']) == {'grounded_execution_proof_sha256'}, 'QUALIFIED_EXECUTION_PROOF_REQUIRED')
            proof = evidence._proof(authority,entry['raw']['grounded_execution_proof_sha256'])
            require(type(proof) is dict and set(proof) == {'execution_receipt','packets','observer_signatures','applicability_approval'}, 'QUALIFIED_EXECUTION_PROOF_SCHEMA')
            execution, current = authenticate_execution(conn,row,proof['execution_receipt'],issuer)
            require(execution['purpose'] == 'scientific' and execution['metric_digest'] == metric['content_sha256']
                and current['parent']['id'] == case['experiment_id'], 'QUALIFIED_CURRENT_EXECUTION')
            approval = _signature(proof['applicability_approval'],issuer['issuer_public_key'])
            expected = {'schema_version':SCHEMA+'-case-applicability','issuer_id':issuer['issuer_id'],
                'metric_digest':metric['content_sha256'],'canonical_inputs_sha256':execution['canonical_inputs_sha256'],
                'packet_sha256':{v:digest(p) for v,p in proof['packets'].items()},
                'same_scene_correspondence_sha256':{v:digest({'scene':p['provenance']['scene_reference_sha256'],
                    'static_anchors':p['provenance']['background_reference_sha256'],'camera':p['camera']})
                    for v,p in proof['packets'].items()}}
            require(set(approval) == set(expected) | {'issued_at','expires_at'}
                and all(approval[k] == val for k,val in expected.items())
                and _timestamp(execution['issued_at']) <= _timestamp(approval['issued_at']) <= now()
                and now() < _timestamp(approval['expires_at']), 'CURRENT_INDEPENDENT_SAME_SCENE_APPLICABILITY')
            _active(conn,row,issuer['issuer_id'])
            for variant in ['baseline','candidate']:
                if variant not in entry: continue
                packet = proof['packets'][variant]; result = methods.evaluate(packet)
                static_world_reference(packet,issuer,authority)
                require(execution['variants'][variant] == {'packet_sha256':digest(packet),'result_sha256':digest(result)}
                    and result['endpoints'][endpoint]['status'] == 'computed_annotation_assisted'
                    and result['endpoints'][endpoint]['value'] == entry[variant]
                    and packet['binding']['settings_sha256'] in certificate['supported_settings'], 'QUALIFIED_RECOMPUTED_ENDPOINT')
                signatures = proof['observer_signatures'][variant]
                authors = [_human_record(conn,row,s,issuer,'measurement_observer',digest(packet),_timestamp(execution['issued_at'])) for s in signatures]
                require(sorted(authors) == sorted(packet['provenance']['observer_ids']) and len(set(authors)) == len(authors), 'QUALIFIED_CURRENT_OBSERVER_SIGNATURES')
