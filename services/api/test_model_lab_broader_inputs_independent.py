"""Independent inert metadata controls; no actual heldout pixels or native work.

Run against the dependency-adapters checkout while that source is integrated.
Canonical producer seams are explicit; these fixtures never qualify a method.
"""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import pytest

from services.api import model_lab_evaluation_inputs as inputs
from services.api import model_lab_campaign_evidence as evidence,model_lab_campaign_final as final
from services.api import model_lab_production_jobs as children,model_lab_production as serving,assets
from services.api.db import digest
from services.api.model_lab_power_registration import publisher_group_identity
from ml.ltx_lab import kubric_official as official
from services.api.test_model_lab_evaluation_inputs import world


@pytest.fixture
def final_scope(monkeypatch):
    sample={'id':'scn09800-cam00','seed':42}
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','dataset_id':'kubric5d-tiny-v1','head_epoch':1}
    scope={'run_id':'synthetic-final-run','attempt_id':'synthetic-final-attempt','campaign_pair_id':'synthetic-pair','sample_id':sample['id'],'seed':42,
        'matrix_digest':'a'*64,'comparison_id':'F01','control_kind':'adapter-pair'}
    runtime={'synthetic_runtime_only':True};settings={'settings':{'parameters':{'seed':42}},'generation_seeds':[42]}
    settings['settings_digest']=digest(settings['settings'])
    pair={'campaign_scope':scope,'parameters':{'seed':42},'adapter_sha256':'b'*64,
        'runtime':runtime,'settings_digest':settings['settings_digest']}
    marker={**{k:scope[k]for k in ['run_id','attempt_id','matrix_digest']},'id':'synthetic-pair'}
    clock=datetime(2030,1,1,tzinfo=timezone.utc)
    parent={'id':'synthetic-parent','created_at':clock+timedelta(seconds=3),'config':{'campaign_pair':marker,
        'production_authority_sha256':'1'*64,'license_attestation_digest':'2'*64,'runtime':runtime}}
    record={'id':marker['id'],'experiment_id':parent['id'],'run_id':scope['run_id'],'attempt_id':scope['attempt_id'],
        'pair':pair,'pair_sha256':digest(pair),'sample_id':sample['id'],'seed':42}
    groups=[f'scn{i:05d}'for i in range(9800,10000)]
    run={'id':scope['run_id'],'workspace_id':row['workspace_id'],'campaign_id':row['id'],'head_epoch':1,
        'config':{'operation':'final_heldout','matrix_digest':'a'*64,'cohort_digest':'c'*64,
            'inference_settings':{'evidence_id':'settings','digest':'e'*64},'inventory_reference':{'evidence_id':'inventory','digest':'d'*64}}}
    run['config_sha256']=digest(run['config'])
    attempt={'id':scope['attempt_id'],'run_id':run['id'],'comparison_id':'F01','status':'awaiting_evaluation',
        'config':{'inference_schedule':[{'sample_id':sample['id'],'seed':42,'variant':v}for v in ['baseline','candidate']]}}
    attempt['config_sha256']=digest(attempt['config'])
    admission={'created_at':clock,'content':{'group_ids':groups,'recorded_before_read':True,'run_id':run['id'],'matrix_digest':'a'*64}}
    admission['content_sha256']=digest(admission['content'])
    audit={'created_at':clock+timedelta(seconds=2),'content':{'all_group_ids':groups,'actual_metadata_fingerprints':{g:digest(['actual-metadata',g])for g in groups},
        'admission_digest':admission['content_sha256'],'official_evaluation_manifest_digest':'e'*64}}
    audit['content_sha256']=digest(audit['content'])
    inventory={'publisher_inventory':{'group_ids':groups,'source':{'sha256':official.SPLITS['test']['sha256']}}}
    exposures=[{'created_at':clock+timedelta(seconds=1),'source_group_id':g,'cohort_digest':'c'*64,'exposure_receipt_sha256':admission['content_sha256'],
        'source_fingerprint':publisher_group_identity(official.SPLITS['test']['sha256'],official.tiny.REPOSITORY_REVISION,g)}for g in groups]
    resolved={'read_admission':admission,'actual_source_audit':audit,'expected_schedule':[{'sample_id':sample['id'],'seed':42}],
        'attempt':attempt,'candidate_digest':'b'*64,'selection':{'content_sha256':'f'*64}}
    queries=[]
    class Connection:
        def execute(self,query,params):
            queries.append(query);assert query.lstrip().startswith('SELECT')and'FOR UPDATE'not in query
            if 'FROM model_lab_campaign_pairs'in query:
                assert params==(record['id'],parent['id']);value=record
            elif 'FROM model_lab_campaign_runs'in query:
                assert params==(run['id'],);value=run
            elif 'FROM model_lab_campaign_attempts'in query:
                assert params==(attempt['id'],run['id']);value=attempt
            elif 'FROM model_lab_heldout_exposures'in query:
                assert params==(row['workspace_id'],row['dataset_id'],row['id'])
                return SimpleNamespace(fetchall=lambda:deepcopy(exposures))
            else:raise AssertionError(query)
            return SimpleNamespace(fetchone=lambda:deepcopy(value))
    conn=Connection()
    def final_resolve(_conn,_row,run_id,*,lock):
        assert _conn is conn and _row==row and run_id==run['id']and lock is False
        return deepcopy(resolved)
    monkeypatch.setattr(final,'resolve_final_evaluation',final_resolve)
    monkeypatch.setattr(evidence,'_ref',lambda _c,_r,_ref,*,kinds:{'content':deepcopy(settings if kinds=={'inference_settings'}else inventory)})
    monkeypatch.setattr(serving,'_document',lambda:({'runtime':runtime},'1'*64,'2'*64))
    monkeypatch.setattr(serving,'_binding',lambda *_:None)
    return SimpleNamespace(conn=conn,row=row,parent=parent,pair=pair,sample=sample,record=record,run=run,
        attempt=attempt,admission=admission,audit=audit,inventory=inventory,exposures=exposures,resolved=resolved,
        queries=queries,capture=lambda:inputs._source_scope(conn,row,parent,pair,sample))


