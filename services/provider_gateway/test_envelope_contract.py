"""Live supplier envelopes cannot inherit the fixture's unscoped defaults."""
from copy import deepcopy
import jsonschema,pytest
from tools.contracts import PROVIDER,internal

LEGACY={'schema_version':'1.0.0','request_id':'request_fixture','attempt_id':'attempt_fixture','job_id':'job_fixture','reservation_id':'job_fixture','provider_id':'fixture-provider','model_id':'external-video-fixture','region':'us','rate_revision':'fixture-rate-v1','max_spend_minor':65,'currency':'USD','max_units':5,'unit':'seconds','consent':{'accepted':True,'provider':'fixture-provider','region':'us','policy_version':'fixture-consent-v1'},'asset_refs':[],'input':{'prompt':'Public original synthetic scene.'},'deadline':'2030-01-01T00:00:00Z'}
def live():return {**deepcopy(LEGACY),'provider_id':'runway','model_id':'gen4.5','workspace_id':'workspace_fixture','parameters':{'duration_seconds':5},'funding_source':'paid','max_units':5000,'unit':'milliseconds','consent':{'accepted':True,'provider':'runway','region':'us','policy_version':'fixture-policy','retention_policy':'Synthetic private provider boundary; no external call'}}

def test_legacy_fixture_and_scoped_live_forms_are_explicitly_compatible():
    validator=jsonschema.Draft202012Validator(internal(PROVIDER));validator.validate(LEGACY);validator.validate(live())

@pytest.mark.parametrize('field',['workspace_id','parameters','funding_source'])
def test_live_provider_requires_scoped_admission_fields(field):
    value=live();value.pop(field);assert not jsonschema.Draft202012Validator(internal(PROVIDER)).is_valid(value)

@pytest.mark.parametrize('change',[{'schema_version':'999.0.0'},{'unit':'seconds'},{'funding_source':'allowance'},{'max_units':0},{'consent':{'accepted':False,'provider':'runway','region':'us','policy_version':'fixture-policy','retention_policy':'Synthetic only'}}])
def test_live_protocol_cannot_borrow_fixture_version_units_or_consent(change):
    assert not jsonschema.Draft202012Validator(internal(PROVIDER)).is_valid({**live(),**change})
