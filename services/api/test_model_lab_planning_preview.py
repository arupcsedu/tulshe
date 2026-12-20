"""Synthetic metadata and pure arithmetic; no DB, media or provider execution."""
from copy import deepcopy
import pytest
from fastapi import HTTPException

from . import model_lab_planning_preview as preview
from .db import digest


def request():
    return {'expected_head_epoch': 1, 'validation_groups': 200, 'final_groups': 200,
        'cameras': 1, 'seeds': 1, 'reliability_pairs': 368, 'safety_cases': 300,
        'assumed_scene_variance': None, 'target_power': .8, 'quote_credit_ceiling': None}


def known():
    return preview.Inventory('campaign_synthetic', 1,
        tuple(f'scn{i:05d}' for i in range(9600, 9800)),
        tuple(f'scn{i:05d}' for i in range(9800, 10000)), ('a'*64, 'b'*64))


def test_complete_counts_match_exact_matrix_and_keep_all_unknown_costs_and_authority():
    result = preview.calculate(known(), request())
    assert result['required_comparisons'] == 30 and result['selected_training_actions'] == 26
    assert result['validation_video_requests'] == 11200 and result['quote_credit_floor'] == 4089260
    assert result['final_matched_pairs'] == 200 and result['final_media_floor_met_on_counts_only'] is True
    assert result['primary_power']['conditional_normal_required_independent_groups'] is None
    assert result['actual_operating_cost_usd'] is result['complete_campaign_wall_seconds'] is None
    assert len(result['unknown_phases']) == 7
    assert all(result[k] is False for k in ['admission_granted', 'freeze_allowed', 'budget_approved',
        'quality_qualified', 'release_qualified', 'groups_frozen', 'source_independence_verified', 'sealed_media_accessed'])
    assert result['preview_sha256'] == digest({k:v for k,v in result.items() if k != 'preview_sha256'})


@pytest.mark.parametrize('power,expected', [(.8, 283), (.9, 379)])
def test_conditional_primary_variance_does_not_claim_current_inventory_is_powered(power, expected):
    result = preview.calculate(known(), {**request(), 'assumed_scene_variance': .09, 'target_power': power})
    assert result['primary_power']['conditional_normal_required_independent_groups'] == expected
    assert result['primary_power']['planned_group_count_meets_conditional_primary_requirement'] is False
    assert result['quality_qualified'] is False
    assert set(result['unqualified_other_endpoints']) == {'blinded_preference','prompt_adherence','temporal_stability','visual_quality'}


def test_views_seeds_pairs_and_credits_do_not_create_independent_groups_or_funding():
    result = preview.calculate(known(), {**request(), 'final_groups': 25, 'cameras': 8,
        'assumed_scene_variance': .09, 'quote_credit_ceiling': 50000})
    assert result['final_matched_pairs'] == 200
    assert result['primary_power']['planned_final_independent_groups'] == 25
    assert result['quote_ceiling_status'] == 'below_enumerated_quote_floor'
    assert result['budget_approved'] is False
    small = preview.calculate(known(), {**request(), 'final_groups': 2, 'validation_groups': 2})
    assert small['final_media_floor_met_on_counts_only'] is False


@pytest.mark.parametrize('change', [
    {'validation_groups': True}, {'validation_groups': 0}, {'final_groups': 201}, {'cameras': 17},
    {'seeds': 4}, {'reliability_pairs': -1}, {'safety_cases': 299}, {'safety_cases': 10001},
    {'target_power': True}, {'target_power': .5}, {'target_power': float('nan')},
    {'assumed_scene_variance': 0}, {'assumed_scene_variance': -1}, {'assumed_scene_variance': float('inf')},
    {'assumed_scene_variance': float('nan')}, {'assumed_scene_variance': 10**1000},
    {'quote_credit_ceiling': True}, {'quote_credit_ceiling': -1}, {'quote_credit_ceiling': 100000001},
    {'freeze_allowed': True}, {'profile_path': '/private/operator.json'}, {'quality_qualified': True},
    {'expected_head_epoch': True}, {'expected_head_epoch': 0},
])
def test_invalid_or_authority_claiming_requests_fail_before_arithmetic(change):
    with pytest.raises(HTTPException) as caught:
        preview.calculate(known(), {**request(), **change})
    assert caught.value.status_code == 422


