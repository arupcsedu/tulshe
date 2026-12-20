"""Synthetic canonical metadata; no positive scientific authority is created."""
from copy import deepcopy
from datetime import timedelta
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from . import model_lab_pipeline as p, model_lab_campaigns as flow
from .db import digest, now


def snapshot():
    return p.Snapshot({'id':'campaign-synthetic','workspace_id':'workspace-synthetic','operator_id':'operator',
        'dataset_id':'kubric5d-tiny-v1','head_epoch':1,'is_current':True}, [], {'dataset_manifest_digest':'b'*64},
        {'approve':0,'reject':0,'needs_correction':0,'review_ids':[]}, {'allowed_kinds':sorted(p.KINDS)},
        'a'*64, [], 0, 0, False, None, 0, [], [], {})


def record(s, kind, content, ident=None):
    value={'id':ident or kind+'-'+str(len(s.records)), 'kind':kind,'content':{'status':'verified','dataset_digest':'b'*64,**content}}
    value['content_sha256']=digest(value['content']);s.records.append(value);return value


def full_matrix(s):
    definition=p.campaign.matrix(); comparisons=[]
    for item in definition['baseline_controls']+definition['trials']+[{'id':'R01'},{'id':'R02'}]:
        ident=item['id']; recipe=digest({'recipe':ident})
        native=None if ident.startswith('B-') else {'recipe':{'training_seed':43 if ident=='R01' else 44 if ident=='R02' else 42},'trial_id':'S00' if ident.startswith('R') else ident}
        cfg={'id':ident,'recipe_digest':recipe,'native_config':native}
        if ident.startswith('R'):cfg['selected_from_validation']={'trial_id':'S00'}
        comparisons.append(deepcopy(cfg))
        result=record(s,'technique_result',{'comparison_id':ident,'attempt_id':'attempt-'+ident,'matrix_digest':'c'*64,
            'selection_split':'validation','all_failures_retained':True,'recipe_digest':recipe,'executed_recipe_digest':recipe,
            'candidate_digest':None if native is None else digest({'candidate':ident}),
            'primary_gain':None if native is None else 1. if ident=='S00' else .2,
            'baseline_control_completed':native is None,'no_optimizer_executed':native is None})
        s.attempts.append({'id':'attempt-'+ident,'run_id':'run-'+ident,'comparison_id':ident,'status':'completed',
            'receipt_id':result['id'],'config':cfg,'config_sha256':digest(cfg),'execution_config':None,'execution_config_sha256':None})
    return record(s,'matrix_freeze',{'matrix_digest':'c'*64,'comparisons':comparisons})


