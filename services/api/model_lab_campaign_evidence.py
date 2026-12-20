"""Typed, authenticated local science registration; no HTTP paths or pass flags.

Canonical records are immutable and source-bound. A signature identifies the
trusted verifier; each kind still verifies its underlying canonical evidence.
"""
from copy import deepcopy
import base64
import hashlib
import os
from pathlib import Path
import re

from . import model_lab_curriculum as core
from .db import audit,digest,jsonb,uid
from .errors import fail
from services.model_lab import curriculum

SCHEMA='ltx-campaign-scientific-record-v1'
KINDS={'release_delivery','split_audit','baseline','metric_qualification','power_design','inference_settings','official_evaluation_import',
       'matrix_freeze','technique_result','final_evaluation','distribution_rights','release_publication','no_release_report',
       'resume_qualification','engineering_interruption','statistical_design_review','operational_design_record','critical_safety_evaluation_record','campaign_budget','validation_measurements','native_execution','budget_calibration','official_evaluation_inventory','final_cohort','metric_diagnostic','engineering_calibration','human_measurements','actual_final_source_audit','final_measurements','operating_cost_qualification','operating_cost_measurements','independent_review','release_rights','release_exception'}
SOURCES={'split_audit':'verifier','baseline':'native_controller','metric_qualification':'verifier','matrix_freeze':'verifier',
         'technique_result':'native_controller','final_evaluation':'verifier','distribution_rights':'release_controller',
         'release_publication':'release_controller','release_rights':'release_controller','no_release_report':'verifier'}


def require(value,code):
    if not value:raise ValueError(code)


def source_digest():
    root=Path(__file__).resolve().parents[2]
    names=['services/api/model_lab_campaign_evidence.py',
           'services/api/model_lab_campaigns.py',
           'services/api/model_lab_curriculum.py',
           'services/api/model_lab_revisions.py',
           'services/api/model_lab_cohorts.py',
           'services/api/model_lab_source_reviews.py',
           'services/model_lab/curriculum.py',
           'services/api/model_lab_power_registration.py',
           'services/api/model_lab_engineering_calibration.py',
           'services/api/model_lab_engineering.py',
           'services/api/model_lab_budget_schedule.py',
           'services/api/model_lab_phase_timing.py',
           'services/api/model_lab_scanner_timing.py',
           'services/api/migrations/061_scoped_scanner_phase.sql',
           'services/api/model_lab_scanner_bootstrap.py',
           'services/model_lab/scanner_bootstrap.py',
           'services/api/migrations/063_scanner_engineering_bootstrap.sql',
           'services/api/safety.py',
           'services/api/worker.py',
           'services/api/execution_accounting.py',
           'services/api/runtime_cleanup.py',
           'services/model_lab/agent_jobs.py',
           'services/model_lab/campaign_agents.py',
           'services/model_lab/production_orchestrator.py',
           'services/api/model_lab_campaign_results.py',
           'services/api/model_lab_campaign_assessments.py',
           'services/api/model_lab_official_review.py',
           'services/api/model_lab_campaign_economics.py',
           'services/api/model_lab_campaign_final.py',
           'services/api/model_lab_campaign_safety.py',
           'services/model_lab/campaign_safety.py',
           'services/model_lab/campaign_native.py',
           'services/model_lab/campaign_native_v1.py',
           'services/model_lab/campaign_native_v2.py',
           'services/model_lab/campaign_calibration.py',
           'services/model_lab/campaign_history.py',
           'tools/ltx_calibration_plan.py',
           'services/api/model_lab_camera_diagnostics.py',
           'ml/ltx_lab/kubric_track_evaluation.py',
           'tools/ltx_camera_v4.py',
           'services/model_lab/campaign_telemetry.py',
           'services/model_lab/campaign_matrix.py',
           'services/model_lab/campaign_pairs.py',
           'ml/ltx_lab/kubric_command_evaluation.py',
           'ml/ltx_lab/kubric_official.py',
           'services/api/model_lab_campaign_delivery.py',
           'services/model_lab/github_release.py',
           'services/api/model_lab_coordinator_timing.py',
           'services/api/migrations/062_coordinator_clocks.sql',
           'ml/ltx_lab/grounded_scoring.py',
           'ml/ltx_lab/scoring_study.py',
           'tools/ltx_grounded_scoring.py',
           'tools/ltx_grounded_campaign.py',
           'services/api/model_lab_grounded_qualification.py',
           'services/api/model_lab_metrics.py',
           'services/model_lab/grounded_runner.py',
           'services/model_lab/grounded-evaluation-requirements.txt',
           'services/api/migrations/066_grounded_metric_preregistration.sql',
           'services/api/model_lab.py',
           'services/api/model_lab_api.py',
           'services/api/model_lab_production.py',
           'services/api/model_lab_production_jobs.py',
           'services/model_lab/production.py',
           'services/model_lab/worker.py',
           'services/model_lab/roles.py',
           'services/api/model_lab_bootstrap_authority.py',
           'services/api/model_lab_comparison_bootstrap.py',
           'services/model_lab/comparison_bootstrap.py',
           'services/api/model_lab_critical_bootstrap.py',
           'services/model_lab/critical_bootstrap.py',
           'services/api/model_lab_qualification_enrollment.py',
           'services/model_lab/qualification_enrollment.py',
           'services/api/model_lab_bootstrap_api.py',
           'services/model_lab/bootstrap_worker.py',
           'services/api/migrations/064_comparison_engineering_bootstrap.sql',
           'services/api/migrations/065_critical_engineering_bootstrap.sql',
           'services/api/migrations/067_qualification_native_enrollment.sql',
           'infra/key_lifecycle.py',
           'services/api/crypto.py',
           'services/api/model_lab_evaluation_inputs.py',
           'services/api/model_lab_endpoint_protocol.py',
           'services/api/model_lab_perceived_qualification.py',
           'services/api/model_lab_perceived_reviews.py',
           'services/api/model_lab_policy_control.py',
           'services/api/model_lab_perceived_plans.py',
           'services/workers/media/native/private_ltx_client.py',
           'services/workers/media/native/private_ltx_profile.py',
           'services/api/model_lab_dependency_intake.py',
           'services/api/model_lab_pipeline.py',
           'services/api/model_lab_planning_preview.py',
           'services/api/capacity.py',
           'services/api/db.py',
           'services/workers/gpu_policy.py',
           'infra/gpu/two_a100.py',
           'ml/ltx_lab/perceived_camera.py',
           'ml/ltx_lab/perceived_camera_study.py',
           'services/model_lab/evaluation_shapes.py',
           'tools/ltx_cohort_proposal.py',
           'tools/ltx_cohort_design.py',
           'tools/ltx_dependency_check.py',
           'services/model_lab/evaluation_runner.py',
           'ml/ltx_lab/campaign_inputs.py',
           'services/model_lab/evaluation-requirements.txt',
           'agents/model_lab/data_developer/SKILL.md',
           'agents/model_lab/training_developer/SKILL.md',
           'agents/model_lab/evaluation_developer/SKILL.md',
           'agents/model_lab/data_verifier/SKILL.md',
           'agents/model_lab/training_verifier/SKILL.md',
           'agents/model_lab/evaluation_verifier/SKILL.md',
           'agents/model_lab/master/SKILL.md',
           'agents/model_lab_campaign_v1/data_developer/SKILL.md',
           'agents/model_lab_campaign_v1/training_developer/SKILL.md',
           'agents/model_lab_campaign_v1/evaluation_developer/SKILL.md',
           'agents/model_lab_campaign_v1/data_verifier/SKILL.md',
           'agents/model_lab_campaign_v1/training_verifier/SKILL.md',
           'agents/model_lab_campaign_v1/evaluation_verifier/SKILL.md',
           'agents/model_lab_campaign_v1/master/SKILL.md',
           'agents/model_lab_private_serving_v1/data_developer/SKILL.md',
           'agents/model_lab_private_serving_v1/training_developer/SKILL.md',
           'agents/model_lab_private_serving_v1/evaluation_developer/SKILL.md',
           'agents/model_lab_private_serving_v1/data_verifier/SKILL.md',
           'agents/model_lab_private_serving_v1/training_verifier/SKILL.md',
           'agents/model_lab_private_serving_v1/evaluation_verifier/SKILL.md',
           'agents/model_lab_private_serving_v1/master/SKILL.md',
           'agents/model_lab_engineering_calibration_v1/data_developer/SKILL.md',
           'agents/model_lab_engineering_calibration_v1/training_developer/SKILL.md',
           'agents/model_lab_engineering_calibration_v1/evaluation_developer/SKILL.md',
           'agents/model_lab_engineering_calibration_v1/data_verifier/SKILL.md',
           'agents/model_lab_engineering_calibration_v1/training_verifier/SKILL.md',
           'agents/model_lab_engineering_calibration_v1/evaluation_verifier/SKILL.md',
           'agents/model_lab_engineering_calibration_v1/master/SKILL.md']
    return digest({name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in names})