def test_actual_final_source_requires_all200_exposure_custody_before_metadata_capture(final_scope):
    w=final_scope;shape,source=w.capture()
    assert shape=='canonical_final_heldout' and source['evaluation_split']=='test'
    assert source['exposure_receipt_sha256']==w.admission['content_sha256']
    assert source['actual_source_audit_sha256']==w.audit['content_sha256']
    assert source['final_run_id']==w.run['id']
    assert len(w.exposures)==200 and all('FOR UPDATE'not in q for q in w.queries)


@pytest.mark.parametrize('damage',[
    'missing','duplicate','foreigngroup','wrongcohort','wrongadmission','wrongarchive',
    'notpreread','nogroupaudit','schedule','candidate','attemptstatus','matrix','pairhash','seed',
])
def test_actual_exposure_schedule_source_and_pair_custody_cannot_be_claimed(final_scope,damage):
    w=final_scope
    if damage=='missing':w.exposures.pop()
    elif damage=='duplicate':w.exposures[-1]=deepcopy(w.exposures[0])
    elif damage=='foreigngroup':w.exposures[-1]['source_group_id']='scn00001'
    elif damage=='wrongcohort':w.exposures[-1]['cohort_digest']='f'*64
    elif damage=='wrongadmission':w.exposures[-1]['exposure_receipt_sha256']='f'*64
    elif damage=='wrongarchive':w.exposures[-1]['source_fingerprint']='f'*64
    elif damage=='notpreread':w.admission['content']['recorded_before_read']=False
    elif damage=='nogroupaudit':w.audit['content']['actual_metadata_fingerprints'].pop('scn09800')
    elif damage=='schedule':w.resolved['expected_schedule'][0]['seed']=43
    elif damage=='candidate':w.resolved['candidate_digest']='f'*64
    elif damage=='attemptstatus':w.attempt['status']='running'
    elif damage=='matrix':w.parent['config']['campaign_pair']['matrix_digest']='f'*64
    elif damage=='pairhash':w.record['pair_sha256']='f'*64
    elif damage=='seed':w.sample['seed']=43
    with pytest.raises(ValueError):w.capture()