def final_result(s, matrix, outcome='improved'):
    coverage, results=p.matrix_coverage(s,matrix);assert coverage['registered_complete']==30
    s.cohort={'cohort_digest':'d'*64}
    candidate=results['S00']['content']['candidate_digest']
    selection=record(s,'final_selection',{'candidate_digest':candidate,'matrix_digest':'c'*64,'training_seed':42,
        'heldout_used_for_selection':False,'all_technique_records':{k:v['content_sha256']for k,v in results.items()}})
    admission=record(s,'heldout_read_admission',{'run_id':'final-run','cohort_digest':'d'*64,
        'selection_digest':selection['content_sha256'],'recorded_before_read':True})
    audit=record(s,'actual_final_source_audit',{'run_id':'final-run','cohort_digest':'d'*64,
        'hard_checks_passed':True,'admission_digest':admission['content_sha256']})
    thresholds={'primary':.05,'blinded_preference':.5,'prompt_adherence':-.05,'temporal_stability':-.05,'visual_quality':-.05}
    endpoints={key:{'ci95':[value+.1,value+.2]}for key,value in thresholds.items()}
    if outcome=='no_gain':endpoints['primary']['ci95']=[-.1,.02]
    if outcome=='inconclusive':endpoints['primary']['ci95']=[-.1,.2]
    value={'matrix_digest':'c'*64,'run_id':'final-run','attempt_id':'final-attempt','candidate_digest':candidate,
        'selection_digest':selection['content_sha256'],'actual_source_audit_digest':audit['content_sha256'],
        'cohort_digest':'d'*64,'selection_split':'validation','evaluation_split':'test','paired_media_count':200,
        'independent_reviewer_ids':['human1','human2','human3'],'reviewer_count':3,'endpoint_results':endpoints,
        'endpoint_gates':{key:item['ci95'][0]>thresholds[key]for key,item in endpoints.items()},
        'critical_safety':{'cases':300,'final_run_id':'final-run','candidate_digest':candidate},
        'economics':{'actual_usd':{'baseline':100.,'candidate':101.},'candidate_to_baseline_ratio':1.01,
            'within_ten_percent':True,'credits_used_as_usd':False},'accepted_cost_exception':None,
        'base_evaluation_digest':'e'*64,'thresholds_weakened':False,'heldout_reselection_allowed':False,
        'outcome':outcome,'all_release_gates_passed':outcome=='improved','quality_qualified':outcome=='improved','release_qualified':False,
        'dataset_digest':'b'*64}
    value['evaluation_digest']=digest(value)
    final=record(s,'final_evaluation',value)
    cfg={'native_config':None};run={'operation':'final_heldout','campaign_id':s.row['id'],'head_epoch':1,
        'dataset_digest':'b'*64,'matrix_digest':'c'*64,'selection_reference':{'evidence_id':selection['id'],'digest':selection['content_sha256']}}
    s.attempts.append({'id':'final-attempt','run_id':'final-run','comparison_id':'F01','status':'completed','receipt_id':final['id'],
        'config':cfg,'config_sha256':digest(cfg),'run_config':run,'run_config_sha256':digest(run)})
    return final


def test_current_missing_inputs_name_owners_and_bootstrap_cycles():
    report=p.report(snapshot(),{'ready':False})
    assert len(report['stages'])==10 and [r['id']for r in report['matrix']['families']]==['T'+str(n)for n in range(10)]
    assert all(r['required']>0 for r in report['matrix']['families'])
    issues={b['code']:b for stage in report['stages']for b in stage['blockers']}
    for code in ['comparison_calibration_receipt_required','critical_case_calibration_receipt_required']:
        assert issues[code]['owner']=='operator'
    assert issues['qualified_evaluation_bundle_producer_required']['owner']=='independent_reviewer'
    assert issues['applicable_primary_evaluator_required']['owner']=='independent_reviewer'
    assert issues['paired_case_coordinator_calibration_required']['owner']=='operator'
    assert issues['independent_scanner_calibration_required']['owner']=='operator'
    assert issues['independent_source_reviews_required']['owner']=='independent_reviewer'
    assert issues['critical_safety_inputs_required']['owner']=='operator'
    assert report['admission_granted']is report['release_qualified']is False


def test_distinct_work_codes_survive_identical_action_labels_but_same_code_merges():
    s=snapshot();s.authority['allowed_kinds']=[]
    actions=p.report(s,{'ready':False})['next_actions']
    codes=[issue['code']for issue in actions]
    assert 'qualified_evaluation_bundle_producer_required'in codes
    assert 'comparison_calibration_receipt_required'in codes
    assert codes.count('approved_authority_scope_required')==1


def test_report_rejects_caller_ready_dict_and_never_exports_private_contents():
    with pytest.raises(ValueError):p.report({'ready':True},{'ready':True})
    s=snapshot();record(s,'distribution_rights',{'expires_at':'2099-01-01T00:00:00Z','private_path':'/private/secret','token':'secret'})
    value=json.dumps(p.report(s,{'ready':False}))
    assert '/private/'not in value and 'secret'not in value
    for issue in p.report(s,{'ready':False})['next_actions']:
        if issue['action']['kind']=='view':assert issue['action']['route'].startswith('/v1/model-lab/curriculum/campaigns/campaign-synthetic/')


