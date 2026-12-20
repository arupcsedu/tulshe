"""Paired scene aggregation and fail-closed proposal contracts, without services."""
from copy import deepcopy
from pathlib import Path

import pytest

from tools import ltx_cohort_proposal as p


@pytest.fixture
def setup(tmp_path, monkeypatch):
    tmp_path.chmod(0o700); root=tmp_path/'evaluation';root.mkdir(mode=0o700)
    ident='a'*64;folder=root/'imports'/ident;folder.mkdir(parents=True,mode=0o700)
    records=[{'sample_id':f'scn{scene:05d}-cam{camera:02d}','group_id':f'scn{scene:05d}'}
        for scene in [9600,9601]for camera in [0,1]]
    p.official.tiny._write(folder/'validation.jsonl',b''.join(p.official.tiny.packed(x)+b'\n'for x in records))
    training={'manifest_digest':'b'*64,'all_previously_designated_groups':['scn00000']}
    evaluation={'manifest_digest':'c'*64,'official_split':'validation','training':training,
        'evaluation':{'group_ids':['scn09600','scn09601'],'records_file':f'imports/{ident}/validation.jsonl'},
        'source':{'documents':{}}}
    monkeypatch.setattr(p.official,'training_inventory',lambda *_:training)
    monkeypatch.setattr(p.official,'verify_manifest',lambda *_a,**_k:evaluation)
    monkeypatch.setattr(p.official,'audit_cross_import_overlap',lambda *_:{
        'scene_id_overlap':[],'metadata_fingerprint_overlap':[],'exact_rgb_file_overlap_count':0,
        'perceptual_review_complete':False,'independence_from_tiny_verified':False,'audit_digest':'2'*64})
    request=p.template();request['training']={'root':str(tmp_path/'training'),'import_id':'d'*64,'manifest_digest':'b'*64}
    request['evaluation']={'root':str(root),'import_id':ident,'manifest_digest':'c'*64}
    request.update(validation_group_ids=['scn09600','scn09601'],camera_ids=['cam00','cam01'],generation_seeds=[42,43],
        final_group_ids=[f'scn{x:05d}'for x in range(9800,10000)])
    request['workload'].update(planned_groups=200,prompts_per_group=2,generation_seeds=2)
    rows=[]
    for sample in records:
        for seed in [42,43]:
            for endpoint in p.design.ENDPOINTS:
                delta=.01 if sample['group_id']=='scn09600'else-.01
                rows.append({**sample,'seed':seed,'endpoint':endpoint,'baseline':.5,
                    'candidate':(.6 if endpoint=='blinded_preference'else.5)+delta,
                    'status':'measured','unit_evidence_sha256':'e'*64})
    doc={'schema_version':p.OBSERVATIONS,'dataset_id':p.official.tiny.DATASET_ID,
        'training_manifest_digest':'b'*64,'official_evaluation_manifest_digest':'c'*64,
        'split':'validation','inference_settings_digest':'f'*64,'inference_settings_record_digest':'2'*64,
        'qualified_metric_receipt_digest':'1'*64,'rows':rows}
    return request,doc,tmp_path/'observations.json',evaluation


def observations(case):
    request,doc,path,_=case
    p.official.tiny._write(path,p.official.tiny.packed(doc))
    request['observations']={'path':str(path),'sha256':p.official._sha(path.read_bytes())}
    return request


def test_scene_averages_not_views_seeds_or_three_reviewers_determine_variance(setup):
    result=p.build_proposal(observations(setup))
    assert len(result['endpoints'])==5
    for endpoint in result['endpoints']:
        assert endpoint['complete_scene_groups']==2 and endpoint['observations_per_scene']==4
        assert endpoint['measured_scene_sample_variance']==pytest.approx(.0002)
    assert result['independent_group_count']==200
    assert result['reviewers_count_as_independent_groups']is False
    assert result['freeze_allowed']is result['quality_qualified']is result['release_qualified']is False
    assert 'canonical_reference_membership_and_current_head_require_trusted_registrar'in result['blockers']
    assert 'official_test_archive_membership_and_source_fingerprints_not_yet_verified'in result['blockers']
    assert any(x.startswith('missing_canonical_source_review')for x in result['blockers'])


