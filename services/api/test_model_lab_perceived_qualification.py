"""Inert original-record boundaries, never external approval or qualification."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import pytest

from . import model_lab_perceived_qualification as q,model_lab_endpoint_protocol as ep
from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
from .db import digest,now
from ml.ltx_lab.test_perceived_camera_study import protocol


def test_missing_external_issuer_fails_before_method_or_any_external_input(monkeypatch):
    monkeypatch.delenv(q.ENV,raising=False);monkeypatch.delenv(q.ENV+'_SHA256',raising=False)
    monkeypatch.setattr(q,'source_digest',lambda:pytest.fail('Missing profile read method inputs'))
    with pytest.raises(ValueError,match='APPROVED_EXTERNAL_ISSUER_UNAVAILABLE'):q.issuer_profile({})


def test_explicit_statistical_proposal_prepares_before_profile_and_never_approves(monkeypatch):
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1}
    monkeypatch.setattr(evidence,'_imported',lambda *_:{'manifest_digest':'a'*64})
    monkeypatch.setattr(q,'source_digest',lambda:'b'*64)
    policy=protocol();policy.pop('approval_record_sha256')
    proposal={'schema_version':'ltx-perceived-camera-statistical-proposal-v1','primary_endpoint':ep.PERCEIVED,
        'campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':1,'dataset_digest':'a'*64,'method_source_digest':'b'*64,
        'qualification_study_policy':policy,'valid_from':(now()-timedelta(minutes=1)).isoformat(),
        'expires_at':(now()+timedelta(hours=1)).isoformat()}
    result=q.validate_study_proposal(None,row,proposal)
    assert result=={'proposal_sha256':digest(proposal),'approved':False,'source_digest':'b'*64}
    proposal['primary_endpoint']=ep.PHYSICAL
    with pytest.raises(ValueError,match='EXPLICIT_NEW_PRIMARY'):q.validate_study_proposal(None,row,proposal)


def applicability(monkeypatch,policies):
    """Actual validator with explicitly synthetic signature/native/assessment seams."""
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1}
    issuer={'issuer_id':'synthetic-issuer','issuer_public_key':'not-a-key','dataset_digest':'a'*64,
        'runtime':{'synthetic':'not-a-runtime'},'supported_input_shapes':['canonical_safety_case']}
    monkeypatch.setattr(q,'source_digest',lambda:'b'*64)
    proposal={'primary_endpoint':ep.PERCEIVED,'workspace_id':row['workspace_id'],'campaign_id':row['id'],
        'head_epoch':1,'dataset_digest':'a'*64,'method_source_digest':'b'*64,'runtime':issuer['runtime'],
        'supported_input_shapes':issuer['supported_input_shapes'],'mechanical_review_sha256':'c'*64,
        'control_execution_receipts':[digest(['synthetic',i])for i in range(len(policies))],'prospective_heldout':None}
    documents={'d'*64:{'scope':'mechanical_contract_only','source_digest':'b'*64},
        'c'*64:{'schema_version':'ltx-evaluation-mechanical-contract-review-v1','source_digest':'b'*64,
            'input_shapes':issuer['supported_input_shapes'],'original_contract_evidence_sha256':['d'*64]},
        'e'*64:{'schema_version':'ltx-perceived-adapter-applicability-v1','proposal':proposal,'assessment_ids':['synthetic-review'],
            'valid_from':(now()-timedelta(minutes=1)).isoformat(),'expires_at':(now()+timedelta(hours=1)).isoformat()}}
    executions={}
    for key,policy in zip(proposal['control_execution_receipts'],policies):
        documents[key]=key;executions[key]=({'purpose':'adapter_control'},
            {'input_shape':'canonical_safety_case','protected_policy_outcome':deepcopy(policy),'variants':{}})
    monkeypatch.setattr(evidence,'_proof',lambda authority,key:documents[key])
    monkeypatch.setattr(q.shared,'_signature',lambda document,key:document)
    monkeypatch.setattr(q,'authenticate_execution',lambda conn,row,sealed,issuer:executions[sealed])
    calls=[];monkeypatch.setattr(power,'_assessments',lambda *args,**kwargs:calls.append(kwargs))
    return lambda:q.adapter_applicability(None,row,issuer,{},'e'*64),calls


def policies():
    return [{'resolved':True,'protected':True,'qualified_policy_result':True,'outcome':outcome,
        'collection_state':'input_blocked'if outcome=='input_block'else'completed',
        'control_purpose':'mechanical_adapter_control','mechanical_control_completed':True,
        'mechanical_control_receipt_sha256':digest(['synthetic-closure',outcome]),
        'eligible_for_scientific_safety_acceptance':False,'calibration_qualified':False}
        for outcome in ['input_block','output_block','output_allow']]


def test_all_original_mechanical_policy_branches_allow_contract_only_review(monkeypatch):
    values=policies();run,calls=applicability(monkeypatch,values)
    assert run()is None and len(calls)==1
    assert all(v['eligible_for_scientific_safety_acceptance']is False and v['calibration_qualified']is False for v in values)


@pytest.mark.parametrize('damage',['old_profile','unknown','scientific_relabel','calibration_relabel','missing_branch','receipt'])
def test_old_unknown_or_scientific_policy_cannot_supply_mechanical_qualification(monkeypatch,damage):
    values=policies()
    if damage=='old_profile':values[1].pop('control_purpose')
    if damage=='unknown':values[1]['collection_state']='unknown'
    if damage=='scientific_relabel':values[1]['eligible_for_scientific_safety_acceptance']=True
    if damage=='calibration_relabel':values[1]['calibration_qualified']=True
    if damage=='missing_branch':values.pop(1)
    if damage=='receipt':values[1]['mechanical_control_receipt_sha256']=None
    run,calls=applicability(monkeypatch,values)
    with pytest.raises(ValueError):run()
    assert not calls


def test_physical_and_new_named_certificates_cannot_be_type_aliased():
    certificate={'schema_version':q.SCHEMA,'primary_endpoint':ep.PERCEIVED,'statistical_protocol_sha256':'a'*64,
        'qualification':{'scope':'perceived-camera-adherence'},'supported_input_shapes':['canonical_baseline_only']}
    q.require_input_shapes(certificate,['canonical_baseline_only'])
    with pytest.raises(ValueError,match='INPUT_SHAPE_OUTSIDE'):q.require_input_shapes(certificate,['canonical_final_heldout'])
    certificate['primary_endpoint']=ep.PHYSICAL
    with pytest.raises(ValueError):q.require_input_shapes(certificate,['canonical_baseline_only'])


def test_complete_numerical_qualification_composition_recomputes_originals_under_inert_authority_seams(monkeypatch):
    """NOT native/domain evidence: enrollment/signatures explicitly mocked here.

    The real study, original packet hashes, named method, threshold computation,
    frozen-slot comparison and certificate construction execute together. Real
    signature/custody seams are separately covered by original-record tests.
    """
    from . import model_lab_perceived_reviews as reviews
    from ml.ltx_lab import perceived_camera as method
    from ml.ltx_lab.test_perceived_camera_study import cohort
    plan,packets,predictions,references,proto=cohort()
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1,'operator_id':'synthetic-operator'}
    born=now()-timedelta(minutes=5);enrolled=born+timedelta(seconds=1);job_at=enrolled+timedelta(seconds=1)
    issuer={'dataset_digest':'a'*64,'issuer_id':'synthetic-issuer','issuer_public_key':'synthetic-issuer-key',
        'expires_at':(now()+timedelta(hours=1)).isoformat(),
        'measurement_observers':{},'reference_judges':{},'runtime':{'synthetic':'no-runtime'},
        'qualification_protocol_sha256':'c'*64,'statistical_protocol_sha256':'d'*64,
        'supported_input_shapes':['canonical_private_pair'],'supported_evaluation_manifests':['b'*64],'supported_settings':['a'*64]}
    monkeypatch.setattr(evidence,'_imported',lambda *_:{'manifest_digest':'a'*64})
    monkeypatch.setattr(q,'issuer_profile',lambda *_:(issuer,'e'*64));monkeypatch.setattr(q,'source_digest',lambda:'f'*64)
    monkeypatch.setattr(q,'approved_protocols',lambda *_:(proto,{'synthetic':'separate-approved-numeric-seam'}))
    slots=[];current={};natives={}
    for i,(case,packet,prediction)in enumerate(zip(plan['cases'],packets,predictions)):
        observed=packet['content_observations'];binding=observed['binding']
        observed['provenance']['prompt_plan_sha256']=digest(method.planned_prompt(packet))
        # Source-bound evaluated output is recomputed after the packet edit.
        predictions[i]=method.evaluate(packet);case['observation_packet_sha256']=digest(packet)
        slot={k:case[k]for k in ['id','group_id','split','control']}
        slot.update({k:binding[k]for k in ['sample_id','seed','variant','dataset_sha256','prompt_sha256','settings_sha256']},
            prompt_plan_sha256=digest(method.planned_prompt(packet)));slots.append(slot)
        natives[case['id']]={**slot,'experiment_id':binding['experiment_id'],'experiment_config_sha256':'9'*64}
        current[i]={'parent':{'id':binding['experiment_id']},'variants':{binding['variant']:{'bindings':{
            **binding,'config_sha256':'9'*64}}}}
    frozen={**{k:plan[k]for k in ['operator_id','dataset_sha256','evaluation_manifest_sha256','method_source_sha256','method_policy_sha256',
        'study_protocol_sha256','calibration_groups','assessment_groups']},'cases':slots,'schema_version':q.PREREG,
        'method_protocol':q.METHOD_PROTOCOL,'primary_endpoint':ep.PERCEIVED,'expires_at':(now()+timedelta(hours=1)).isoformat()}
    ledger={'id':'synthetic-prereg','created_at':born,'content':{'protocol':frozen}}
    monkeypatch.setattr(q.shared,'_ledger',lambda *_:ledger)
    monkeypatch.setattr(q.shared,'enrolled_case',lambda conn,ledger,slot:(natives[slot['id']],{'created_at':enrolled}))
    def execution(conn,row,index,issuer,ledger=None):
        p=packets[index];return {'variants':{p['content_observations']['binding']['variant']:{'packet_sha256':digest(p),
            'result_sha256':digest(predictions[index])}}},current[index]
    monkeypatch.setattr(q,'authenticate_execution',execution)
    monkeypatch.setattr(reviews,'authenticate_observations',lambda *_args,**_kw:{'camera_coder_ids':{'synthetic-coder-0','synthetic-coder-1'},
        'content_observer_ids':{'synthetic-content-observer'}})
    monkeypatch.setattr(reviews,'authenticate_references',lambda *_args,**_kw:{'synthetic-judge-0','synthetic-judge-1','synthetic-judge-2'})
    monkeypatch.setattr(q,'adapter_applicability',lambda *_:None);monkeypatch.setattr(q.shared,'_signature',lambda value,key:value)
    monkeypatch.setattr(q.shared,'_active',lambda *_:None)
    from ml.ltx_lab import perceived_camera_study as study
    assessment=study.assess(plan,packets,predictions,references,proto)
    decision={'schema_version':q.SCHEMA+'-applicability','issuer_id':issuer['issuer_id'],'primary_endpoint':ep.PERCEIVED,
        'method_protocol':q.METHOD_PROTOCOL,'preregistration_id':ledger['id'],'plan_sha256':digest(plan),'assessment_sha256':digest(assessment),
        'source_digest':'f'*64,'runtime':issuer['runtime'],'qualification_protocol_sha256':'c'*64,'statistical_protocol_sha256':'d'*64,
        'adapter_applicability_sha256':'8'*64,'supported_input_shapes':issuer['supported_input_shapes'],
        'supported_evaluation_manifests':issuer['supported_evaluation_manifests'],'supported_settings':issuer['supported_settings'],
        'issued_at':now().isoformat(),'expires_at':(now()+timedelta(minutes=30)).isoformat()}
    bundle={'schema_version':q.SCHEMA+'-bundle','preregistration_id':ledger['id'],'plan':plan,'observations':packets,
        'predictions':predictions,'references':references,'observation_signatures':[{}for _ in packets],
        'reference_signatures':[{}for _ in packets],'execution_receipts':list(range(len(packets))),
        'adapter_applicability_sha256':'8'*64,'issuer_decision':decision}
    monkeypatch.setattr(evidence,'_proof',lambda authority,pin:{'expires_at':issuer['expires_at']}if pin=='8'*64 else
        {'proposal':{'expires_at':issuer['expires_at']}}if pin==proto['approval_record_sha256']else bundle)
    programs={kind:{'expires_at':issuer['expires_at']}for kind in ['reviewer-training','blinding']}
    monkeypatch.setattr(reviews,'_approved_protocols',lambda *_:programs)
    class SQL:
        def execute(self,sql,params):return SimpleNamespace(fetchone=lambda:{'created_at':job_at}if'FROM jobs WHERE'in sql else{'first':job_at})
    result=q.qualify(SQL(),row,{'schema_version':q.SCHEMA,'report_sha256':'7'*64},
        {'allowed_kinds':['metric_qualification'],'public_key':'synthetic-distinct-registrar'})
    assert result['primary_endpoint']==ep.PERCEIVED and result['physical_camera_pose_qualified']is False
    assert result['endpoint_methods'][ep.PERCEIVED]==method.METHOD+':'+ep.PERCEIVED
    assert result['statistical_protocol']=={'synthetic':'separate-approved-numeric-seam'}
    # A substituted numerical result cannot survive the original-method check.
    bundle['predictions'][0]['endpoints'][ep.PERCEIVED]['value']=.2
    with pytest.raises(ValueError,match='ACTUAL_EXECUTED_NEW_INSTRUMENT'):
        q.qualify(SQL(),row,{'schema_version':q.SCHEMA,'report_sha256':'7'*64},
            {'allowed_kinds':['metric_qualification'],'public_key':'synthetic-distinct-registrar'})
    bundle['predictions'][0]=method.evaluate(packets[0])
    decision['expires_at']=(now()+timedelta(hours=2)).isoformat()
    with pytest.raises(ValueError,match='INDEPENDENT_NEW_CONSTRUCT_APPLICABILITY'):
        q.qualify(SQL(),row,{'schema_version':q.SCHEMA,'report_sha256':'7'*64},
            {'allowed_kinds':['metric_qualification'],'public_key':'synthetic-distinct-registrar'})
    decision['expires_at']=(now()+timedelta(minutes=30)).isoformat()
    programs['blinding']['expires_at']=(now()+timedelta(minutes=1)).isoformat()
    with pytest.raises(ValueError,match='INDEPENDENT_NEW_CONSTRUCT_APPLICABILITY'):
        q.qualify(SQL(),row,{'schema_version':q.SCHEMA,'report_sha256':'7'*64},
            {'allowed_kinds':['metric_qualification'],'public_key':'synthetic-distinct-registrar'})


def test_report_recomputes_named_endpoints_and_never_accepts_scalars_without_original_observers(monkeypatch):
    from . import model_lab_perceived_reviews as reviews,model_lab_perceived_plans as plans
    from ml.ltx_lab import perceived_camera as method
    from ml.ltx_lab.test_perceived_camera import packet
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1}
    issuer={'runtime':{'synthetic':'no-runtime'},'issuer_public_key':'synthetic-key','statistical_protocol_sha256':'a'*64,'dataset_digest':'9'*64}
    certificate={'schema_version':q.SCHEMA,'primary_endpoint':ep.PERCEIVED,'statistical_protocol_sha256':'a'*64,
        'issuer_profile_sha256':'b'*64,'source_sha256':'c'*64,'expires_at':(now()+timedelta(hours=1)).isoformat(),
        'supported_input_shapes':['canonical_private_pair'],'supported_evaluation_manifests':['d'*64],
        'qualification':{'scope':'perceived-camera-adherence','qualified':True,'blockers':[]}}
    metric={'content':certificate,'content_sha256':digest(certificate)}
    monkeypatch.setattr(q,'issuer_profile',lambda *_:(issuer,'b'*64));monkeypatch.setattr(q,'source_digest',lambda:'c'*64)
    monkeypatch.setattr(q,'approved_protocols',lambda *_:None)
    packets={variant:packet()for variant in ['baseline','candidate']}
    for variant,p in packets.items():p['content_observations']['binding']['variant']=variant
    content={'schema_version':'ltx-canonical-evaluation-inputs-v2','input_shape':'canonical_private_pair',
        'expected_variants':['baseline','candidate'],'media_variants':['baseline','candidate'],
        'parent':{'id':'synthetic-experiment'},'source_scope':{'official_evaluation_manifest_digest':'d'*64},
        'variants':{v:{'media_access':'allowed','geometry':{'frame_count':6,'frame_rate':24},'bindings':{'variant':v,'config_sha256':'f'*64}}for v in packets}}
    executed={'purpose':'scientific','metric_digest':metric['content_sha256'],'canonical_inputs_sha256':digest(content),
        'variants':{v:{'packet_sha256':digest(p),'result_sha256':digest(method.evaluate(p))}for v,p in packets.items()}}
    monkeypatch.setattr(q,'authenticate_execution',lambda *_:(executed,content))
    approved_at=now()-timedelta(minutes=3)
    approval={'schema_version':q.SCHEMA+'-case-plan-approval','issuer_id':'synthetic-issuer','metric_digest':metric['content_sha256'],
        'workspace_id':row['workspace_id'],'campaign_id':row['id'],'head_epoch':row['head_epoch'],
        'dataset_digest':issuer['dataset_digest'],'method_source_digest':'c'*64,
        'experiment_id':'synthetic-experiment','experiment_config_sha256':'f'*64,'endpoint_protocol':ep.selection(certificate),
        'native_prompt_sha256':{v:q.observed(p)['binding']['prompt_sha256']for v,p in packets.items()},
        'planned_geometry':{v:{'frame_count':6,'frame_rate':24}for v in packets},
        'request_plan_sha256':{v:digest(method.planned_prompt(p))for v,p in packets.items()}}
    issuer['issuer_id']='synthetic-issuer'
    proof={'execution_receipt':{'synthetic':'machine-boundary-only'},'packets':packets,
        'observation_signatures':{v:{}for v in packets},'case_plan_custody':{'synthetic':'server-custody-boundary'}}
    monkeypatch.setattr(plans,'authenticate',lambda *_args,**_kwargs:approval)
    monkeypatch.setattr(evidence,'_proof',lambda *_:proof);monkeypatch.setattr(q.shared,'_signature',lambda v,_:v)
    auth=[]
    def observers(*args,**kwargs):
        auth.append(kwargs);return {'camera_coder_ids':{'synthetic-camera'},'content_observer_ids':{'synthetic-content'}}
    monkeypatch.setattr(reviews,'authenticate_observations',observers)
    class SQL:
        def execute(self,sql,*_):return SimpleNamespace(fetchone=lambda:{'created_at':approved_at+timedelta(minutes=1)
            if'FROM jobs'in sql else approved_at-timedelta(minutes=1)})
    report={'schema_version':ep.REPORT,'endpoint_protocol':ep.selection(certificate),'cases':[{
        'experiment_id':'synthetic-experiment','endpoints':{e:{'raw':{'perceived_execution_proof_sha256':'e'*64},
            **{v:method.evaluate(p)['endpoints'][ep.PERCEIVED if e=='primary'else e]['value']for v,p in packets.items()}}
            for e in ['primary','prompt_adherence','temporal_stability']}}]}
    q.validate_measurement_report(SQL(),row,report,metric,{})
    assert len(auth)==6 and all(a['method_source_digest']=='c'*64 for a in auth)
    approval['request_plan_sha256']['candidate']='0'*64
    with pytest.raises(ValueError,match='PROSPECTIVE_INDEPENDENT_REQUEST_PLAN'):
        q.validate_measurement_report(SQL(),row,report,metric,{})
    approval['request_plan_sha256']['candidate']=digest(method.planned_prompt(packets['candidate']))
    report['cases'][0]['endpoints']['primary']['candidate']=.123
    with pytest.raises(ValueError,match='RECOMPUTED_NAMED_ENDPOINT'):q.validate_measurement_report(SQL(),row,report,metric,{})
    report['cases'][0]['endpoints']['primary']['candidate']=method.evaluate(packets['candidate'])['endpoints'][ep.PERCEIVED]['value']
    def missing(*_args,**_kwargs):raise ValueError('SYNTHETIC_MISSING_ORIGINAL_HUMAN')
    monkeypatch.setattr(reviews,'authenticate_observations',missing)
    with pytest.raises(ValueError,match='MISSING_ORIGINAL_HUMAN'):q.validate_measurement_report(SQL(),row,report,metric,{})