def _authority():
    path=os.environ.get('TULSHE_MODEL_LAB_SCIENTIFIC_AUTHORITY_FILE')
    require(path is not None,'SCIENTIFIC_AUTHORITY_UNAVAILABLE')
    value,checksum=core._private_record(path)
    require(set(value)in({'schema_version','public_key','proof_root','allowed_kinds','source_digest'},{'schema_version','public_key','proof_root','allowed_kinds','source_digest','dataset_roots'})
            and value['schema_version']=='ltx-campaign-scientific-authority-v1'
            and type(value['allowed_kinds'])is list and set(value['allowed_kinds'])<=KINDS
            and value['source_digest']==source_digest(),'SCIENTIFIC_AUTHORITY_CHANGED')
    root=Path(value['proof_root'])
    require(root.is_absolute()and root.resolve()==root and root.is_dir()and root.stat().st_uid==os.getuid()
            and not root.stat().st_mode&0o077,'SCIENTIFIC_PROOF_ROOT')
    return value,checksum


def _proof(authority,checksum):
    require(curriculum.SHA.fullmatch(str(checksum)),'SCIENTIFIC_PROOF_ID')
    value,observed=core._private_record(Path(authority['proof_root'])/(checksum+'.json'),maximum=32*1024**2)
    require(observed==checksum,'SCIENTIFIC_PROOF_CHANGED')
    return value


def _ref(conn,row,reference,*,kinds=None):
    require(type(reference)is dict and set(reference)=={'evidence_id','digest'},'SCIENTIFIC_REFERENCE')
    record=conn.execute('SELECT * FROM model_lab_scientific_records WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
                        (reference['evidence_id'],row['id'],row['workspace_id'])).fetchone()
    require(record and record['head_epoch']==row['head_epoch']and record['content_sha256']==reference['digest']
            and digest(record['content'])==reference['digest']and(not kinds or record['kind']in kinds),
            'SCIENTIFIC_REFERENCE_CHANGED')
    return record


def _imported(conn,row):
    receipts=core._receipts(conn,row['id'])
    values=[r['content']for r in receipts if r['kind']=='dataset_import'and r['source']=='importer'and r['content'].get('status')=='verified']
    require(len(values)==1,'SCIENTIFIC_IMPORT_REQUIRED')
    return values[0]


def _training_import_id(imported, root):
    """Resolve the canonical digest without changing legacy public receipts.

    The importer intentionally omits its private directory identity from the
    receipt.  Only a hash-verified retained manifest may supply that identity;
    this lookup reads manifest JSON only, never Tiny.verify_import or pixels.
    """
    from ml.ltx_lab import kubric
    from .model_lab_cohorts import _manifest_paths
    require(type(imported)is dict and imported.get('status')=='verified'
        and imported.get('dataset_id')==kubric.DATASET_ID
        and curriculum.SHA.fullmatch(str(imported.get('manifest_digest')))
        and imported.get('archive_sha256')==kubric.ARCHIVE_SHA256,
        'SCIENTIFIC_TRAINING_IMPORT_RECEIPT')
    paths=_manifest_paths(Path(root))
    require(imported['manifest_digest']in paths,'SCIENTIFIC_TRAINING_MANIFEST_UNAVAILABLE')
    manifest,ident=paths[imported['manifest_digest']]
    require(manifest.get('dataset_id')==imported['dataset_id']
        and manifest.get('source',{}).get('sha256')==imported['archive_sha256']
        and manifest['source'].get('license')==imported.get('license')=='CC-BY-4.0'
        and ('import_id'not in imported or imported['import_id']==ident),
        'SCIENTIFIC_TRAINING_MANIFEST_BINDING')
    require(type(imported.get('splits'))is dict and set(imported['splits'])=={'train','validation','test'}
        and all({key:manifest['splits'][split][key]for key in('groups','records','sha256')}==imported['splits'][split]
            for split in imported['splits']),'SCIENTIFIC_TRAINING_SPLIT_BINDING')
    return ident