def test_stale_head_and_inadequate_inventory_are_explicit_not_truncated():
    with pytest.raises(HTTPException) as caught:
        preview.calculate(known(), {**request(), 'expected_head_epoch': 2})
    assert caught.value.detail['code'] == 'campaign_head_changed'
    limited = preview.Inventory('campaign_synthetic',1,known().validation_groups[:10],known().final_groups,known().evidence_sha256)
    with pytest.raises(HTTPException) as caught: preview.calculate(limited,request())
    assert caught.value.detail['code'] == 'model_lab_planning_inventory_limit'
    with pytest.raises(ValueError,match='CANONICAL_INVENTORY'):preview.calculate({'caller_supplied': True},request())


class Rows:
    def __init__(self, rows): self.rows = rows
    def fetchall(self): return self.rows


class Metadata:
    def __init__(self, records, reserved=()): self.records = records; self.reserved=reserved; self.statements = []
    def execute(self, query, args):
        assert query.startswith('SELECT ') and 'FOR UPDATE' not in query
        self.statements.append((query,args)); return Rows([{'source_fingerprint':s}for s in self.reserved] if 'model_lab_metric_reserved_groups' in query else self.records)


@pytest.fixture
def metadata(monkeypatch):
    from . import model_lab_campaign_evidence as evidence
    monkeypatch.setattr(evidence,'_authority',lambda:({'allowed_kinds':['official_evaluation_import','official_evaluation_inventory']},'e'*64))
    monkeypatch.setattr(preview.core,'_receipts',lambda *_:[])
    monkeypatch.setattr(preview.curriculum,'derive',lambda *_:{'dataset_manifest_digest':'d'*64})
    validation={'status':'verified','dataset_digest':'d'*64,'official_split':'validation','group_ids':list(known().validation_groups),
        'manifest_digest':'c'*64,'source_fingerprints':{g:f'{i+1:064x}'for i,g in enumerate(known().validation_groups)}}
    final={'status':'verified','dataset_digest':'d'*64,'official_split':'test','metadata_only':True,
        'publisher_inventory':{'group_ids':list(known().final_groups)},'validation_import':{'evidence_id':'validation_one','digest':digest(validation)}}
    records=[{'kind':kind,'content':value,'content_sha256':digest(value),'head_epoch':1,'authority_sha256':'e'*64}
        for kind,value in [('official_evaluation_import',validation),('official_evaluation_inventory',final)]]
    return {'id':'campaign_synthetic','workspace_id':'workspace_synthetic','head_epoch':1},records


def test_inventory_is_current_hash_bound_bounded_metadata_only(metadata):
    row,records=metadata;conn=Metadata(records)
    result=preview.inventory(conn,row)
    assert result.validation_groups == known().validation_groups and result.final_groups == known().final_groups
    assert 'LIMIT 65' in conn.statements[0][0]
    assert 'head_epoch=%s AND authority_sha256=%s' in conn.statements[0][0]
    assert conn.statements[0][1][-2:]==(1,'e'*64)
    duplicate=deepcopy(records);duplicate.append(deepcopy(records[0]))
    assert preview.inventory(Metadata(duplicate),row)==result


def test_reserved_qualification_sources_are_excluded_from_draft_tuning_counts(metadata):
    row,records=metadata
    reserved=list(records[0]['content']['source_fingerprints'].values())[:110]
    result=preview.inventory(Metadata(records,reserved),row)
    assert result.publisher_validation_groups==200 and result.reserved_qualification_groups==110
    assert len(result.validation_groups)==90
    with pytest.raises(HTTPException):preview.calculate(result,request())
    value=preview.calculate(result,{**request(),'validation_groups':90})
    assert value['source_inventory']['reserved_qualification_groups']==110
    assert value['qualification_reserved_groups_used']is False


@pytest.mark.parametrize('fault',['head','authority','hash','dataset','overlap','reference','conflict','too_many'])
def test_stale_corrupt_ambiguous_or_excessive_inventory_cannot_be_used(metadata,fault):
    row,records=metadata;records=deepcopy(records)
    if fault=='head':records[0]['head_epoch']=2
    elif fault=='authority':records[0]['authority_sha256']='f'*64
    elif fault=='hash':records[0]['content_sha256']='f'*64
    elif fault=='dataset':records[0]['content']['dataset_digest']='f'*64
    elif fault=='overlap':records[1]['content']['publisher_inventory']['group_ids']=records[0]['content']['group_ids']
    elif fault=='reference':records[1]['content']['validation_import']['digest']='f'*64
    elif fault=='conflict':
        extra=deepcopy(records[0]);extra['content']['group_ids']=extra['content']['group_ids'][:-1];extra['content_sha256']=digest(extra['content']);records.append(extra)
    else:records*=33
    assert preview.inventory(Metadata(records),row) is None
