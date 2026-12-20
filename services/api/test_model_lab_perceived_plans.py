"""Ephemeral real issuer signatures and inert server-clock/crypto seams.

No real DB, approval, metric qualification, person or native work is created.
"""
import base64
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
import pytest

from . import model_lab_perceived_plans as p,model_lab_campaign_evidence as evidence,crypto,operations
from .db import digest,now
from ml.ltx_lab.spec import packed
from ml.ltx_lab import perceived_camera as method
from ml.ltx_lab.test_perceived_camera import packet


@pytest.fixture
def world(tmp_path,monkeypatch):
    tmp_path.chmod(0o700);clock=now()-timedelta(seconds=1)
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1,'operator_id':'synthetic-operator'}
    prompt='Synthetic request for an apparent left pan; never actual media.'
    pair={'campaign_id':row['id'],'head_epoch':1,'prompt':prompt,'prompt_digest':hashlib.sha256(prompt.encode()).hexdigest(),
        'settings_digest':'e'*64,
        'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9'}}
    selected={'schema_version':p.ep.SELECTION,'primary_endpoint':p.ep.PERCEIVED,'statistical_protocol_sha256':'b'*64}
    cfg={'production':pair,'dataset':{'digest':'a'*64},'campaign_pair':{'run_id':'synthetic-run'},
        'perceived_plan_required':True,'endpoint_protocol':selected}
    parent={'id':'synthetic-parent','workspace_id':row['workspace_id'],'operation':'production_evaluation','config':cfg,
        'config_sha256':digest(cfg),'created_at':clock-timedelta(minutes=1),'status':'queued','attempt':0,'cancel_requested':False}
    key=Ed25519PrivateKey.generate()
    public=base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()
    issuer={'dataset_digest':'a'*64,'issuer_id':'synthetic-issuer','issuer_public_key':public,'runtime':{'synthetic':'inert'},
        'statistical_protocol_sha256':'b'*64}
    cert={'schema_version':p.q.SCHEMA,'primary_endpoint':p.ep.PERCEIVED,'statistical_protocol_sha256':'b'*64,
        'supported_input_shapes':['canonical_private_pair'],'supported_settings':['e'*64],
        'qualification':{'scope':'perceived-camera-adherence','qualified':True,'blockers':[]}}
    metric={'id':'synthetic-metric','content':cert,'content_sha256':digest(cert)}
    request=packet();request['content_observations']['binding']['prompt_sha256']=pair['prompt_digest']
    plans={v:method.planned_prompt(request)for v in ['baseline','candidate']}
    for plan in plans.values():plan['camera_plan'][0]['stop']=120;plan['content_constraints'][0]['stop']=120
    material={'schema_version':p.SCHEMA+'-original-material','experiment_id':parent['id'],
        'experiment_config_sha256':parent['config_sha256'],'native_prompt':prompt,'request_plans':plans}
    def proof(value):
        raw=json.dumps(value).encode();pin=hashlib.sha256(raw).hexdigest();path=tmp_path/(pin+'.json')
        path.write_bytes(raw);path.chmod(0o600);return pin
    monkeypatch.setattr(p.q,'source_digest',lambda:'c'*64)
    monkeypatch.setattr(p.q,'issuer_profile',lambda *_:(issuer,'d'*64))
    binding=p._binding(row,parent,metric,issuer,material);material_sha=proof(material)
    approval={**binding,'original_material_sha256':material_sha,'issued_at':clock.isoformat(),
        'expires_at':(now()+timedelta(hours=1)).isoformat()}
    signed={'algorithm':'Ed25519','claims':approval,'signature':base64.b64encode(key.sign(packed(approval))).decode()}
    payload={'action_id':'synthetic-action','experiment_id':parent['id'],'experiment_config_sha256':parent['config_sha256'],
        'metric_reference':{'evidence_id':metric['id'],'digest':metric['content_sha256']},'plan_approval_sha256':proof(signed),
        'original_material_sha256':material_sha}
    monkeypatch.setattr(p,'_metric',lambda *_:(metric,issuer,'d'*64))
    monkeypatch.setattr(p.q.shared.core,'_find',lambda *_args,**_kwargs:row)
    monkeypatch.setattr(p.q.shared.core,'require_current',lambda *_:None)
    from . import model_lab_campaigns as flow
    monkeypatch.setattr(flow,'_matrix',lambda *_:{'content':{'scientific_dependencies':{'metric_qualification':metric['content_sha256']}}})
    monkeypatch.setattr(evidence,'_authority',lambda:({'proof_root':str(tmp_path)},'f'*64))
    monkeypatch.setattr(operations,'assert_writer',lambda *_:None)
    monkeypatch.setattr(crypto,'seal_json',lambda value,context:{'inert_seal':deepcopy(value),'context':context})
    def open_seal(value,context):
        assert value['context']==context
        return deepcopy(value['inert_seal'])
    monkeypatch.setattr(crypto,'open_json',open_seal)
    class SQL:
        def __init__(self):self.original=None;self.calls=[];self.prior_work=False;self.first_job=None
        def execute(self,sql,params):
            self.calls.append((sql,params));value=None;values=[]
            if'FROM users u'in sql:value={'synthetic':'current membership seam'}
            elif'FROM model_lab_experiments'in sql:value=deepcopy(parent)
            elif sql.startswith('SELECT 1 FROM model_lab_')or sql.startswith('SELECT 1 FROM jobs'):value=object()if self.prior_work else None
            elif sql.startswith('INSERT INTO model_lab_metric_executions'):
                ident,owner,workspace,campaign,head,operator,intent,pin=params
                assert self.original is None
                self.original={'id':ident,'owner_key':owner,'workspace_id':workspace,'campaign_id':campaign,'head_epoch':head,
                    'operator_id':operator,'intent':deepcopy(intent.obj),'intent_sha256':pin,'status':'started','created_at':now(),
                    'receipt':None,'receipt_sha256':None,'finished_at':None};value=deepcopy(self.original)
            elif sql.startswith('UPDATE model_lab_metric_executions'):
                receipt,pin,ident=params;assert ident==self.original['id']and self.original['status']=='started'
                self.original.update(status='completed',receipt=deepcopy(receipt.obj),receipt_sha256=pin,finished_at=now());value=deepcopy(self.original)
            elif'FROM model_lab_metric_executions WHERE id='in sql:value=deepcopy(self.original)
            elif'FROM model_lab_metric_executions WHERE workspace_id='in sql:values=[deepcopy(self.original)]if self.original else[]
            elif'SELECT min(j.created_at)'in sql or'SELECT min(created_at)'in sql:value={'first':self.first_job}
            elif'FROM model_lab_campaign_runs'in sql:value={'campaign_id':row['id'],'config':{},'config_sha256':digest({})}
            elif'FROM model_lab_scientific_records'in sql:value=deepcopy(metric)
            return SimpleNamespace(fetchone=lambda:value,fetchall=lambda:values)
    return SimpleNamespace(conn=SQL(),row=row,parent=parent,issuer=issuer,metric=metric,payload=payload,
        authority={'proof_root':str(tmp_path)},binding=binding,proof=proof,approval=signed)