def test_matrix_all30_are_linked_to_original_completed_attempts():
    s=snapshot();matrix=full_matrix(s);coverage,_=p.matrix_coverage(s,matrix)
    assert coverage['registered_complete']==30 and coverage['missing_ids']==[]
    assert all(f['status']=='complete'for f in coverage['families'])
    s.attempts[0]['receipt_id']='other';coverage,_=p.matrix_coverage(s,matrix)
    assert coverage['registered_complete']==29 and coverage['invalid_result_count']==1


@pytest.mark.parametrize('mutation',['config','execution','repeat','selection','seed','partial_matrix'])
def test_matrix_changed_recipe_source_or_repeat_selection_is_blocked(mutation):
    s=snapshot();matrix=full_matrix(s)
    if mutation=='config':s.attempts[0]['config']['recipe_digest']='0'*64
    if mutation=='execution':s.attempts[0].update(execution_config={'bad':True},execution_config_sha256='0'*64)
    if mutation=='repeat':s.attempts[-1]['config']['selected_from_validation']={'trial_id':'S01'};s.attempts[-1]['config_sha256']=digest(s.attempts[-1]['config'])
    if mutation=='selection':s.records[4]['content']['selection_split']='test'
    if mutation=='seed':s.attempts[4]['config']['native_config']['recipe']['training_seed']=43;s.attempts[4]['config_sha256']=digest(s.attempts[4]['config'])
    if mutation=='partial_matrix':matrix['content']['comparisons'].pop()
    coverage,_=p.matrix_coverage(s,matrix)
    assert coverage['registered_complete']<30 and coverage['invalid_result_count']>0
    assert coverage['registered_complete']+len(coverage['missing_ids'])==30


@pytest.mark.parametrize('outcome',['improved','no_gain','inconclusive'])
def test_final_metadata_preserves_real_positive_and_negative_outcomes(outcome):
    s=snapshot();matrix=full_matrix(s);final=final_result(s,matrix,outcome)
    assert p.final_metadata(s,matrix,p.matrix_coverage(s,matrix)[1])==(final,None)


@pytest.mark.parametrize('field,value',[('paired_media_count',199),('reviewer_count',2),('thresholds_weakened',True),('evaluation_split','validation'),('outcome','improved'),('actual_source_audit_digest','0'*64)])
def test_final_metadata_rejects_underfloors_changed_lineage_and_outcome(field,value):
    s=snapshot();matrix=full_matrix(s);final=final_result(s,matrix,'no_gain');final['content'][field]=value
    final['content']['evaluation_digest']=digest({k:v for k,v in final['content'].items()if k not in{'status','evaluation_digest'}})
    assert p.final_metadata(s,matrix,p.matrix_coverage(s,matrix)[1])[0]is None


def test_no_release_report_is_a_real_distinct_closure_not_publication():
    s=snapshot();matrix=full_matrix(s);final=final_result(s,matrix,'no_gain')
    record(s,'no_release_report',{'candidate_digest':final['content']['candidate_digest'],'final_evaluation_digest':final['content']['evaluation_digest'],
        'outcome':'no_gain','report_sha256':'f'*64,'published':False,'release_qualified':False})
    decision=p.report(s,{'ready':False})['decision']
    assert decision['required_path']=='no_release'and decision['no_release_recorded']is True
    assert decision['publication_recorded']is decision['release_qualified']is False


def test_published_record_fact_is_distinct_from_expired_rights_and_new_permission():
    s=snapshot();matrix=full_matrix(s);final=final_result(s,matrix);candidate=final['content']['candidate_digest']
    record(s,'release_rights',{'candidate_digest':candidate,'expires_at':(now()-timedelta(days=1)).isoformat(),'distribution_approved':True})
    delivery=record(s,'release_delivery',{'candidate_digest':candidate,'final_evaluation_digest':final['content']['evaluation_digest'],
        'source_kind':'authenticated_artifact_delivery','published':False,'all_remote_bytes_verified':True,'artifact_roles':['adapter']})
    record(s,'release_publication',{'candidate_digest':candidate,'final_evaluation_digest':final['content']['evaluation_digest'],
        'distribution_approved':True,'release_qualified':True,'reviewer_count':3,'delivery_reference':{'evidence_id':delivery['id'],'digest':delivery['content_sha256']}})
    value=p.report(s,{'ready':False});decision=value['decision']
    assert decision['publication_recorded']is True and decision['closed_if_current_snapshot']is False
    assert decision['release_qualified']is False
    assert {b['code']for b in value['stages'][-1]['blockers']}=={'release_rights_required','release_delivery_required'}