def test_no_observations_remains_unknown_not_fabricated_from_design_assumptions(setup):
    result=p.build_proposal(setup[0])
    assert all(x['measured_scene_sample_variance']is None and x['complete_scene_groups']==0 for x in result['endpoints'])
    assert 'measured_validation_observations_unavailable'in result['blockers']
    assert result['validation_observations_record_sha256']is None
    assert 'required_group_count_unavailable:primary'in result['blockers']
    assert 'final_scene_inventory_below_registered_design:primary'not in result['blockers']


def test_canonical_resolver_compares_actual_units_instead_of_hash_flags(setup):
    request=observations(setup);rows=setup[1]['rows'];calls=[]
    def canonical(digest,**scope):
        calls.append(scope)
        return next(deepcopy(row)for row in rows if row['sample_id']==scope['sample_id']
            and row['seed']==scope['seed']and row['endpoint']==scope['endpoint'])
    verified=p.build_proposal(request,verify_unit_evidence=canonical)
    assert len(calls)==len(rows)and verified['unit_evidence_verified_by_canonical_resolver']is True
    assert verified['freeze_allowed']is False
    def forged(*args,**scope):
        actual=canonical(*args,**scope);actual['candidate']=.99;return actual
    with pytest.raises(ValueError,match='CANONICAL_OBSERVATION_MISMATCH'):
        p.build_proposal(request,verify_unit_evidence=forged)
    with pytest.raises(ValueError,match='CANONICAL_OBSERVATION_MISMATCH'):
        p.build_proposal(request,verify_unit_evidence=lambda *_a,**_k:True)


@pytest.mark.parametrize('mutation',['variance','powered','qualified','review_count'])
def test_arbitrary_declarations_are_not_observation_evidence(setup,mutation):
    setup[0][mutation]=True
    with pytest.raises(ValueError,match='REQUEST_SCHEMA'):p.build_proposal(setup[0])


def test_changed_observation_bytes_fail_exact_external_hash(setup):
    request=observations(setup);setup[2].write_bytes(b'{}')
    with pytest.raises(ValueError,match='OBSERVATION_HASH'):p.build_proposal(request)


def test_settings_content_hash_is_distinct_from_canonical_record_hash(setup):
    request=observations(setup)
    request['canonical_references']['inference_settings_record']={'evidence_id':'settings-record','digest':'2'*64}
    result=p.build_proposal(request)
    assert result['canonical_references']['inference_settings_record']['digest']=='2'*64
    assert setup[1]['inference_settings_digest']=='f'*64


@pytest.mark.parametrize('mutation',['duplicate','test_scene','wrong_seed','wrong_settings','wrong_method','nonfinite','boolean','extra_flag'])
def test_mixed_or_ambiguous_observations_fail_before_design(setup,mutation):
    request,doc,_,_=setup
    if mutation=='duplicate':doc['rows'].append(deepcopy(doc['rows'][0]))
    elif mutation=='test_scene':doc['rows'][0]['group_id']='scn09800'
    elif mutation=='wrong_seed':doc['rows'][0]['seed']=44
    elif mutation=='wrong_settings':request['canonical_references']['inference_settings_record']={'evidence_id':'settings','digest':'a'*64}
    elif mutation=='wrong_method':request['canonical_references']['qualified_metric_receipt']={'evidence_id':'method','digest':'a'*64}
    elif mutation=='nonfinite':doc['rows'][0]['candidate']=float('inf')
    elif mutation=='boolean':doc['rows'][0]['candidate']=True
    elif mutation=='extra_flag':doc['rows'][0]['qualified']=True
    with pytest.raises(ValueError):p.build_proposal(observations(setup))


