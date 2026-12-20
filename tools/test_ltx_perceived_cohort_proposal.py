"""Explicit prospective perceived designs, using only private synthetic metadata."""
from copy import deepcopy
import pytest

from tools import ltx_cohort_proposal as p
from tools.test_ltx_cohort_proposal import setup,observations
from services.api import model_lab_endpoint_protocol as ep


def statistical_document():
    values={'primary':(.23,.07),'prompt_adherence':(.04,-.02),'temporal_stability':(.05,-.03),
        'visual_quality':(.02,-.04),'blinded_preference':(.67,.54)}
    return {'schema_version':p.STATISTICAL_PROTOCOL,'primary_endpoint':ep.PERCEIVED,
        'confidence':.95,'interval':'central_two_sided','power':.8,'design_method':'conditional_normal',
        'endpoint_designs':{k:{'expected_mean':a,'margin':b,
            'value_range':[0.,1.]if k=='blinded_preference'else[-1.,1.]}for k,(a,b)in values.items()}}


@pytest.mark.parametrize('endpoint,margin', [('primary',-.01),('blinded_preference',.49),
    ('prompt_adherence',-.051),('temporal_stability',-.051),('visual_quality',-.051)])
def test_new_design_cannot_release_negative_gain_chance_or_weaken_unchanged_quality(endpoint,margin):
    document=statistical_document();document['endpoint_designs'][endpoint]['margin']=margin
    with pytest.raises(ValueError,match='RELEASE_MARGIN_FLOOR'):
        p.validate_statistical_protocol(document)


def test_explicit_new_primary_margin_does_not_inherit_physical_five_point_default():
    document=statistical_document();document['endpoint_designs']['primary']['margin']=.01
    assert p.validate_statistical_protocol(document)['endpoint_designs']['primary']['margin']==.01


def perceived_request(case):
    request,doc,path,_=case;protocol=statistical_document()
    protocolpath=path.parent/'synthetic-statistical-protocol.json'
    raw=p.official.tiny.packed(protocol);p.official.tiny._write(protocolpath,raw)
    selection={'schema_version':ep.SELECTION,'primary_endpoint':ep.PERCEIVED,
        'statistical_protocol_sha256':p.official._sha(raw)}
    request.update(schema_version=ep.POWER_REQUEST,endpoint_protocol=selection,
        statistical_protocol={'path':str(protocolpath),'sha256':selection['statistical_protocol_sha256']})
    doc.update(schema_version=ep.OBSERVATIONS,endpoint_protocol=deepcopy(selection))
    return observations(case)


def test_perceived_request_uses_explicit_new_design_assumptions_without_relabeling(setup):
    request=perceived_request(setup);result=p.build_proposal(request)
    assert result['schema_version']=='ltx-powered-cohort-proposal-v2'
    assert result['endpoint_protocol']==request['endpoint_protocol']
    assert result['primary_metric_id']==ep.PERCEIVED
    protocol=statistical_document()
    for row in result['endpoints']:
        spec=protocol['endpoint_designs'][row['endpoint']]
        assert row['expected_mean_design_assumption']==spec['expected_mean']
        assert row['required_central95_lower_bound_exceeds']==spec['margin']
    assert result['endpoints'][0]['expected_mean_design_assumption']!=.1
    assert result['freeze_allowed'] is result['release_qualified'] is False


def test_v2_template_requires_explicit_selection_and_separate_statistical_document():
    selection={'schema_version':ep.SELECTION,'primary_endpoint':ep.PERCEIVED,'statistical_protocol_sha256':'a'*64}
    new=p.template(endpoint_protocol=selection)
    assert new['schema_version']==ep.POWER_REQUEST and new['statistical_protocol'] is None
    old=p.template();assert old['schema_version']==p.SCHEMA and 'endpoint_protocol'not in old
    assert 'statistical_protocol'not in old


@pytest.mark.parametrize('mutation',[
    lambda r:r.pop('statistical_protocol'),
    lambda r:r.update(statistical_protocol=None),
    lambda r:r['statistical_protocol'].update(sha256='f'*64),
    lambda r:r['endpoint_protocol'].update(primary_endpoint='camera_compliance'),
    lambda r:r['endpoint_protocol'].update(statistical_protocol_sha256='f'*64),
])
def test_new_statistical_inputs_cannot_be_omitted_or_mixed_with_old_primary(setup,mutation):
    request=perceived_request(setup);mutation(request)
    with pytest.raises(ValueError):p.build_proposal(request)


def test_old_observation_rows_cannot_be_retagged_by_request_only(setup):
    request=perceived_request(setup);doc=setup[1]
    doc['schema_version']=p.OBSERVATIONS;doc.pop('endpoint_protocol')
    setup[2].unlink()
    with pytest.raises(ValueError,match='OBSERVATION_SCOPE'):p.build_proposal(observations(setup))


def test_old_request_cannot_carry_new_selection_even_with_valid_hash(setup):
    request=perceived_request(setup);request['schema_version']=p.SCHEMA
    with pytest.raises(ValueError,match='LEGACY_REQUEST_CANNOT_CHANGE_ENDPOINT'):p.build_proposal(request)


@pytest.mark.parametrize('mutation',[
    lambda d:d.pop('endpoint_designs'),
    lambda d:d['endpoint_designs']['primary'].pop('margin'),
    lambda d:d['endpoint_designs']['primary'].update(value_range=[0,1]),
    lambda d:d['endpoint_designs']['primary'].update(expected_mean=True),
    lambda d:d['endpoint_designs']['primary'].update(margin=float('nan')),
    lambda d:d['endpoint_designs']['primary'].update(margin=.4),
    lambda d:d.update(primary_endpoint='camera_compliance'),
    lambda d:d.update(confidence=.90),
])
def test_raw_campaign_statistical_protocol_validator_has_no_defaults(mutation):
    doc=statistical_document();mutation(doc)
    with pytest.raises(ValueError):p.validate_statistical_protocol(doc)


def test_missing_or_changed_statistical_bytes_never_use_old_thresholds(setup):
    request=perceived_request(setup)
    path=p.Path(request['statistical_protocol']['path']);path.write_bytes(b'{}')
    with pytest.raises(ValueError,match='STATISTICAL_PROTOCOL_HASH'):p.build_proposal(request)