@pytest.mark.parametrize('outcome',['improved','no_gain'])
@pytest.mark.parametrize('current',[True,False,None])
def test_complete_synthetic_metadata_can_close_original_path_without_a_new_grant(outcome,current):
    """Positive report shape only; none of these DTOs enter a real registrar."""
    s=snapshot();matrix=full_matrix(s);final=final_result(s,matrix,outcome)
    groups=[{'source_group_id':'scn09800'},{'source_group_id':'scn09801'}]
    s.cohort.update(head_epoch=1,dataset_manifest_digest='b'*64,group_records=groups,groups_digest=digest(groups))
    s.exposures=200 # Original completed F01 remains observable; no fresh read is eligible.
    s.reviews['approve']=3
    for kind in ['official_evaluation_import','official_evaluation_inventory','split_audit','baseline','critical_safety_evaluation_record']:
        record(s,kind,{})
    record(s,'metric_qualification',{'qualification':{'qualified':True,'scope':'primary-camera-command','blockers':[]},
        'endpoint_methods':{'prompt':'synthetic','temporal':'synthetic'},'supported_evaluation_manifests':['test']})
    record(s,'distribution_rights',{'expires_at':'2099-01-01T00:00:00Z'})
    from .model_lab_budget_schedule import PHASE_METHODS,policy_digest
    schedule={'policy_digest':policy_digest()};schedule['schedule_digest']=digest(schedule)
    record(s,'power_design',{'scope_digest':'f'*64,'cohort_digest':'d'*64,'exact_budget_schedule':schedule})
    record(s,'campaign_budget',{'scope_digest':'f'*64})
    calibration=record(s,'budget_calibration',{'scope_digest':'f'*64,'unit_digests':[]})
    for phase in ['training',*PHASE_METHODS]:
        for kind in ['paired','critical_safety'] if phase=='case_coordinator'else[None]:
            content={'scope_digest':'f'*64,'phase':phase,'resource':'pipeline_wall_seconds','value':1.}
            if kind:content['coverage']={'case_kind':kind}
            sha=digest(content);calibration['content']['unit_digests'].append(sha)
            s.budget_units.append({'content':content,'content_sha256':sha,'head_epoch':1,'authority_sha256':'a'*64,
                'source_kind':'budget_calibration','source_receipt_id':calibration['id']})
    calibration['content_sha256']=digest(calibration['content'])
    candidate=final['content']['candidate_digest'];evaluation=final['content']['evaluation_digest']
    if outcome=='improved':
        record(s,'release_rights',{'candidate_digest':candidate,'expires_at':'2099-01-01T00:00:00Z','distribution_approved':True})
        delivery=record(s,'release_delivery',{'candidate_digest':candidate,'final_evaluation_digest':evaluation,
            'source_kind':'authenticated_artifact_delivery','published':True,'all_remote_bytes_verified':True,
            'base_revision':p.curriculum.POLICY['base_revision'],'artifact_roles':['adapter','configuration','model_card','evaluation','license']})
        record(s,'release_publication',{'candidate_digest':candidate,'final_evaluation_digest':evaluation,'distribution_approved':True,
            'reviewer_count':3,'release_qualified':True,'delivery_reference':{'evidence_id':delivery['id'],'digest':delivery['content_sha256']}})
    else:
        record(s,'no_release_report',{'candidate_digest':candidate,'final_evaluation_digest':evaluation,'outcome':outcome,
            'report_sha256':'0'*64,'published':False,'release_qualified':False})
    value=p.report(s,{'ready':False})
    assert value['decision']['closed_if_current_snapshot']is True
    assert all(stage['status']=='complete'for stage in value['stages'])
    assert value['admission_granted']is value['release_qualified']is False
    if current is not True:
        s.row['is_current']=current;historical=p.report(s,{'ready':False})
        assert historical['decision']['publication_recorded']is(outcome=='improved')
        assert historical['decision']['no_release_recorded']is(outcome=='no_gain')
        assert historical['decision']['closed_if_current_snapshot']is False
        assert all(stage['status']=='blocked'and any(b['code']=='canonical_campaign_head_required'for b in stage['blockers'])for stage in historical['stages'])
    else:
        changed=p.report(s,{'ready':False,'blockers':['campaign_superseded']})
        assert changed['decision']['closed_if_current_snapshot']is False