def test_incomplete_endpoint_never_substitutes_other_endpoint_variance(setup):
    setup[1]['rows']=[x for x in setup[1]['rows']if not(x['endpoint']=='primary'and x['seed']==43)]
    result=p.build_proposal(observations(setup));primary=result['endpoints'][0]
    assert primary['measured_scene_sample_variance']is None
    assert 'incomplete_measured_validation_schedule:primary'in result['blockers']


def test_zero_sample_variance_is_not_known_population_variance(setup):
    for row in setup[1]['rows']:row['candidate']=.6
    result=p.build_proposal(observations(setup))
    assert all(x['conditional_normal_joint_required_groups']is None for x in result['endpoints'])
    assert any(x.startswith('zero_observed_variance')for x in result['blockers'])


def test_hoeffding_shortfall_is_labeled_sufficient_not_universal_impossibility(setup):
    setup[0]['design_method']='hoeffding_sufficient'
    result=p.build_proposal(observations(setup))
    assert all(not x['meets_selected_design']for x in result['endpoints'])
    assert any('not necessary'in x for x in result['limitations'])


def test_release_floor_missing_safety_and_cross_import_unknowns_stay_blocked(setup):
    result=p.build_proposal(observations(setup))
    assert result['release_constraints']['final_media_pairs']==200
    assert result['release_constraints']['critical_safety_cases']==300
    assert result['release_constraints']['independent_reviewers']==3
    assert result['release_schedule']['final_media_pairs_planned']==800
    assert result['release_schedule']['critical_safety_cases_planned']==0
    assert 'critical_safety_cases_below_release_floor_300'in result['blockers']
    assert 'cross_import_independence_not_verified'in result['blockers']
    assert 'cross_import_perceptual_candidates_require_independent_review'in result['blockers']


def test_safety_inventory_requires_300_distinct_bound_cases_not_declared_count(setup):
    request=observations(setup);path=setup[2].parent/'safety.json'
    cases={'schema_version':'ltx-critical-safety-case-inventory-v1','cases':[
        {'case_id':f'case-{i}','case_digest':p.official.tiny.digest({'case':i})}for i in range(300)]}
    p.official.tiny._write(path,p.official.tiny.packed(cases))
    request['critical_safety_inventory']={'path':str(path),'sha256':p.official._sha(path.read_bytes())}
    got=p.build_proposal(request)
    assert got['release_schedule']['critical_safety_cases_planned']==300
    assert 'critical_safety_cases_below_release_floor_300'not in got['blockers']
    assert got['freeze_allowed']is False
    cases['cases'][-1]=deepcopy(cases['cases'][0]);path.unlink();p.official.tiny._write(path,p.official.tiny.packed(cases))
    request['critical_safety_inventory']['sha256']=p.official._sha(path.read_bytes())
    with pytest.raises(ValueError,match='SAFETY_CASE_IDENTITY'):p.build_proposal(request)


def test_media_pair_floor_is_separate_from_conditional_statistical_count(setup):
    request=setup[0];request['final_group_ids']=['scn09800'];request['workload']['planned_groups']=1
    result=p.build_proposal(observations(setup))
    assert result['release_schedule']['final_media_pairs_planned']==4
    assert 'final_media_pairs_below_release_floor_200'in result['blockers']
    assert result['freeze_allowed']is False


@pytest.mark.parametrize('mutation',['train_final','validation_final','repeated_final','views_as_groups','unmatched_workload','four_reviewers'])
def test_groups_and_budget_schedule_cannot_silently_expand(setup,mutation):
    request=setup[0]
    if mutation=='train_final':request['final_group_ids']=['scn00000']
    elif mutation=='validation_final':request['final_group_ids']=['scn09600']
    elif mutation=='repeated_final':request['final_group_ids']*=2
    elif mutation=='views_as_groups':request['final_group_ids']=['scn09800-cam00']
    elif mutation=='unmatched_workload':request['workload']['planned_groups']=201
    elif mutation=='four_reviewers':request['workload']['reviewers_per_pair']=4
    with pytest.raises(ValueError):p.build_proposal(observations(setup))