def test_real_issuer_original_material_gets_protected_server_custody_without_work(world):
    f=world;result=p.record(f.conn,f.row,f.payload,f.authority)
    assert result['native_operations_started']==0 and result['qualified']is False
    assert f.conn.calls[0][0].endswith('FOR UPDATE')
    assert any('model_lab_experiments'in sql and sql.endswith('FOR UPDATE')for sql,_ in f.conn.calls)
    assert p.authenticate(f.conn,f.row,result['receipt'],f.metric,f.issuer,f.authority,
        first_job_at=now()+timedelta(seconds=1))==f.binding
    assert f.conn.original['created_at']<=f.conn.original['finished_at']
    assert 'native_prompt'not in f.conn.original['intent'] and 'request_plans'not in f.conn.original['intent']


@pytest.mark.parametrize('damage',['prior_jobs','already_started','changed_prompt','bad_signature','output_field'])
def test_custody_admission_refuses_any_prior_work_or_original_material_substitution(world,damage):
    f=world
    if damage=='prior_jobs':f.conn.prior_work=True
    if damage=='already_started':f.parent['status']='running'
    if damage=='changed_prompt':f.parent['config']['production']['prompt']='changed after pin'
    if damage=='bad_signature':
        f.approval['signature']='a'*88;f.payload['plan_approval_sha256']=f.proof(f.approval)
    if damage=='output_field':
        material=evidence._proof(f.authority,f.payload['original_material_sha256']);material['request_plans']['baseline']['subject_map_sha256']='e'*64
        f.payload['original_material_sha256']=f.proof(material)
    with pytest.raises(ValueError):p.record(f.conn,f.row,f.payload,f.authority)
    assert f.conn.original is None


@pytest.mark.parametrize('damage',['no_server_row','receipt','intent','agent_before_custody','native_before_custody'])
def test_signed_external_time_never_replaces_immutable_prework_server_receipt(world,damage):
    f=world;result=p.record(f.conn,f.row,f.payload,f.authority);native=now()+timedelta(seconds=1)
    if damage=='no_server_row':f.conn.original=None
    if damage=='receipt':f.conn.original['receipt_sha256']='0'*64
    if damage=='intent':f.conn.original['intent']['binding_sha256']='0'*64
    if damage=='agent_before_custody':f.conn.first_job=f.conn.original['created_at']-timedelta(seconds=1)
    if damage=='native_before_custody':native=f.conn.original['created_at']-timedelta(seconds=1)
    with pytest.raises(ValueError):p.authenticate(f.conn,f.row,result['receipt'],f.metric,f.issuer,f.authority,first_job_at=native)


def test_legacy_and_engineering_parents_do_not_acquire_new_semantic_workflow(world):
    f=world
    for config in [{},{'engineering_qualification':{},'campaign_pair':{'run_id':'x'}},{'engineering_critical':{},'campaign_safety':{'run_id':'x'}}]:
        before=len(f.conn.calls);p.require_before_work(f.conn,{**f.parent,'config':config});assert len(f.conn.calls)==before


def test_new_scientific_worker_cannot_start_without_original_plan_then_reads_only_completed_custody(world):
    f=world
    with pytest.raises(ValueError,match='PRE_NATIVE_PLAN_CUSTODY_REQUIRED'):p.require_before_work(f.conn,f.parent)
    assert f.conn.original is None
    p.record(f.conn,f.row,f.payload,f.authority)
    before=len(f.conn.calls);p.require_before_work(f.conn,f.parent)
    assert all(sql.lstrip().startswith('SELECT')for sql,_ in f.conn.calls[before:])