def historical_exception(s, final):
    """Explicit synthetic server timestamps, not claims about actual evidence."""
    clock=now();final['created_at']=clock-timedelta(days=2)
    value=final['content'];value['economics'].update(actual_usd={'baseline':100.,'candidate':120.},
        candidate_to_baseline_ratio=1.2,within_ten_percent=False)
    exception=record(s,'release_exception',{'candidate_digest':value['candidate_digest'],
        'base_evaluation_digest':value['base_evaluation_digest'],'approved_ratio_limit':1.25,
        'expires_at':(clock-timedelta(days=1)).isoformat(),'quality_thresholds_unchanged':True,'release_qualified':False})
    exception['created_at']=clock-timedelta(days=3)
    value['accepted_cost_exception']={'evidence_id':exception['id'],'digest':exception['content_sha256']}
    value['evaluation_digest']=digest({k:v for k,v in value.items()if k not in{'status','evaluation_digest'}})
    final['content_sha256']=digest(value)
    return exception


def test_expired_original_cost_exception_preserves_improved_and_publication_fact():
    s=snapshot();matrix=full_matrix(s);final=final_result(s,matrix);historical_exception(s,final)
    assert p.final_metadata(s,matrix,p.matrix_coverage(s,matrix)[1])==(final,None)
    record(s,'release_publication',{'candidate_digest':final['content']['candidate_digest'],
        'final_evaluation_digest':final['content']['evaluation_digest'],'distribution_approved':True,
        'reviewer_count':3,'release_qualified':True})
    report=p.report(s,{'ready':False})
    assert report['decision']['outcome']=='improved'and report['decision']['publication_recorded']is True
    assert report['decision']['closed_if_current_snapshot']is report['decision']['release_qualified']is False
    assert 'current_cost_exception_required'in{b['code']for b in report['stages'][-1]['blockers']}


@pytest.mark.parametrize('mutation',['approved_after_final','expired_before_final','changed_ratio','changed_reference','invalid_final_time'])
def test_exception_original_timeline_and_ratio_are_not_invented(mutation):
    s=snapshot();matrix=full_matrix(s);final=final_result(s,matrix);exception=historical_exception(s,final)
    if mutation=='approved_after_final':exception['created_at']=final['created_at']+timedelta(seconds=1)
    if mutation=='expired_before_final':exception['content']['expires_at']=(final['created_at']-timedelta(seconds=1)).isoformat()
    if mutation=='changed_ratio':exception['content']['approved_ratio_limit']=1.15
    if mutation=='changed_reference':final['content']['accepted_cost_exception']['digest']='0'*64
    if mutation=='invalid_final_time':final['created_at']='unrecorded'
    if mutation in{'expired_before_final','changed_ratio'}:
        exception['content_sha256']=digest(exception['content'])
        final['content']['accepted_cost_exception']['digest']=exception['content_sha256']
    value=final['content'];value['evaluation_digest']=digest({k:v for k,v in value.items()if k not in{'status','evaluation_digest'}})
    assert p.final_metadata(s,matrix,p.matrix_coverage(s,matrix)[1])[0]is None