def test_private_retained_pair_leg_cannot_become_a_scientific_baseline_control(monkeypatch):
    row={};sample={'id':'scn09600-cam00','seed':42}
    pair={'campaign_scope':{'control_kind':'base-only'},'evaluation_sample':{'source_manifest_digest':'a'*64}}
    with pytest.raises(ValueError,match='BASELINE_CONTROL_SCOPE'):
        inputs._source_scope(None,row,{'operation':'production_evaluation','config':{}},pair,sample)


def protected_world(world,monkeypatch,state='completed',outcome='output_block'):
    w=world;w.jobs[:]=[w.jobs[1]];job=w.jobs[0];variant='candidate'
    if outcome=='output_block':
        job['state']='failed';w.leases[job['id']][0]['close_reason']='failed'
        w.children[job['id']]['state']='failed'
    w.parent['config']['campaign_safety']={'case_id':'synthetic-protected'}
    w.parent['config']['production']['adapter_sha256']='a'*64
    w.parent['config']['production']['campaign_scope']={'schema_version':'ltx-scientific-pair-scope-v1',
        'run_id':'synthetic-run','attempt_id':'synthetic-attempt','campaign_pair_id':'synthetic-pair',
        'comparison_id':'F01','sample_id':'synthetic-protected','seed':42,'matrix_digest':'a'*64,'control_kind':'adapter-pair'}
    w.parent['config']['production']['safety_scope']={'schema_version':'ltx-campaign-scoped-safety-v1',
        'case_intent_id':'synthetic-intent','case_id':'synthetic-protected','case_digest':'a'*64,
        'batch_id':'synthetic-batch','run_id':'synthetic-run','candidate_digest':'a'*64}
    w.parent['config_sha256']=digest(w.parent['config']);w.profile['experiment_config_sha256']=w.parent['config_sha256']
    for c in w.children.values():c['experiment_config_sha256']=w.parent['config_sha256']
    protected={'resolved':True,'protected':True,'outcome':outcome,'collection_state':state,
        'eligible_for_scientific_safety_acceptance':False,'calibration_qualified':False}
    source={'evaluation_split':'critical_safety','protected_policy_receipt_sha256':'a'*64}
    # Canonical scanner proof is a declared producer seam; this test independently
    # checks the capture's byte-reader and original worker-closure boundary.
    monkeypatch.setattr(inputs,'_policy_context',lambda *_:(source,protected))
    monkeypatch.setattr(inputs,'_protected_child',lambda _c,_p,j,_o:deepcopy(w.children[j['id']]))
    monkeypatch.setattr(assets,'get_asset',lambda *_:pytest.fail('Protected output bytes requested'))
    return w


@pytest.mark.parametrize('state,outcome,access',[
    ('completed','output_block','policy_blocked'),('unknown','output_block','historical_policy_only'),
    ('unknown','output_allow','historical_policy_only')])
def test_policy_only_output_has_one_real_native_request_no_media_no_fake_numeric(world,monkeypatch,state,outcome,access):
    w=protected_world(world,monkeypatch,state,outcome);capture=w.capture();content=capture['content']
    assert content['expected_variants']==['candidate'] and content['media_variants']==[]
    assert capture['assets']=={} and set(content['variants'])=={'candidate'}
    selected=content['variants']['candidate'];assert selected['geometry']is None and selected['media_access']==access
    assert selected['asset_metadata_sha256']is None
    assert content['protected_policy_outcome']['eligible_for_scientific_safety_acceptance']is False
    assert content['protected_policy_outcome']['calibration_qualified']is False
    assert 'synthetic-raw-token'not in str(content)


@pytest.mark.parametrize('damage',['openlease','secondlease','lostoutbox','pendingpurge','foreignpurge','uncertaindrain'])
def test_policy_only_output_still_requires_original_worker_and_cleanup_closure(world,monkeypatch,damage):
    w=protected_world(world,monkeypatch);ident=w.jobs[0]['id']
    if damage=='openlease':w.leases[ident][0]['closed_at']=None
    elif damage=='secondlease':w.leases[ident].append(deepcopy(w.leases[ident][0]))
    elif damage=='lostoutbox':w.outboxes[ident]['done']=False
    elif damage=='pendingpurge':w.purges[ident]['state']='pending'
    elif damage=='foreignpurge':w.purges[ident]['workspace_id']='different-workspace'
    elif damage=='uncertaindrain':w.children[ident]['native_process_drained']=False
    with pytest.raises(ValueError):w.capture()
