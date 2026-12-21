"""Pure prospective packet bounds; optional exact original metadata regression.

No DB, model, GPU or namespace replay. Sizing shapes are explicitly hypothetical
and cannot establish original decisions, native completion or qualification.
"""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from services.api import model_lab_private_video_preview as preview
from services.api.db import digest
from . import production_orchestrator as flow
from .agent_jobs import prompt,AgentFailure
from .test_private_preview_roles import preview_row,evidence,api,PreviewCalls,Children,Lane
from services.api.test_model_lab_private_video_preview_controls import preview_binding


def base(value):
    packet=evidence(value);packet['goal']=flow.PREVIEW_GOAL
    return packet


@pytest.mark.parametrize('duration',[20,25,30])
@pytest.mark.parametrize('scene',['A bounded original studio scene.','x'*2000,'🙂'*2000])
def test_all_nine_future_views_fit_with_maximum_accepted_prompt_and_failure_checks(preview_row,preview_binding,duration,scene):
    value=deepcopy(preview_row);cfg=value['config'];request={k:v for k,v in cfg['request'].items()if k!='request_body_digest'}
    request.update(prompt=scene,duration_seconds=duration)
    pair=preview.build_pair(preview_binding['source'],preview_binding['profile'],request['expected_profile_sha256'],request)
    pair['base']=cfg['base'];cfg['production']=pair
    cfg['runtime']=pair['runtime'];cfg['request']={**request,'request_body_digest':digest(request)}
    value['config_sha256']=digest(cfg)
    before=deepcopy(value);packet=base(value)
    control=flow.preview_packet_budget(packet)
    assert value==before and len(control['views'])==9
    assert {(r['role'],r['slot'])for r in control['views']}==set(flow.AGENT_SLOTS)
    assert control['receipt']['prospective_shapes_only']is True
    assert control['receipt']['canonical_job_id_max']==36 and control['receipt']['canonical_asset_id_max']==38
    assert max(control['receipt']['views'].values())<=flow.MAX_AGENT_PROMPT_BYTES==12000
    for spec in control['views']:
        view=spec['packet']
        assert len(prompt(spec['role'],view,scope='private-preview-v1').encode())==spec['rendered_bytes']
        assert view['training_executed']is view['primary_metric_qualified']is False
        assert view['policy']['production_eligible']is view['policy']['quality_qualified']is view['policy']['release_qualified']is False
        if spec['role']in flow.VERIFIERS:
            # The direct verifier sees the FULL check receipt so Client._call
            # persists its original map in canonical task evidence.
            assert view['role_tests']['checks'] and view['role_tests']['passed']is False
        if spec['slot']=='master-final':
            assert view['scene_prompt']['included_complete']is False
            for role,decision in view['verifiers'].items():
                receipt=decision['executed_tests_summary']
                assert decision['tests_passed']is receipt['passed']is False
                assert receipt['check_count']==len(receipt['failed_checks'])>0
                assert receipt['digest'] and receipt['checks_sha256']
                assert decision['canonical_job_id']and decision['decision_sha256']


def test_actual_decision_text_is_never_sliced_and_every_veto_test_flag_survives(preview_row):
    packet=base(preview_row)
    control=flow.preview_packet_budget(packet)
    final=next(r['packet']for r in control['views']if r['slot']=='master-final')
    # Use actual source-shaped deterministic failures, not fabricated acceptance.
    checks={role:flow.verifier(role,{**packet,'production_jobs':{},'production_receipt':{}})for role in flow.VERIFIERS}
    decisions={role:{'role':role,'summary':'🙂'*1000,'feedback':['🙂'*500]*4,'verdict':'revise',
        'next_task':'revise','tests_passed':False,'executed_tests':tests,
        'evidence':{'canonical_job_id':'job_'+'1'*32,'decision_sha256':'2'*64}}for role,tests in checks.items()}
    full={**packet,'verifiers':decisions,'production_receipt':{'quality_qualified':False,'release_qualified':False},
          'operation':flow.PREVIEW_FINAL_OPERATION}
    before=deepcopy(full);view=flow.agent_packet('master','master-final',full)
    assert full==before and view['full_packet_digest']==digest(full)
    for role,original in decisions.items():
        projected=view['verifiers'][role]
        assert projected['verdict']=='revise'and projected['next_task']=='revise'and projected['tests_passed']is False
        assert projected['executed_tests_summary']['digest']==original['executed_tests']['digest']
        assert projected['executed_tests_summary']['failed_checks']==sorted(
            key for key,flag in original['executed_tests']['checks'].items()if not flag)
        assert 'summary'not in projected and 'feedback'not in projected
    assert 'digest-bound'in view['evidence_view']or'digest-referenced'in view['evidence_view']