def _native_parents(conn,row,ids):
    from . import model_lab_production
    require(type(ids)is list and 1<=len(ids)<=10000 and len(set(ids))==len(ids),'SCIENTIFIC_BASELINE_CASES')
    result=[]
    for ident in ids:
        parent=model_lab_production.canonical_parent_receipt(conn,ident,row['workspace_id'])
        require(parent['campaign_id']==row['id']and parent['head_epoch']==row['head_epoch']
                and parent['state']=='completed'and parent['all_agent_jobs_completed']is True,
                'SCIENTIFIC_BASELINE_NOT_EXECUTED')
        result.append(parent)
    return result


def _validate(conn,row,kind,payload,authority):
    imported=_imported(conn,row);dataset=imported['manifest_digest']
    require(type(payload)is dict and 'status'not in payload and 'qualified'not in payload,
            'SCIENTIFIC_NO_CALLER_COMPLETION_FLAGS')
    if kind=='release_delivery':
        from .model_lab_campaign_delivery import validate
        return validate(conn,row,payload,authority)
    if kind=='split_audit':
        from . import model_lab_cohorts
        require(set(payload)=={'groups_digest','source_review_ids'},'SCIENTIFIC_SPLIT_SCHEMA')
        paths=model_lab_cohorts._manifest_paths(core._dataset_root());manifest,import_id=paths[dataset]
        groups=model_lab_cohorts._groups(core._dataset_root(),manifest,import_id,imported)
        actual={split:{name:value['fingerprint']for name,value in values.items()}for split,values in groups.items()}
        require(payload['groups_digest']==digest(actual),'SCIENTIFIC_SPLIT_CHANGED')
        from .model_lab_campaigns import _source_reviews
        reviewed=_source_reviews(conn,row)
        require(reviewed['approve']>=3 and not reviewed['reject']and not reviewed['needs_correction']
                and sorted(payload['source_review_ids'])==reviewed['review_ids'],'SCIENTIFIC_SOURCE_REVIEW_REQUIRED')
        return {'dataset_digest':dataset,'groups_digest':digest(actual),'source_review_ids':reviewed['review_ids'],
                'group_disjoint':True,'cross_split_duplicates':0}
    if kind=='metric_qualification' and payload.get('schema_version')=='ltx-perceived-camera-metric-qualification-v1':
        from .model_lab_perceived_qualification import qualify
        return qualify(conn,row,payload,authority)
    if kind=='metric_qualification' and payload.get('schema_version')=='ltx-grounded-metric-qualification-v1':
        from .model_lab_grounded_qualification import qualify
        return qualify(conn,row,payload,authority)
    if kind in{'metric_qualification','metric_diagnostic'}:
        require(set(payload)=={'report_sha256','method_id','policy_digest','source_sha256'},'SCIENTIFIC_METRIC_SCHEMA')
        report=_proof(authority,payload['report_sha256'])
        from .model_lab_camera_diagnostics import qualification
        qualified=qualification(report)
        require(qualified.get('scope')=='primary-camera-command'and qualified.get('dataset_manifest_digest')==dataset
                and(kind=='metric_diagnostic'or qualified.get('qualified')is True and not qualified.get('blockers')),
                'SCIENTIFIC_PRIMARY_METRIC_NOT_QUALIFIED')
        require(payload['method_id']==report['method_id']and payload['policy_digest']==report['policy_digest']
                and payload['source_sha256']==report['source_sha256'],'SCIENTIFIC_METRIC_PINS')
        return {'dataset_digest':dataset,**deepcopy(payload),'qualification':qualified}
    if kind=='official_evaluation_import':
        require(set(payload)=={'manifest_sha256'},'SCIENTIFIC_OFFICIAL_SCHEMA')
        manifest=_proof(authority,payload['manifest_sha256'])
        require(manifest.get('schema_version')=='tulshe-kubric5d-official-evaluation-v1'
                and manifest.get('dataset_id')==row['dataset_id']
                and manifest.get('official_split')in{'validation','test'},'SCIENTIFIC_OFFICIAL_SOURCE')
        from ml.ltx_lab import kubric_official as official
        import json
        roots=authority.get('dataset_roots',{})
        root=Path(roots.get('official_evaluation',''))
        require(root.is_absolute()and root.resolve()==root,'SCIENTIFIC_OFFICIAL_ROOT')
        actual=official.verify_manifest(root,manifest['import_id'],expected_manifest_digest=manifest['manifest_digest'])
        require(actual==manifest and manifest['training']['manifest_digest']==dataset,'SCIENTIFIC_OFFICIAL_BINDING')
        evaluation=manifest['evaluation'];groups=evaluation['group_ids']
        rows=[json.loads(line)for line in official.read_private(root/evaluation['records_file']).splitlines()]
        fingerprints={}
        for item in rows:
            group=item['group_id'];fingerprint=item['provenance']['metadata_sha256']
            require(group not in fingerprints or fingerprints[group]==fingerprint,'SCIENTIFIC_OFFICIAL_GROUP_CHANGED')
            fingerprints[group]=fingerprint
        require(groups==sorted(fingerprints)and sorted(fingerprints.values())==evaluation['source_fingerprints'],
                'SCIENTIFIC_OFFICIAL_INVENTORY')
        return {'dataset_digest':dataset,'manifest_digest':manifest['manifest_digest'],
                'manifest_sha256':payload['manifest_sha256'],'import_id':manifest['import_id'],
                'official_split':manifest['official_split'],'group_ids':groups,
                'source_fingerprints':fingerprints,'records_digest':evaluation['sha256'],
                'source_rights_independently_approved':False,'metric_qualified':False}
    if kind=='official_evaluation_inventory':
        require(set(payload)=={'validation_import'},'SCIENTIFIC_OFFICIAL_INVENTORY_SCHEMA')
        record=_ref(conn,row,payload['validation_import'],kinds={'official_evaluation_import'})
        require(record['content']['official_split']=='validation','SCIENTIFIC_OFFICIAL_VALIDATION_SOURCE')
        from ml.ltx_lab import kubric_official as official
        root=Path(authority['dataset_roots']['official_evaluation']);entry=record['content']
        manifest=official.verify_manifest(root,entry['import_id'],expected_manifest_digest=entry['manifest_digest'])
        inventory=official.test_inventory(manifest['source']['documents'])
        return {'dataset_digest':dataset,'official_split':'test','inventory_digest':digest(inventory),
            'publisher_inventory':inventory,'validation_import':payload['validation_import'],'metadata_only':True,
            'test_archive_downloaded':False,'test_media_opened':False,'source_fingerprints_verified':False}
    if kind=='final_cohort':
        require(set(payload)=={'inventory','group_ids'},'SCIENTIFIC_OFFICIAL_COHORT_SCHEMA')
        inventory=_ref(conn,row,payload['inventory'],kinds={'official_evaluation_inventory'})
        entry=inventory['content'];groups=payload['group_ids']
        require(type(groups)is list and groups==sorted(set(groups))and 1<=len(groups)<=200
                and set(groups)<=set(entry['publisher_inventory']['group_ids']),'SCIENTIFIC_OFFICIAL_COHORT_GROUPS')
        from .model_lab_power_registration import publisher_group_identity
        from ml.ltx_lab import kubric_official as official
        records=[{'source_group_id':group,'source_fingerprint':publisher_group_identity(entry['publisher_inventory']['source']['sha256'],official.tiny.REPOSITORY_REVISION,group),
            'source_identity_kind':'publisher_archive_group','records':16,
            'sample_ids_sha256':digest([group+'-cam'+str(index).zfill(2)for index in range(16)])}for group in groups]
        previous=conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s',(row['id'],)).fetchone()
        cohort_digest=digest({'selector':payload,'groups_digest':digest(records)})
        if previous:
            require(previous['cohort_digest']==cohort_digest and previous['group_records']==records,'SCIENTIFIC_OFFICIAL_COHORT_IMMUTABLE')
        else:
            require(not conn.execute('SELECT 1 FROM model_lab_heldout_exposures WHERE workspace_id=%s AND dataset_id=%s AND source_group_id=ANY(%s)',
                (row['workspace_id'],row['dataset_id'],groups)).fetchone(),'SCIENTIFIC_OFFICIAL_COHORT_SPENT')
            conn.execute('INSERT INTO model_lab_final_cohorts(campaign_id,workspace_id,dataset_id,head_epoch,dataset_manifest_digest,split_sha256,cohort_digest,group_records,groups_digest)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                (row['id'],row['workspace_id'],row['dataset_id'],row['head_epoch'],dataset,entry['inventory_digest'],cohort_digest,jsonb(records),digest(records)))
        return {'dataset_digest':dataset,'cohort_digest':cohort_digest,'groups_digest':digest(records),
            'inventory_digest':entry['inventory_digest'],'groups':len(groups),'metadata_only':True,
            'source_identity_kind':'publisher_archive_group','actual_test_fingerprint_audit_required':True,
            'test_media_opened':False}
    if kind=='inference_settings':
        from services.workers.media.native import conditioned_ltx_profile as pins
        from . import model_lab_endpoint_protocol as endpoints
        fields={'settings','settings_digest','generation_seeds'}
        selected=None
        if 'endpoint_protocol'in payload:
            fields|={'endpoint_protocol','statistical_protocol_sha256'}
            selected=endpoints.validate_selection(payload['endpoint_protocol'])
            require(payload.get('statistical_protocol_sha256')==selected['statistical_protocol_sha256'],
                'SCIENTIFIC_INFERENCE_STATISTICAL_PROTOCOL')
        require(set(payload)==fields and digest(payload['settings'])==payload['settings_digest'],
                'SCIENTIFIC_INFERENCE_SETTINGS')
        settings=payload['settings'];seeds=payload['generation_seeds']
        expected={'pipeline':'ltx_pipelines.ti2vid_two_stages','stage_1':'joint-av','stage_1_steps':30,
            'stage_2':'video-refine-preserve-stage1-audio','precision':'bfloat16','adapter_strength':1.0,
            'frame_rate':24,'base_revision':pins.UPSTREAM_REVISION,'native_source_revision':pins.NATIVE_SOURCE_REVISION,
            'base_checkpoint_digest':pins.CHECKPOINT_DIGEST,'components_digest':digest(pins.snapshot_manifest())}
        require(type(settings)is dict and all(type(settings.get(k))is type(v)and settings[k]==v for k,v in expected.items())
                and type(seeds)is list and 1<=len(seeds)<=8 and seeds==sorted(set(seeds))
                and all(type(seed)is int and 0<=seed<=2147483647 for seed in seeds)
                and settings.get('parameters',{}).get('seed')in seeds,'SCIENTIFIC_INFERENCE_PARITY')
        from services.workers.media.native import story_video_spec
        params=settings['parameters']
        require(story_video_spec.settings('video-ltx25','Frozen protocol controls.',params)==
                story_video_spec.settings('video-ltx25','Frozen protocol controls.',{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':params['seed']}),
                'SCIENTIFIC_INFERENCE_PARAMETERS')
        return {'dataset_digest':dataset,**deepcopy(payload)}
    if kind=='baseline':
        require(set(payload)=={'experiment_ids','inference_settings','cohort_digest'},'SCIENTIFIC_BASELINE_SCHEMA')
        from . import model_lab_campaigns as flow
        from .model_lab_power_registration import _case_settings
        import json
        from ml.ltx_lab import kubric_official as official
        matrix=flow._matrix(conn,row)['content'];cohort=matrix['validation_cohort']
        require(payload['cohort_digest']==cohort['cohort_digest'],'SCIENTIFIC_BASELINE_COHORT')
        settings=_ref(conn,row,payload['inference_settings'],kinds={'inference_settings'})
        require(payload['inference_settings']==matrix['inference_settings'],'SCIENTIFIC_BASELINE_SETTINGS')
        imported_source=_ref(conn,row,cohort['official_import'],kinds={'official_evaluation_import'})
        root=Path(authority['dataset_roots']['official_evaluation']);entry=imported_source['content']
        manifest=official.verify_manifest(root,entry['import_id'],expected_manifest_digest=entry['manifest_digest'])
        samples={value['sample_id']:value for value in map(json.loads,official.read_private(root/manifest['evaluation']['records_file']).splitlines())}
        parents=_native_parents(conn,row,payload['experiment_ids']);covered=set()
        from .model_lab_production_jobs import canonical_child_receipt
        for parent in parents:
            sample=parent.get('evaluation_sample')or parent.get('campaign_scope')
            require(type(sample)is dict and sample['sample_id']in cohort['sample_ids'],'SCIENTIFIC_BASELINE_SAMPLE_BINDING')
            source=samples[sample['sample_id']];seed=sample['seed']
            require(parent['settings_digest']==_case_settings(settings,seed),'SCIENTIFIC_BASELINE_PARITY')
            if 'caption_style'in sample:
                require(sample['source_manifest_digest']==entry['manifest_digest']and sample['group_id']==source['group_id']
                    and parent['prompt_digest']==hashlib.sha256(source['caption_'+sample['caption_style']].encode()).hexdigest()
                    and parent['reference_digest']==(source['provenance']['reference_sha256']if sample['conditioning']=='first_frame'else None),
                    'SCIENTIFIC_BASELINE_SOURCE_BINDING')
            child=conn.execute("SELECT id FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=%s AND payload->'model_lab_production_context'->>'variant'='baseline'",(row['workspace_id'],parent['id'])).fetchall()
            require(len(child)==1,'SCIENTIFIC_BASELINE_ORIGINAL_CHILD')
            actual=canonical_child_receipt(conn,child[0]['id'],row['workspace_id'])
            require(actual['variant']=='baseline'and actual['adapter_sha256']is None,'SCIENTIFIC_BASELINE_UNMODIFIED_BASE')
            covered.add((sample['sample_id'],seed))
        require(covered=={(sample,seed)for sample in cohort['sample_ids']for seed in settings['content']['generation_seeds']},
                'SCIENTIFIC_BASELINE_COMPLETE_FROZEN_COHORT')
        return {'dataset_digest':dataset,'cohort_digest':cohort['cohort_digest'],
                'settings_digest':settings['content']['settings_digest'],'parent_receipts_digest':digest(parents),
                'canonical_experiments':payload['experiment_ids'],'matched_cases':len(parents),
                'scope':'production-baseline-qualification; T0 controls remain separate'}
    if kind=='power_design':
        from .model_lab_power_registration import validate_power
        return validate_power(conn,row,payload,authority)
    if kind=='matrix_freeze':
        from ml.ltx_lab import campaign
        from .model_lab_campaigns import _source_reviews,_budget
        required={'comparisons','execution_envelope','campaign_budget','cohort_digest','scientific_dependencies','matrix_digest','inference_settings','validation_cohort','serving_runtime','pair_budget','final_protocol'}
        from . import model_lab_endpoint_protocol as endpoints
        if 'endpoint_protocol'in payload:
            required|={'endpoint_protocol','statistical_protocol_sha256'}
            selected=endpoints.validate_selection(payload['endpoint_protocol'])
            require(payload.get('statistical_protocol_sha256')==selected['statistical_protocol_sha256'],
                'SCIENTIFIC_MATRIX_STATISTICAL_PROTOCOL')
        require(set(payload)==required,'SCIENTIFIC_MATRIX_SCHEMA')
        # A limited pair-only metric cannot authorize the mandatory T0/safety/
        # final campaign shapes. Reject before any dataset/serving preparation.
        dependencies=payload['scientific_dependencies']
        require(type(dependencies)is dict and set(dependencies)=={'metric_qualification','power_design','rights'},'SCIENTIFIC_MATRIX_DEPENDENCIES')
        metric=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s',
            (row['id'],dependencies['metric_qualification'])).fetchone()
        require(metric and metric['workspace_id']==row['workspace_id'] and metric['head_epoch']==row['head_epoch']
            and metric['kind']=='metric_qualification' and digest(metric['content'])==dependencies['metric_qualification'],
            'SCIENTIFIC_MATRIX_DEPENDENCIES')
        from .model_lab_grounded_qualification import require_input_shapes,CAMPAIGN_INPUT_SHAPES
        require_input_shapes(metric['content'],CAMPAIGN_INPUT_SHAPES)
        from .model_lab_campaign_results import _protocol_binding,canonical_perceived_design
        settings_record=_ref(conn,row,payload['inference_settings'],kinds={'inference_settings'})
        selected=_protocol_binding(metric['content'],settings_record['content'],payload)
        if selected is not None:
            power_record=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s',
                (row['id'],dependencies['power_design'])).fetchone()
            require(power_record,'SCIENTIFIC_MATRIX_CURRENT_PERCEIVED_POWER')
            canonical_perceived_design(conn,row,metric,settings_record,payload,power_record,authority)
        reviewed=_source_reviews(conn,row)
        require(reviewed['approve']>=3 and not reviewed['reject']and not reviewed['needs_correction'], 'SCIENTIFIC_SOURCE_REVIEW_REQUIRED')
        envelope=payload['execution_envelope'];budget=_budget(payload['campaign_budget'])
        pair_budget=payload['pair_budget']
        require(type(pair_budget)is dict and set(pair_budget)=={'max_execution_seconds','max_storage_bytes','retention_days'}
            and type(pair_budget['max_execution_seconds'])is int and 300<=pair_budget['max_execution_seconds']<=7200
            and type(pair_budget['max_storage_bytes'])is int and 8*1024**2<=pair_budget['max_storage_bytes']<=2*1024**3
            and type(pair_budget['retention_days'])is int and 1<=pair_budget['retention_days']<=30
            and budget['max_wall_seconds']<=pair_budget['retention_days']*86400,
            'SCIENTIFIC_PAIR_BOUNDARY_BUDGET')
        from . import model_lab_production as serving
        serving_document,serving_authority_sha256,_=serving._document()
        require(payload['serving_runtime']==serving_document['runtime'],'SCIENTIFIC_SERVING_RUNTIME_CHANGED')
        envelope_fields={'max_steps','max_wall_seconds','max_storage_bytes','max_peak_vram_bytes','physical_devices'}
        require(type(envelope)is dict and set(envelope)in(envelope_fields,envelope_fields|{'max_pipeline_wall_seconds'})
                and type(envelope['max_steps'])is int and 1<=envelope['max_steps']<=2000
                and type(envelope['max_wall_seconds'])is int and 60<=envelope['max_wall_seconds']<=7200
                and type(envelope['max_storage_bytes'])is int and 1024**2<=envelope['max_storage_bytes']<=256*1024**3
                and type(envelope['max_peak_vram_bytes'])is int and 0<envelope['max_peak_vram_bytes']<=80*1024**3
                and envelope['physical_devices']in([0],[4])and all(type(value)is int for value in envelope['physical_devices']),
                'SCIENTIFIC_MATRIX_ENVELOPE')
        from services.model_lab import campaign_matrix
        pipeline_cap=campaign_matrix.pipeline_cap(envelope)
        require(pipeline_cap<=budget['max_wall_seconds'],'SCIENTIFIC_PIPELINE_CAMPAIGN_BUDGET')
        from ml.ltx_lab.campaign_inputs import metadata_records
        roots=authority.get('dataset_roots',{})
        require(roots.get('training')==str(core._dataset_root()),'SCIENTIFIC_TRAINING_ROOT')
        records=metadata_records(core._dataset_root(),_training_import_id(imported,core._dataset_root()),dataset)
        validation=payload['validation_cohort']
        require(type(validation)is dict and set(validation)=={'official_import','sample_ids','group_ids','cohort_digest'},'SCIENTIFIC_VALIDATION_COHORT')
        official_record=_ref(conn,row,validation['official_import'],kinds={'official_evaluation_import'})
        require(official_record['content']['official_split']=='validation','SCIENTIFIC_VALIDATION_ONLY_SELECTION')
        from ml.ltx_lab import kubric_official as official
        import json
        official_root=Path(roots['official_evaluation']);entry=official_record['content']
        manifest=official.verify_manifest(official_root,entry['import_id'],expected_manifest_digest=entry['manifest_digest'])
        evaluation_rows=[json.loads(line)for line in official.read_private(official_root/manifest['evaluation']['records_file']).splitlines()]
        sample_map={sample['sample_id']:sample for sample in evaluation_rows}
        validation_ids=validation['sample_ids']
        require(type(validation_ids)is list and 1<=len(validation_ids)<=1024 and validation_ids==sorted(set(validation_ids))
                and set(validation_ids)<=set(sample_map)
                and validation['group_ids']==sorted({sample_map[sample]['group_id']for sample in validation_ids})
                and validation['cohort_digest']==digest({key:value for key,value in validation.items()if key!='cohort_digest'}),
                'SCIENTIFIC_VALIDATION_COHORT_PINS')
        from .model_lab_grounded_qualification import require_unreserved_groups
        require_unreserved_groups(conn,row,entry,validation['group_ids'])
        import stat
        snapshot_bytes=0
        root=core._dataset_root().resolve()
        for record in records:
            path=root/record['video']
            require(path.resolve()==path and path.is_relative_to(root),'SCIENTIFIC_TRAINING_SNAPSHOT_PATH')
            info=path.stat();require(stat.S_ISREG(info.st_mode)and 0<info.st_size<=256*1024**2,'SCIENTIFIC_TRAINING_SNAPSHOT_SIZE')
            snapshot_bytes+=info.st_size
        checked=campaign_matrix.validate_comparisons(payload,records,dataset_digest=dataset,
            settings=settings_record['content'],validation_ids=validation_ids)
        native_calls=checked['planned_native_operations']
        require(native_calls<=budget['max_native_operations'],'SCIENTIFIC_ALL_NATIVE_WORK_BUDGET')
        # Every real paired serving parent orchestrates nine calls in addition
        # to the full comparison's bounded sixteen-call allowance. Reserve all
        # canonical agent/media quote ceilings before freezing, not per subset.
        parents=sum(len({(case['sample_id'],case['seed'])for case in item['inference_schedule']})for item in payload['comparisons'])
        media=sum(len(item['inference_schedule'])for item in payload['comparisons'])
        from services.workers.media.native.story_video_spec import PRICE_CREDITS
        require((len(payload['comparisons'])*16+parents*9)*20+media*PRICE_CREDITS<=budget['max_credits'],'SCIENTIFIC_ALL_AGENT_AND_MEDIA_WORK_BUDGET')
        require(payload['matrix_digest']==digest({key:value for key,value in payload.items()if key!='matrix_digest'}),
                'SCIENTIFIC_MATRIX_DIGEST')
        cohort=conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s',(row['id'],)).fetchone()
        require(cohort and cohort['head_epoch']==row['head_epoch']and cohort['cohort_digest']==payload['cohort_digest'], 'SCIENTIFIC_MATRIX_COHORT')
        dependencies=payload['scientific_dependencies']
        require(type(dependencies)is dict and set(dependencies)=={'metric_qualification','power_design','rights'},'SCIENTIFIC_MATRIX_DEPENDENCIES')
        for name,checksum in dependencies.items():
            record=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s', (row['id'],checksum)).fetchone()
            require(record and record['head_epoch']==row['head_epoch']and digest(record['content'])==checksum
                    and record['kind']==('distribution_rights'if name=='rights'else name),'SCIENTIFIC_MATRIX_DEPENDENCIES')
        power=conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s",(row['id'],dependencies['power_design'])).fetchone()
        coverage=power['content'].get('engineering_calibration_coverage',{})
        for item in payload['comparisons']:
            native=item.get('native_config')
            if native is None:continue
            configs=native['alternatives'].values()if campaign_matrix.deferred(native)else[native]
            for config in configs:
                calibration=coverage.get(config['config_digest'])
                expected_envelope={key:config[key]for key in('steps','max_wall_seconds','max_output_bytes')}
                expected_envelope['max_pipeline_wall_seconds']=pipeline_cap
                require(calibration and calibration.get('exact_native_config')==config
                    and calibration.get('dataset_digest')==dataset and calibration.get('records_digest')==config['records_digest']
                    and calibration.get('recipe_digest')==config['recipe_digest']
                    and calibration.get('physical_device')==config['physical_device']
                    and calibration.get('envelope')==expected_envelope,
                    'SCIENTIFIC_EXACT_NATIVE_CALIBRATION_REQUIRED')
        from . import model_lab_campaign_final as final
        inventory_record=_ref(conn,row,payload['final_protocol']['inventory'],kinds={'official_evaluation_inventory'})
        protocol=final.validate_protocol(payload['final_protocol'],cohort=cohort,
            inventory=inventory_record['content']['publisher_inventory'],settings_digest=settings_record['content']['settings_digest'],generation_seeds=settings_record['content']['generation_seeds'],pair_budget=pair_budget)
        validation_budget={key:budget[key]-protocol['budget'][key]for key in budget}
        _budget(validation_budget)
        require(native_calls<=validation_budget['max_native_operations']and
            (len(payload['comparisons'])*16+parents*9)*20+media*PRICE_CREDITS<=validation_budget['max_credits'],
            'SCIENTIFIC_FINAL_BUDGET_EARMARK')
        derived={'dataset_digest':dataset,**deepcopy(payload),'planned_native_operations':native_calls,'validation_schedule_digest':checked['validation_schedule_digest'],
                'validation_budget':validation_budget,'full_training_input_snapshot_bytes':snapshot_bytes,'serving_authority_sha256':serving_authority_sha256}
        references={row['reference']:row for row in evaluation_rows if row['sample_id']in validation_ids}
        reference_bytes=len(references)*33*1024**2
        derived['reference_storage_reservation_bytes']=reference_bytes
        from .model_lab_campaigns import work_commitments
        committed=work_commitments(derived,[item['id']for item in payload['comparisons']])
        require(committed['storage_bytes']<=validation_budget['max_storage_bytes'],'SCIENTIFIC_CUMULATIVE_STORAGE_BUDGET')
        derived['full_work_commitments']=committed
        return derived
    if kind=='operating_cost_qualification':
        from .model_lab_campaign_economics import validate_pricing
        return validate_pricing(conn,row,payload,authority)
    if kind=='engineering_calibration':
        from .model_lab_engineering_calibration import validate_calibration
        return validate_calibration(conn,row,payload,authority)
    if kind in{'validation_measurements','human_measurements','technique_result','final_evaluation','no_release_report','release_publication','actual_final_source_audit','final_measurements','operating_cost_measurements','independent_review','release_rights','release_exception','statistical_design_review','operational_design_record','critical_safety_evaluation_record','campaign_budget','budget_calibration'}:
        from . import model_lab_campaign_results as results
        return results.validate(conn,row,kind,payload,authority)
    if kind=='distribution_rights':
        require(set(payload)=={'scope','base_revision','dataset_license','approval_record_sha256','expires_at'}
                and payload['scope']=='noncommercial_research'and payload['base_revision']==curriculum.POLICY['base_revision']
                and type(payload['dataset_license'])is str and 1<=len(payload['dataset_license'])<=160
                and curriculum.SHA.fullmatch(str(payload['approval_record_sha256'])),'SCIENTIFIC_RIGHTS_SCOPE')
        from .model_lab_campaigns import _timestamp
        from .db import now
        require(_timestamp(payload['expires_at'])>now(),'SCIENTIFIC_RIGHTS_EXPIRED')
        approval=_proof(authority,payload['approval_record_sha256'])
        require(approval.get('scope')==payload['scope']and approval.get('base_revision')==payload['base_revision']
                and approval.get('dataset_digest')==dataset and approval.get('signed_approver_id')
                and approval.get('training_and_private_evaluation_approved')is True,'SCIENTIFIC_RIGHTS_RECORD')
        return {'dataset_digest':dataset,**deepcopy(payload),'distribution_approved':False}
    # Final success/release must not be bootstrapped from arbitrary JSON. These
    # kinds use their actual canonical execution/review registrars below.
    raise ValueError('SCIENTIFIC_CANONICAL_EXECUTION_REGISTRAR_REQUIRED')


def register_from_file(conn,campaign_id,path,*,workspace_id,operator_id,expected_sha256):
    """Local verifier bridge only. The web API never calls this path loader."""
    # Actual scientific mutation follows the same lock order as comparison and
    # metric-preregistration admission. Read-only exports acquire no such lock.
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace_id,)).fetchone()
    row=core._operator_campaign(conn,campaign_id,workspace_id,operator_id)
    try:
        authority,authority_sha=_authority();envelope,file_sha=core._private_record(path,maximum=32*1024**2)
        require(file_sha==expected_sha256 and set(envelope)=={'algorithm','manifest','signature'}and envelope['algorithm']=='Ed25519',
                'SCIENTIFIC_ENVELOPE')
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from ml.ltx_lab.spec import packed
        manifest=envelope['manifest']
        Ed25519PublicKey.from_public_bytes(base64.b64decode(authority['public_key'],validate=True)).verify(
            base64.b64decode(envelope['signature'],validate=True),packed(manifest))
        require(type(manifest)is dict and set(manifest)=={'schema_version','campaign_id','workspace_id','head_epoch','dataset_digest','kind','slot','payload'}
                and manifest['schema_version']==SCHEMA and manifest['campaign_id']==campaign_id
                and manifest['workspace_id']==workspace_id and manifest['head_epoch']==row['head_epoch']
                and type(manifest['head_epoch'])is int and manifest['dataset_digest']==_imported(conn,row)['manifest_digest']
                and manifest['kind']in authority['allowed_kinds']and core.ID.fullmatch(str(manifest['slot'])),
                'SCIENTIFIC_MANIFEST_SCOPE')
        kind=manifest['kind']
        previous=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind=%s AND slot=%s',
            (campaign_id,kind,manifest['slot'])).fetchone()
        if previous:
            require(previous['workspace_id']==workspace_id and previous['head_epoch']==row['head_epoch']
                and previous['envelope_sha256']==file_sha and previous['authority_sha256']==authority_sha
                and digest(previous['content'])==previous['content_sha256']
                and core._private_record(path,maximum=32*1024**2)[1]==file_sha and _authority()[1]==authority_sha,
                'SCIENTIFIC_ORIGINAL_RECORD_CHANGED')
            return {'evidence_id':previous['id'],'digest':previous['content_sha256'],'kind':kind}
        checked=_validate(conn,row,kind,manifest['payload'],authority)
        units=checked.pop('_unit_documents',[]);measurements=checked.pop('_measurement_documents',[]);completion=checked.pop('_attempt_completion',None)
        independent=checked.pop('_independent_review',None)
        content={'status':'verified',**checked}
        require(core._private_record(path,maximum=32*1024**2)[1]==file_sha and _authority()[1]==authority_sha,'SCIENTIFIC_SOURCE_CHANGED')
    except Exception as error:
        from fastapi import HTTPException
        if isinstance(error,HTTPException):raise
        fail(409,'model_lab_scientific_record_unverified','The typed verifier evidence, canonical dependencies or authority cannot be verified.')
    previous=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind=%s AND slot=%s',
                          (campaign_id,kind,manifest['slot'])).fetchone()
    if previous:
        if previous['content_sha256']!=digest(content)or previous['envelope_sha256']!=file_sha:
            fail(409,'model_lab_scientific_record_conflict','This immutable scientific slot already has different evidence.')
        return {'evidence_id':previous['id'],'digest':previous['content_sha256'],'kind':kind}
    ident=uid('scientific')
    conn.execute('INSERT INTO model_lab_scientific_records(id,campaign_id,workspace_id,head_epoch,kind,slot,authority_sha256,envelope_sha256,content,content_sha256,operator_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
        (ident,campaign_id,workspace_id,row['head_epoch'],kind,manifest['slot'],authority_sha,file_sha,jsonb(content),digest(content),operator_id))
    for document in measurements:
        record=document['measurement'];experiment=document['experiment_id']
        require(document.get('measurement_sha256')==digest(record),'SCIENTIFIC_MEASUREMENT_DIGEST')
        key=(experiment,record['sample_id'],record['variant'],record['metric_id'])
        previous_measurement=conn.execute('SELECT measurement_sha256 FROM model_lab_measurements WHERE experiment_id=%s AND sample_id=%s AND variant=%s AND metric_id=%s',key).fetchone()
        require(not previous_measurement or previous_measurement['measurement_sha256']==digest(record),'SCIENTIFIC_MEASUREMENT_IMMUTABLE')
        if not previous_measurement:conn.execute('INSERT INTO model_lab_measurements(experiment_id,sample_id,variant,metric_id,measurement,measurement_sha256)VALUES(%s,%s,%s,%s,%s,%s)',(*key,jsonb(record),digest(record)))
    if units:
        require(sorted(digest(value)for value in units)==content['unit_digests'],'SCIENTIFIC_UNIT_DIGESTS')
    for unit in units:
        require(unit['campaign_id']==campaign_id and unit['workspace_id']==workspace_id and unit['head_epoch']==row['head_epoch'],'SCIENTIFIC_UNIT_SCOPE')
        checksum=digest(unit);existing=conn.execute('SELECT * FROM model_lab_measurement_units WHERE content_sha256=%s',(checksum,)).fetchone()
        require(not existing or existing['content']==unit and existing['campaign_id']==campaign_id and existing['head_epoch']==row['head_epoch'],'SCIENTIFIC_UNIT_IMMUTABLE')
        if not existing:conn.execute('INSERT INTO model_lab_measurement_units(id,campaign_id,workspace_id,head_epoch,content,content_sha256,source_receipt_id)VALUES(%s,%s,%s,%s,%s,%s,%s)',(uid('measurement_unit'),campaign_id,workspace_id,row['head_epoch'],jsonb(unit),checksum,ident))
    if completion:
        attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s AND campaign_id=%s AND run_id=%s FOR UPDATE',(completion['attempt_id'],campaign_id,completion['run_id'])).fetchone()
        require(attempt and attempt['status']=='awaiting_evaluation','SCIENTIFIC_ORIGINAL_ATTEMPT_COMPLETION')
        conn.execute("UPDATE model_lab_campaign_attempts SET status='completed',receipt_id=%s,finished_at=now(),updated_at=now()WHERE id=%s",(ident,attempt['id']))
    if kind in SOURCES:
        conn.execute('INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)',
            (uid('curriculum_receipt'),campaign_id,'distribution_rights'if kind=='release_rights'else kind,manifest['slot'],SOURCES[kind],jsonb(content),digest(content)))
    if independent is not None:
        require(kind=='release_publication'and independent['candidate_digest']==content['candidate_digest']
            and independent['independent']is True and independent['blinded']is True
            and independent['decision']=='approve'and type(independent['reviewer_count'])is int
            and independent['reviewer_count']>=3,'SCIENTIFIC_RELEASE_INDEPENDENT_REVIEW')
        review={'status':'verified',**independent}
        conn.execute('INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)',
            (uid('curriculum_receipt'),campaign_id,'independent_review',manifest['slot'],'independent_human',jsonb(review),digest(review)))
    audit(conn,workspace_id,operator_id,'model_lab.scientific_record_registered',ident,{'kind':kind,'content_sha256':digest(content)})
    return {'evidence_id':ident,'digest':digest(content),'kind':kind}
