"""Synthetic metadata proves reporting cannot turn missing inputs into grants."""
import json
from types import SimpleNamespace

from . import model_lab_dependency_intake as intake
from .test_model_lab_pipeline import snapshot, record


def report(state=None, protocol='physical_v1'):
    return intake.assemble(state or snapshot(), None, {}, 1, protocol, 'a'*64)


def test_empty_campaign_keeps_all_genuine_inputs_missing_and_requests_unsigned():
    value = report()
    assert all(r['state'] == 'missing' for r in value['requirements'])
    assert value['source_reviews']['approve'] == 0 and value['eligible_other_accounts'] == 1
    assert value['accounts_are_independent_people'] is False
    assert value['unsigned_request']['registration_payload'] is False
    assert value['unsigned_request']['approval_granted'] is False
    assert all(x is None for x in value['unsigned_request']['unprovided_inputs'].values())
    assert all(value[k] is False for k in ['admission_granted','providers_probed','dataset_media_read','resources_observed'])


def test_endpoint_selection_never_relabels_a_physical_certificate():
    state = snapshot()
    record(state, 'metric_qualification', {'execution_mode':'annotation_assisted',
        'qualification':{'qualified':True,'scope':'primary-camera-command','blockers':[]},
        'supported_input_shapes':['canonical_private_pair']})
    physical = {r['id']:r for r in report(state)['requirements']}
    perceived = {r['id']:r for r in report(state, 'perceived_camera_v1')['requirements']}
    assert physical['qualified_scoring']['state'] == 'registered_current'
    assert physical['native_input_coverage']['state'] == 'missing'
    assert perceived['qualified_scoring']['state'] == perceived['native_input_coverage']['state'] == 'missing'


def test_current_record_export_omits_private_proof_contents_and_retains_objections():
    state = snapshot(); state.reviews.update(approve=3, reject=1)
    record(state, 'operating_cost_qualification', {'token':'do-not-export', 'path':'/private/do-not-export'})
    value = report(state)
    assert {r['id']:r['state'] for r in value['requirements']}['source_reviews'] == 'missing'
    assert 'do-not-export' not in json.dumps(value)
    assert value['admission_granted'] is False


def test_inventory_reports_metadata_only_and_not_independent_people():
    known = SimpleNamespace(publisher_validation_groups=200, reserved_qualification_groups=110,
                            validation_groups=tuple(range(90)), final_groups=tuple(range(200)), evidence_sha256=('b'*64,'c'*64))
    value = intake.assemble(snapshot(), known, {}, 1, 'perceived_camera_v1', 'a'*64)
    assert value['source_inventory']['available_validation_tuning_groups'] == 90
    assert value['source_inventory']['media_opened'] is False
    assert value['scope']['proposed_primary_endpoint'] == 'perceived_camera_adherence'


def test_configured_headers_do_not_establish_qualification(monkeypatch):
    from . import model_lab_grounded_qualification as qualification
    monkeypatch.setenv('TULSHE_MODEL_LAB_GROUNDED_ISSUER_FILE', '/not-exported')
    monkeypatch.setenv('TULSHE_MODEL_LAB_GROUNDED_ISSUER_FILE_SHA256', 'c'*64)
    monkeypatch.setenv('TULSHE_MODEL_LAB_ECONOMICS_AUTHORITY_FILE', '/not-exported')
    monkeypatch.setattr(qualification, 'issuer_profile', lambda row: ({'dataset_digest':'b'*64}, 'c'*64))
    status = intake.profile_headers(snapshot().row, 'physical_v1', 'b'*64)
    assert status['metric_issuer']['state'] == 'header_valid_unverified'
    assert status['finance']['state'] == 'configured_unverified'
    assert '/not-exported' not in json.dumps(status)
    assert intake.profile_headers(snapshot().row, 'physical_v1', 'd'*64)['metric_issuer']['state'] == 'invalid'


def test_timing_counts_do_not_replace_current_canonical_human_decisions(monkeypatch):
    from . import model_lab_power_registration as power
    state=snapshot();source=record(state,'official_evaluation_import',{})
    state.assessment_counts={'source_timing':30}
    class Connection:
        def execute(self,sql,args):
            assert args[-1]==source['content_sha256']
            return SimpleNamespace(fetchall=lambda:[{'id':'review1'},{'id':'review2'},{'id':'review3'}])
    calls=[]
    def objection(conn,row,ids,**scope):
        calls.append((ids,scope));raise ValueError('POWER_HUMAN_OBJECTION_OR_BINDING')
    monkeypatch.setattr(power,'_assessments',objection)
    assert intake.timing_approvals(Connection(),state) is False
    assert calls[0][1]=={'kind':'source_timing','binding':source['content_sha256']}
    assert {r['id']:r['state']for r in report(state)['requirements']}['source_timing']=='missing'
