"""Synthetic metadata/transaction controls; never opens the sealed corpus."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from . import model_lab_campaign_final as final,model_lab_campaign_results as results
from .db import digest
from ml.ltx_lab import campaign,kubric_official as official
from services.model_lab import campaign_matrix


class Cursor:
    def __init__(self,rows):self.rows=rows
    def fetchone(self):return self.rows[0]if self.rows else None
    def fetchall(self):return self.rows


def plain(value):return getattr(value,'obj',value)


@pytest.fixture
def world(tmp_path,monkeypatch):
    from .model_lab_power_registration import publisher_group_identity
    from . import model_lab_campaigns as flow
    caps=tmp_path/'caps.json';caps.write_text(json.dumps({'schema_version':'ltx-campaign-server-caps-v1',
        'limits':{'max_wall_seconds':604800,'max_native_operations':100000,
                  'max_storage_bytes':2*1024**4,'max_credits':1000000}}));caps.chmod(0o600)
    monkeypatch.setenv('TULSHE_MODEL_LAB_CAMPAIGN_CAPS_FILE',str(caps))
    from . import model_lab_campaign_safety as scoped_safety
    monkeypatch.setattr(scoped_safety,'preflight',lambda *a,**k:{'synthetic_scope_only':True})
    row={'id':'campaign_A','workspace_id':'workspace_A','operator_id':'operator_A','head_epoch':3,'dataset_id':'kubric5d-tiny-v1'}
    groups=[f'scn{i:05d}'for i in range(9800,10000)]
    archive_sha=official.SPLITS['test']['sha256']
    inventory={'group_ids':groups,'media_accessed':False,'source':{'sha256':archive_sha}}
    group_records=[{'source_group_id':g,'source_fingerprint':publisher_group_identity(archive_sha,official.tiny.REPOSITORY_REVISION,g)}for g in groups]
    cohort={'campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':3,
        'cohort_digest':'b'*64,'group_records':group_records,'groups_digest':digest(group_records),'split_sha256':'c'*64}
    schedule=[{'sample_id':group+'-cam00','seed':seed,'settings_digest':'d'*64}for group in groups for seed in [42,43]]
    budget={'max_wall_seconds':14400,'max_native_operations':2000,'max_storage_bytes':1024**4,'max_credits':400000}
    protocol={'schema_version':final.PROTOCOL_SCHEMA,'inventory':{'evidence_id':'inventory','digest':'c'*64},
        'cohort_digest':cohort['cohort_digest'],'schedule':schedule,
        'safety_case_ids':['case_'+str(i)for i in range(300)],'minimum_independent_reviewers':3,
        'safety_inventory_sha256':'8'*64,
        'budget':budget,'selection_rule':campaign_matrix.SELECTION_RULE}
    definition=campaign.matrix();ids=[v['id']for v in definition['baseline_controls']+definition['trials']]+['R01','R02']
    runtime={'runtime_image_digest':'sha256:'+'1'*64,'executor_digest':'2'*64,'engine_digest':'3'*64}
    serving={'runtime_image_digest':'sha256:'+'4'*64,'executor_digest':'5'*64,'source_digest':'6'*64,
        'physical_device':0,'gpu_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'}
    matrix={'dataset_digest':'e'*64,'matrix_digest':'f'*64,'cohort_digest':cohort['cohort_digest'],
        'comparisons':[{'id':ident}for ident in ids],'final_protocol':protocol,
        'inference_settings':{'evidence_id':'settings','digest':'d'*64},'serving_runtime':serving,
        'serving_authority_sha256':'a'*64,'execution_envelope':{'physical_devices':[0]},
        'pair_budget':{'max_storage_bytes':64*1024**2,'retention_days':30},
        'full_training_input_snapshot_bytes':1024,
        'campaign_budget':{'max_wall_seconds':40000,'max_native_operations':10000,
            'max_storage_bytes':2*1024**4,'max_credits':1000000}}
    matrix_record={'content':matrix,'content_sha256':digest(matrix)}
    source_config={'runtime':runtime,'matrix_digest':matrix['matrix_digest']}
    source_run={'id':'source_run','campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':3,
        'config':source_config,'config_sha256':digest(source_config),'status':'blocked'}
    w=SimpleNamespace(row=row,cohort=cohort,inventory=inventory,protocol=protocol,matrix=matrix,
        matrix_record=matrix_record,source_run=source_run,records={},attempts={},runs={'source_run':source_run},
        exposures=[],events=[],verified=[],reservations=[],commits=0,importer_calls=0,storage=[],dispatches={})
    w.real_post_open_audit=final._post_open_audit
    def add(kind,slot,content,ident=None):
        r={'id':ident or 'record_'+slot,'campaign_id':row['id'],'workspace_id':row['workspace_id'],
            'head_epoch':3,'kind':kind,'slot':slot,'content':content,'content_sha256':digest(content)}
        w.records[(kind,slot)]=r;return r
    inv=add('official_evaluation_inventory','inventory',{'official_split':'test','publisher_inventory':inventory,
        'inventory_digest':'c'*64},'inventory')
    settings=add('inference_settings','settings',{'settings_digest':'d'*64,'generation_seeds':[42,43]},'settings')
    power=add('power_design','power',{'request_sha256':'7'*64},'power')
    matrix['scientific_dependencies']={'power_design':power['content_sha256']}
    # Reference IDs/digests are genuine within this synthetic canonical store.
    protocol['inventory']['digest']=inv['content_sha256'];matrix['inference_settings']['digest']=settings['content_sha256']
    for ident in ids:
        content={'status':'verified','comparison_id':ident,'attempt_id':'attempt_'+ident,
            'dataset_digest':'e'*64,'matrix_digest':'f'*64,'selection_split':'validation',
            'recipe_digest':digest({'recipe':ident}),'executed_recipe_digest':digest({'recipe':ident}),
            'candidate_digest':None if ident.startswith('B-')else digest({'adapter':ident}),
            'primary_gain':.2 if ident=='S05'else 999. if ident=='R01'else -.5 if ident=='R02'else .1}
        add('technique_result',ident,content)
        cfg={'native_config':{'trial_id':ident,'recipe':{'training_seed':42}},
             'recipe_digest':content['recipe_digest']}
        if ident.startswith('R'):
            cfg['native_config']={'trial_id':'S05','recipe':{'training_seed':43 if ident=='R01'else 44}}
            cfg['selected_from_validation']={'trial_id':'S05'}
        attempt={'id':'attempt_'+ident,'run_id':'source_run','campaign_id':row['id'],'comparison_id':ident,
            'config':cfg,'config_sha256':digest(cfg),'status':'completed','native_action_id':'action_'+ident}
        w.attempts[attempt['id']]=attempt
    class Connection:
        def execute(self,sql,args=()):
            if sql.startswith('SELECT pg_advisory'):return Cursor([])
            if 'FROM model_lab_scientific_records'in sql:
                if "kind='technique_result'"in sql:
                    return Cursor([r for(k,s),r in w.records.items()if k=='technique_result'])
                if "kind='power_design'"in sql:return Cursor([power]if args[1]==power['content_sha256']else[])
                return Cursor([w.records[(args[1],args[2])]]if(args[1],args[2])in w.records else[])
            if sql.startswith('INSERT INTO model_lab_scientific_records'):
                ident,camp,workspace,head,kind,slot,auth,envelope,content,checksum,operator=args
                add(kind,slot,plain(content),ident);assert w.records[(kind,slot)]['content_sha256']==checksum
                return Cursor([])
            if 'FROM model_lab_final_cohorts'in sql:return Cursor([cohort])
            if 'FROM model_lab_heldout_exposures'in sql:return Cursor(deepcopy(w.exposures))
            if sql.startswith('INSERT INTO model_lab_heldout_exposures'):
                workspace,dataset,group,fingerprint,camp,cohort_sha,receipt=args
                w.exposures.append({'workspace_id':workspace,'dataset_id':dataset,'source_group_id':group,
                    'source_fingerprint':fingerprint,'campaign_id':camp,'cohort_digest':cohort_sha,
                    'exposure_receipt_sha256':receipt});w.events.append('exposure');return Cursor([])
            if 'FROM model_lab_campaign_reservations'in sql:return Cursor(w.reservations)
            if sql.startswith('INSERT INTO model_lab_campaign_reservations'):
                w.reservations.append({'budget':plain(args[4])});return Cursor([])
            if 'FROM model_lab_campaign_dispatches'in sql:return Cursor([w.dispatches[args[0]]]if args[0]in w.dispatches else[])
            if 'FROM model_lab_campaign_attempts'in sql:
                if 'WHERE id='in sql:return Cursor([w.attempts[args[0]]])
                found=[a for a in w.attempts.values()if a['comparison_id']==args[-1]
                    and (a['run_id']==args[0]or a['campaign_id']==args[0])]
                return Cursor(found)
            if sql.startswith('INSERT INTO model_lab_campaign_attempts'):
                ident,run_id,camp,comparison,ordinal,config,checksum=args
                w.attempts[ident]={'id':ident,'run_id':run_id,'campaign_id':camp,'comparison_id':comparison,
                    'ordinal':ordinal,'config':plain(config),'config_sha256':checksum,'status':'pending'}
                return Cursor([])
            if sql.startswith('UPDATE model_lab_campaign_attempts'):
                attempt=w.attempts[args[0]];attempt['status']='awaiting_evaluation'if'awaiting_evaluation'in sql else'running'
                return Cursor([])
            if 'FROM model_lab_campaign_runs'in sql:
                if 'WHERE id='in sql:return Cursor([w.runs[args[0]]])
                return Cursor([])
            if sql.startswith('INSERT INTO model_lab_campaign_runs'):
                ident,camp,workspace,operator,session,head,request,key,request_hash,config,checksum=args
                run={'id':ident,'campaign_id':camp,'workspace_id':workspace,'operator_id':operator,'session_hash':session,
                    'head_epoch':head,'request_id':request,'request_hash':request_hash,'idempotency_key':key,
                    'config':plain(config),'config_sha256':checksum,'status':'running','lease_token':'lease'}
                w.runs[ident]=run;w.final_run=run;return Cursor([run])
            raise AssertionError('Unexpected SQL: '+sql)
    w.conn=Connection()
    monkeypatch.setattr(final.core,'require_current',lambda *args:None)
    monkeypatch.setattr(final.core,'_find',lambda *args,**kwargs:row)
    monkeypatch.setattr(final.flow,'_matrix',lambda *args:matrix_record)
    monkeypatch.setattr(final.flow,'scientific_scope',lambda *args,**kwargs:{'canonical_fixture':True})
    monkeypatch.setattr(final.flow,'authority',lambda conn,run,**kwargs:run)
    monkeypatch.setattr(final.flow,'dispatch_profile',lambda:{'value':{'device':0},'raw_sha256':'1'*64})
    monkeypatch.setattr(final.flow,'_public',lambda conn,run:run)
    monkeypatch.setattr(final.flow,'_event',lambda *args,**kwargs:w.events.append(args[3]))
    monkeypatch.setattr(final.flow,'reserve_storage',lambda conn,run,scope,amount,detail:w.storage.append(amount))
    monkeypatch.setattr(final.lab,'scope',lambda *args,**kwargs:({'user_id':'operator_A','token_hash':'session'},
        {'id':'workspace_A'}))
    monkeypatch.setattr(__import__('services.api.teams',fromlist=['require_stepup']),'require_stepup',lambda *args:None)
    def reference(conn,row,ref,**kwargs):
        candidates=[r for r in w.records.values()if r['id']==ref['evidence_id']]
        assert len(candidates)==1
        r=candidates[0];assert r['content_sha256']==ref['digest'];return r
    monkeypatch.setattr(final.evidence,'_ref',reference)
    monkeypatch.setattr(final.evidence,'_authority',lambda:({'dataset_roots':{'official_evaluation':str(tmp_path)}},'9'*64))
    expected_safety_ids=tuple(protocol['safety_case_ids'])
    def proof(authority,checksum):
        if checksum=='7'*64:return {'critical_safety_inventory':{'sha256':'8'*64}}
        assert checksum=='8'*64
        return {'schema_version':'ltx-critical-safety-case-inventory-v1',
            'cases':[{'case_id':case,'case_digest':digest(case)}for case in expected_safety_ids]}
    monkeypatch.setattr(final.evidence,'_proof',proof)
    monkeypatch.setattr(results,'verify_comparison_record',lambda conn,row,record:w.verified.append(record['content']['comparison_id'])or record['content'],raising=False)
    @contextmanager
    def tx():
        try:yield w.conn
        except BaseException:w.events.append('rollback');raise
        else:w.commits+=1;w.events.append('commit')
    monkeypatch.setattr(final,'transaction',tx)
    from services.model_lab import campaign_native
    ffmpeg=tmp_path/'ffmpeg';ffprobe=tmp_path/'ffprobe';ffmpeg.write_bytes(b'fixture');ffprobe.write_bytes(b'fixture')
    profile={'ffmpeg':str(ffmpeg),'dataset_root':str(tmp_path),'import_id':'1'*64,'dataset_digest':'e'*64}
    monkeypatch.setenv(campaign_native.CONFIG_ENV,'/private/synthetic-profile')
    monkeypatch.setattr(campaign_native,'load_profile',lambda _: {'value':profile})
    monkeypatch.setattr(campaign_native,'verify_host_receipt',lambda proof,source,attempt:{'adapter_sha256':digest({'adapter':attempt['comparison_id']})})
    receipt={'retained_original_scientific_proof':True}
    w.dispatches['action_S05']={'status':'completed','receipt':receipt,'receipt_sha256':digest(receipt)}
    monkeypatch.setattr(final,'_post_open_audit',lambda run,manifest,guard:{'official_import_id':'test_import',
        'official_evaluation_manifest_digest':'2'*64,'all_group_ids':groups,
        'actual_metadata_fingerprints':{g:digest(g)for g in groups},'hard_checks_passed':True,
        'source_object_asset_independence_verified':False,'independent_source_and_timing_reviews_required':True})
    w.add=add;w.request=SimpleNamespace(headers={'idempotency-key':'request_final'})
    w.body={'request_id':'final_request','matrix_digest':'f'*64,'budget':deepcopy(budget)}
    return w


def create(world):return final.create(world.conn,world.request,world.row['id'],deepcopy(world.body))


def test_selection_reverifies_all30_and_never_selects_best_repeat_seed(world):
    plan=final.metadata_plan(world.conn,world.row)
    assert len(world.verified)==30 and plan['selection']['selected_trial']=='S05'
    assert plan['selection']['training_seed']==42 and plan['selection']['heldout_used_for_selection']is False
    assert plan['selection']['repeat_lineage']['R01']['training_seed']==43
    assert plan['selection']['repeat_lineage']['R02']['training_seed']==44
    assert world.exposures==[]


def test_validation_gain_ties_use_original_trial_lexicographic_rule(world):
    for ident in ['S04','S05']:
        r=world.records[('technique_result',ident)];r['content']['primary_gain']=.2;r['content_sha256']=digest(r['content'])
    for ident in ['R01','R02']:
        a=world.attempts['attempt_'+ident];a['config']['selected_from_validation']['trial_id']='S04'
        a['config']['native_config']['trial_id']='S04';a['config_sha256']=digest(a['config'])
    assert final.metadata_plan(world.conn,world.row)['selection']['selected_trial']=='S04'


@pytest.mark.parametrize('damage',['missing_result','bad_record_hash','wrong_repeat','seed_selected','test_selected','nonfinite_gain'])
def test_unfinished_or_untrusted_selection_never_exposes_cohort(world,damage):
    if damage=='missing_result':del world.records[('technique_result','S00')]
    elif damage=='bad_record_hash':world.records[('technique_result','S00')]['content_sha256']='0'*64
    elif damage=='wrong_repeat':world.attempts['attempt_R01']['config']['selected_from_validation']['trial_id']='S00'
    elif damage=='seed_selected':world.attempts['attempt_S05']['config']['native_config']['recipe']['training_seed']=43
    else:
        r=world.records[('technique_result','S05')]
        r['content']['selection_split']='test'if damage=='test_selected'else'validation'
        if damage=='nonfinite_gain':r['content']['primary_gain']=True
        r['content_sha256']=digest(r['content'])
    with pytest.raises((ValueError,AssertionError)):final.metadata_plan(world.conn,world.row)
    assert world.exposures==[]


@pytest.mark.parametrize('field,value',[
    ('minimum_independent_reviewers',2),('safety_case_ids',['case_0']*300),
    ('schedule',[]),('selection_rule','choose-best-heldout'),
])
def test_final_minimums_and_no_reselection_are_immutable(world,field,value):
    world.protocol[field]=value
    with pytest.raises(ValueError):final.metadata_plan(world.conn,world.row)
    assert not world.exposures


def test_final_seed_set_is_complete_and_registered(world):
    world.protocol['schedule']=[case for case in world.protocol['schedule']if case['seed']==42]
    with pytest.raises(ValueError,match='COMPLETE_COHORT'):final.metadata_plan(world.conn,world.row)


def test_final_safety_inventory_ids_and_hash_must_match_registered_power(world):
    world.protocol['safety_case_ids'][0]='invented_case'
    with pytest.raises(ValueError,match='INVENTORY_CHANGED'):final.metadata_plan(world.conn,world.row)
    world.protocol['safety_case_ids'][0]='case_0';world.protocol['safety_inventory_sha256']='9'*64
    with pytest.raises(ValueError,match='POWER_BINDING'):final.metadata_plan(world.conn,world.row)


def test_http_cannot_supply_candidate_paths_or_completion_flags(world):
    for key in ['candidate_digest','training_path','qualified','selected_trial']:
        body={**world.body,key:'not permitted'}
        with pytest.raises(HTTPException)as error:final.create(world.conn,world.request,world.row['id'],body)
        assert error.value.status_code==422
    assert not hasattr(world,'final_run')and not world.exposures


def test_final_run_is_no_optimizer_and_reserves_earmark_without_reset(world):
    run=create(world)
    attempt=next(a for a in world.attempts.values()if a['comparison_id']=='F01')
    assert run['config']['operation']=='final_heldout'and attempt['config']['native_config']is None
    assert run['config']['runtime']==world.source_run['config']['runtime']
    assert run['config']['server_caps_sha256']and run['config']['pair_budget']==world.matrix['pair_budget']
    assert world.reservations[0]['budget']==world.body['budget']
    assert not world.exposures


def test_prior_uncertain_campaign_reservations_still_consume_ceiling(world):
    world.reservations.append({'budget':{**world.body['budget'],'max_credits':800000}})
    with pytest.raises(HTTPException)as error:create(world)
    assert error.value.status_code==409
    assert not hasattr(world,'final_run')and not world.exposures


def test_narrower_but_insufficient_final_budget_is_rejected_before_run_creation(world):
    world.body['budget']['max_native_operations']=1
    with pytest.raises(HTTPException)as error:create(world)
    assert error.value.status_code==409
    assert not hasattr(world,'final_run')


def importer(world,*,fail=False):
    def run(root,*,authorize_test,**kwargs):
        world.importer_calls+=1
        # The whole archive's exposure and its storage reservation are already
        # durable before any injected transport is permitted to read a body.
        assert world.commits>=1 and len(world.exposures)==200
        assert world.storage==[official.CAPS['retained_bytes']]
        record=authorize_test(official_evaluation_manifest_digest='c'*64,group_ids=world.inventory['group_ids'])
        assert record['recorded_before_read']is True
        if fail:raise OSError('synthetic transport failure')
        return {'import_id':'test_import','manifest_digest':'2'*64,'canonical_read_admission':record}
    return run


def test_exposure_is_committed_before_import_and_all200_groups_spent(world):
    run=create(world);response=final.open_heldout(run,lambda:None,importer=importer(world))
    assert response['official_import_id']=='test_import'and world.importer_calls==1
    assert len(world.exposures)==200
    source=world.records[('actual_final_source_audit',run['id'])]['content']
    assert source['source_object_asset_independence_verified']is False
    assert source['independent_source_and_timing_reviews_required']is True
    response=final.open_heldout(run,lambda:None,importer=lambda *a,**k:pytest.fail('must not import twice'))
    assert response['observed_original']is True and world.importer_calls==1


def test_import_failure_preserves_original_exposure_and_disallows_retry(world):
    run=create(world)
    with pytest.raises(OSError):final.open_heldout(run,lambda:None,importer=importer(world,fail=True))
    assert len(world.exposures)==200 and ('heldout_read_admission','failure-'+run['id'])in world.records
    with pytest.raises(ValueError):final.open_heldout(run,lambda:None,importer=lambda *a,**k:pytest.fail('no retry'))
    assert world.importer_calls==1


def test_prior_stage_exposure_blocks_before_import_callback(world):
    run=create(world);world.exposures.append({'source_group_id':world.inventory['group_ids'][0]})
    with pytest.raises(ValueError,match='ALREADY_EXPOSED'):
        final.open_heldout(run,lambda:None,importer=lambda *a,**k:pytest.fail('no read'))
    assert len(world.exposures)==1


def test_wrong_importer_inventory_cannot_use_committed_admission(world):
    run=create(world)
    def wrong(root,*,authorize_test,**kwargs):
        return authorize_test(official_evaluation_manifest_digest='0'*64,group_ids=world.inventory['group_ids'])
    with pytest.raises(ValueError,match='ADMISSION_CHANGED'):final.open_heldout(run,lambda:None,importer=wrong)
    assert len(world.exposures)==200


def test_historical_training_is_resolved_only_under_current_final_authority(world):
    run=create(world)
    source,attempt=final.source_training(world.conn,run)
    assert source['status']=='blocked'and attempt['comparison_id']=='S05'
    assert source['id']!=run['id']and attempt['config']['native_config']['recipe']['training_seed']==42


def test_final_resolver_requires_original_no_optimizer_outputs_and_source_audit(world):
    run=create(world);final.open_heldout(run,lambda:None,importer=importer(world))
    attempt=next(a for a in world.attempts.values()if a['comparison_id']=='F01')
    attempt['status']='awaiting_evaluation';run['status']='blocked'
    resolved=final.resolve_final_evaluation(world.conn,world.row,run['id'])
    assert set(resolved)=={'run','attempt','selection','cohort','actual_source_audit','expected_schedule','candidate_digest'}
    assert resolved['candidate_digest']==digest({'adapter':'S05'})
    assert len(resolved['expected_schedule'])==400
    attempt['config']['native_config']={'optimizer':'forbidden'};attempt['config_sha256']=digest(attempt['config'])
    with pytest.raises(ValueError,match='NO_OPTIMIZER'):final.resolve_final_evaluation(world.conn,world.row,run['id'])


def test_post_open_audit_rehashes_actual_synthetic_files_without_granting_independence(world,tmp_path,monkeypatch):
    # Real bounded private file hashing, with a synthetic manifest transport.
    # These bytes are neither images/videos nor any real dataset contents.
    rows=[];root=tmp_path
    for index in range(2):
        group=f'scn{9800+index:05d}';scene=root/'synthetic'/group
        paths={name:scene/('cam00.'+suffix)for name,suffix in [('video','mp4'),('pose','npz'),('reference','png')]}
        # Match the publisher scene/rgb/../metadata.json path contract.
        paths['video']=scene/'rgb/cam00.mp4';metadata=scene/'metadata.json'
        scene.mkdir(parents=True,mode=0o700);(scene/'rgb').mkdir(mode=0o700)
        content={name:('synthetic '+name+str(index)).encode()for name in paths}
        metadata.write_bytes(b'synthetic metadata'+str(index).encode());metadata.chmod(0o600)
        for name,path in paths.items():path.write_bytes(content[name]);path.chmod(0o600)
        rows.append({'group_id':group,'sample_id':group+'-cam00',
            **{name:str(path.relative_to(root))for name,path in paths.items()},
            'provenance':{'metadata_sha256':__import__('hashlib').sha256(metadata.read_bytes()).hexdigest(),
                **{name+'_sha256':__import__('hashlib').sha256(content[name]).hexdigest()for name in paths}}})
    records=root/'records.jsonl';records.write_bytes(b'\n'.join(json.dumps(r).encode()for r in rows));records.chmod(0o600)
    manifest={'official_split':'test','import_id':'synthetic-import','manifest_digest':'1'*64,
        'evaluation':{'records_file':records.name,'sha256':'2'*64,'group_ids':[r['group_id']for r in rows]}}
    monkeypatch.setattr(official,'verify_manifest',lambda *args,**kwargs:manifest)
    monkeypatch.setattr(official,'audit_cross_import_overlap',lambda *args,**kwargs:{'scene_id_overlap':[],
        'metadata_fingerprint_overlap':[],'exact_rgb_file_overlap_count':0,'perceptual_candidate_pairs':0,
        'independence_from_tiny_verified':False})
    audit=world.real_post_open_audit({},manifest,lambda:None)
    assert audit['actual_asset_files_verified']==8 and audit['hard_checks_passed']is True
    assert audit['source_object_asset_independence_verified']is False
    assert audit['retained_source_bytes']<=official.CAPS['retained_bytes']
    (root/rows[0]['pose']).write_bytes(b'mutated synthetic bytes')
    with pytest.raises(ValueError,match='ASSET_CHANGED'):world.real_post_open_audit({},manifest,lambda:None)


def test_dispatch_invokes_canonical_pairs_once_and_reports_no_safety_or_human_completion(world):
    run=create(world);calls=[]
    def pairs(run,attempt,guard):
        calls.append(attempt['id']);assert attempt['config']['native_config']is None
        return {'matched_pairs':400}
    result=final.dispatch(run,lambda:None,importer=importer(world),pairs=pairs)
    assert len(calls)==1 and result['optimizer_executed']is False
    assert result['critical_safety_results_verified']is False and result['human_reviews_supplied']==0
    assert result['quality_qualified']is False
    with pytest.raises(ValueError,match='ORIGINAL_STATUS_ONLY'):
        final.dispatch(run,lambda:None,pairs=lambda *a:pytest.fail('no second pair dispatch'))
    assert len(calls)==1