def test_unbounded_or_tampered_test_receipts_cannot_be_hidden_in_a_summary():
    original={'method':'source-check','checks':{'source':False},'passed':False}
    original['digest']=digest(original)
    assert flow._preview_test_summary(original)['failed_checks']==['source']
    for change in [dict(digest='0'*64),dict(passed=True),dict(checks={'source':'false'})]:
        with pytest.raises(AgentFailure):flow._preview_test_summary({**original,**change})


def test_all_thirteen_cpu_preflights_precede_media_and_persist_counts(api,preview_row,monkeypatch):
    checked=[];events=[];client=PreviewCalls();children=Children()
    def count(role,slot,packet):
        checked.append(slot)
        return {'method':'explicit-synthetic-tokenizer-only','input_tokens':120,'output_tokens':512,
                'request_sha256':digest(packet),'output_profile_sha256':'0'*64}
    client.preflight_packet=count
    monkeypatch.setattr(flow.lab,'event',lambda conn,ident,role,kind,detail:events.append((kind,detail)))
    original=children.create_children
    def create(conn,row):
        assert len(checked)==13
        return original(conn,row)
    children.create_children=create
    flow.ProductionOrchestrator(preview_row,lambda:None,client=client,children=children,lane=Lane(),pause=lambda _:None).run()
    assert len(checked)==13
    proofs=[value for kind,value in events if kind=='projection_budget_checked']
    assert len(proofs)==2 and len(proofs[0]['tokenizer_checks'])==9 and len(proofs[1]['tokenizer_checks'])==4
    for proof in proofs:
        assert proof['generation_requests']==0
        assert proof['digest']==digest({k:v for k,v in proof.items()if k!='digest'})
        assert all(v['input_tokens']==120 and v['output_tokens']==512 for v in proof['tokenizer_checks'].values())


def test_failed_full_request_preflight_stops_before_any_agent_or_lane_start(api,preview_row):
    client=PreviewCalls();lane=Lane();children=Children()
    def reject(*args):raise AgentFailure('SYNTHETIC_EXACT_TOKEN_LIMIT')
    client.preflight_packet=reject
    with pytest.raises(AgentFailure,match='EXACT_TOKEN_LIMIT'):
        flow.ProductionOrchestrator(preview_row,lambda:None,client=client,children=children,lane=lane).run()
    assert not client.log and not lane.events and children.create_calls==0


def test_original_failed_final_packet_metadata_fits_without_altering_original():
    supplied=os.getenv('TULSHE_PREVIEW_PACKET_EXPORT')
    if not supplied:pytest.skip('Optional exact operator-export regression; no private discovery.')
    value=json.loads(Path(supplied).read_text());full=value['packet'];before=deepcopy(full)
    assert digest(full)==value['packet_sha256']=='d0dae46a43678c46ecd9e9da6e6ada380e30e87424fc2a8bfc92c339ce60957b'
    view=flow.agent_packet('master','master-final',full)
    assert full==before and view['full_packet_digest']==digest(full)
    assert len(prompt('master',view,scope='private-preview-v1').encode())<12000
    assert all(v['verdict']=='accept'and v['next_task']=='complete'and v['tests_passed']is True
               for v in view['verifiers'].values())
    control=flow.preview_packet_budget(full,developers=full['developers'])
    assert max(control['receipt']['views'].values())<=12000