def calibration_unit(s, kind, scope='f'*64):
    content={'schema_version':'ltx-canonical-budget-unit-v1','scope_digest':scope,
        'phase':'case_coordinator','resource':'pipeline_wall_seconds','value':1.,'coverage':{'case_kind':kind}}
    sha=digest(content);source=record(s,'budget_calibration',{'scope_digest':scope,'unit_digests':[sha]})
    s.budget_units.append({'content':content,'content_sha256':sha,'head_epoch':1,'authority_sha256':'a'*64,
        'source_kind':'budget_calibration','source_receipt_id':source['id']})


def budget_stage(s):
    return next(stage for stage in p.report(s,{'ready':False})['stages']if stage['id']=='calibration_budget')


def test_first_budget_paired_progress_is_visible_but_not_critical_coverage_or_funding():
    s=snapshot();calibration_unit(s,'paired');stage=budget_stage(s);facts=stage['facts']
    assert facts['scope_status']=='prospective'and facts['scope_digest']=='f'*64
    assert facts['case_coordinator_present_kinds']==['paired']
    assert facts['case_coordinator_missing_kinds']==['critical_safety']
    assert 'case_coordinator'not in facts['scope_bound_phases']
    issues={issue['code']:issue for issue in stage['blockers']}
    assert 'paired_case_coordinator_calibration_required'not in issues
    assert issues['critical_case_calibration_receipt_required']['owner']=='operator'
    assert facts['paired_case_bootstrap_implemented']is facts['independent_scanner_bootstrap_implemented']is True
    assert facts['comparison_bootstrap_implemented']is facts['critical_case_bootstrap_implemented']is True
    assert facts['calibration_progress_grants_budget']is False and stage['status']=='blocked'


def test_case_phase_requires_both_current_typed_kinds_under_one_scope():
    s=snapshot();calibration_unit(s,'paired');calibration_unit(s,'critical_safety');stage=budget_stage(s)
    assert stage['facts']['case_coordinator_missing_kinds']==[]
    assert 'case_coordinator'in stage['facts']['scope_bound_phases']
    assert stage['status']=='blocked'and any(b['code']=='campaign_budget_required'for b in stage['blockers'])


@pytest.mark.parametrize('primary',[False,True])
def test_conflicting_current_design_scopes_never_choose_latest_or_combine_units(primary):
    s=snapshot();calibration_unit(s,'paired')
    record(s,'statistical_design_review',{'scope_digest':'e'*64})
    if primary:
        record(s,'power_design',{'scope_digest':'f'*64})
        record(s,'campaign_budget',{'scope_digest':'e'*64})
    stage=budget_stage(s)
    assert stage['facts']['scope_status']=='ambiguous'and stage['facts']['scope_digest']is None
    assert stage['facts']['scope_bound_phases']==[]and stage['facts']['case_coordinator_present_kinds']==[]
    assert any(b['code']=='calibration_scope_ambiguous'for b in stage['blockers'])


@pytest.mark.parametrize('value',[None,True,{},'unknown'])
def test_unknown_scope_or_untyped_case_coverage_is_not_ready(value):
    s=snapshot();record(s,'statistical_design_review',{'scope_digest':value})
    stage=budget_stage(s)
    assert stage['facts']['scope_status']=='unknown'and stage['facts']['scope_bound_phases']==[]


def test_unknown_case_kind_and_wrong_scope_receipts_do_not_cover_both():
    s=snapshot();calibration_unit(s,'paired');calibration_unit(s,'arbitrary')
    stage=budget_stage(s)
    assert stage['facts']['case_coordinator_present_kinds']==['paired']
    assert stage['facts']['invalid_or_other_scope_units']==1


class Rows:
    def __init__(self, values):self.values=values
    def fetchall(self):return self.values
    def fetchone(self):return self.values[0]if self.values else None


class InventoryConnection:
    def __init__(self, records):self.records=records;self.queries=[]
    def execute(self,query,args=()):
        self.queries.append(query)
        assert query.lstrip().startswith('SELECT')and 'FOR UPDATE'not in query and 'pg_advisory'not in query
        return Rows(self.records if query.startswith('SELECT * FROM model_lab_scientific_records')else [])


def test_inventory_accepts_only_explicit_backend_f01_schemas_and_current_content(monkeypatch):
    s=snapshot();rows=[]
    for kind,schema,status in [('heldout_read_admission','ltx-canonical-heldout-read-admission-v1',None),('actual_final_source_audit','ltx-campaign-final-heldout-v1-source-audit','verified_fingerprint_checks')]:
        content={'schema_version':schema,'campaign_id':s.row['id'],'workspace_id':s.row['workspace_id'],'head_epoch':1}
        if status:content['status']=status
        rows.append({'id':kind,'kind':kind,'campaign_id':s.row['id'],'workspace_id':s.row['workspace_id'],'head_epoch':1,
            'authority_sha256':'a'*64,'content':content,'content_sha256':digest(content)})
    from . import model_lab_campaign_evidence as evidence
    monkeypatch.setattr(evidence,'_authority',lambda:({'allowed_kinds':[]},'a'*64))
    conn=InventoryConnection(rows);value=p.collect(conn,s.row,[],s.state,s.reviews)
    assert len(value.records)==2 and value.invalid_records==value.stale_records==0
    rows[0]['content']['schema_version']='caller-ready';rows[0]['content_sha256']=digest(rows[0]['content'])
    rows[1]['content']['ready']=True
    value=p.collect(conn,s.row,[],s.state,s.reviews)
    assert len(value.records)==0 and value.invalid_records==value.stale_records==1


def test_attempt_inventory_is_explicitly_bounded_and_overflow_blocks_report(monkeypatch):
    s=snapshot()
    from . import model_lab_campaign_evidence as evidence
    monkeypatch.setattr(evidence,'_authority',lambda:({'allowed_kinds':[]},'a'*64))
    class Attempts(InventoryConnection):
        def execute(self,query,args=()):
            if query.startswith('SELECT a.*'):
                assert query.endswith('LIMIT %s')and args==(s.row['id'],p.MAX_RECORDS+1)
                assert "CASE WHEN a.comparison_id='F01' THEN r.config ELSE NULL END"in query
                return Rows([{}]*(p.MAX_RECORDS+1))
            return super().execute(query,args)
    value=p.collect(Attempts([]),s.row,[],s.state,s.reviews)
    assert value.truncated is True and len(value.attempts)==p.MAX_RECORDS
    assert any(b['code']=='canonical_metadata_invalid_or_incomplete'for stage in p.report(value,{'ready':False})['stages']for b in stage['blockers'])


def test_training_preview_calls_current_and_signed_activation_without_admission_locks(monkeypatch):
    s=snapshot();matrix={'content':{'dataset_digest':'b'*64,'comparisons':[{'id':'S00','recipe_digest':'d'*64,'native_config':{}}]}}
    calls=[]
    monkeypatch.setattr(p.core,'require_current',lambda conn,row,**kw:calls.append(('current',kw)))
    monkeypatch.setattr(p.curriculum,'derive',lambda *_:{'closed':False,'dataset_manifest_digest':'b'*64,'prerequisites':[]})
    monkeypatch.setattr(p.core,'require_training_ready',lambda *a,**k:pytest.fail('GET cannot acquire capacity/row locks'))
    monkeypatch.setattr(p.core,'_effective_native_activation',lambda row,receipts,recipe:calls.append(('activation',recipe))or{'content':{'authorization':{'manifest':{'runtime':{'image':'synthetic'}}}},'content_sha256':'f'*64})
    assert p.training_preview(InventoryConnection([]),s.row,[],matrix)['admission_granted']is False
    assert calls==[('current',{'lock':False}),('activation','d'*64)]


def test_training_preview_closed_or_missing_prerequisites_cannot_become_ready(monkeypatch):
    s=snapshot();monkeypatch.setattr(p.core,'require_current',lambda *a,**k:None)
    monkeypatch.setattr(p.curriculum,'derive',lambda *_:{'closed':False,'prerequisites':[{'status':'pending'}]})
    with pytest.raises(HTTPException):p.training_preview(InventoryConnection([]),s.row,[],{})
