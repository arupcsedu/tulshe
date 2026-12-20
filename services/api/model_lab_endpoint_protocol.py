"""Explicit prospective endpoint selection; physical and perceived never alias."""
from copy import deepcopy
import re

PHYSICAL='camera_compliance'
PERCEIVED='perceived_camera_adherence'
PERCEIVED_CERT='ltx-perceived-camera-metric-qualification-v1'
SELECTION='ltx-evaluation-endpoint-protocol-v2'
POWER_REQUEST='ltx-cohort-freeze-request-v2'
REPORT='ltx-campaign-paired-measurements-v2'
OBSERVATIONS='ltx-validation-paired-observations-v2'
UNIT='ltx-canonical-validation-unit-v2'
CONTROL_UNIT='ltx-canonical-baseline-control-unit-v2'
SHA=re.compile(r'^[a-f0-9]{64}$')


def require(value,code):
    if not value:raise ValueError('ENDPOINT_PROTOCOL_'+code)


def validate_selection(value):
    require(type(value)is dict and set(value)=={'schema_version','primary_endpoint','statistical_protocol_sha256'}
        and value['schema_version']==SELECTION and value['primary_endpoint']==PERCEIVED
        and type(value['statistical_protocol_sha256'])is str and SHA.fullmatch(value['statistical_protocol_sha256']),'EXPLICIT_PERCEIVED_SELECTION')
    return deepcopy(value)


def primary(certificate):
    require(type(certificate)is dict,'CERTIFICATE')
    if certificate.get('schema_version')==PERCEIVED_CERT:
        require(certificate.get('primary_endpoint')==PERCEIVED
            and certificate.get('qualification',{}).get('scope')=='perceived-camera-adherence'
            and type(certificate.get('statistical_protocol_sha256'))is str
            and SHA.fullmatch(certificate['statistical_protocol_sha256']),'PERCEIVED_CERTIFICATE_SEMANTICS')
        return PERCEIVED
    require(certificate.get('primary_endpoint') in {None,PHYSICAL}
        and certificate.get('qualification',{}).get('scope')=='primary-camera-command','PHYSICAL_CERTIFICATE_SEMANTICS')
    return PHYSICAL


def qualified(certificate):
    try:primary(certificate)
    except(ValueError,TypeError):return False
    return certificate.get('qualification',{}).get('qualified')is True and not certificate['qualification'].get('blockers')


def selection(certificate):
    if primary(certificate)==PHYSICAL:return None
    return {'schema_version':SELECTION,'primary_endpoint':PERCEIVED,
        'statistical_protocol_sha256':certificate['statistical_protocol_sha256']}


def require_selection(certificate,value):
    expected=selection(certificate)
    if expected is None:require(value is None,'OLD_PRIMARY_CANNOT_BE_RESELECTED')
    else:require(validate_selection(value)==expected,'CERTIFICATE_AND_PROSPECTIVE_SELECTION')
    return primary(certificate)


def metric_id(certificate,endpoint):
    return primary(certificate) if endpoint=='primary' else {'prompt_adherence':'prompt_adherence',
        'temporal_stability':'temporal_consistency','visual_quality':'human_consensus','blinded_preference':'human_consensus'}[endpoint]


def method_id(certificate,endpoint):
    if primary(certificate)==PERCEIVED:
        return certificate['endpoint_methods'][PERCEIVED if endpoint=='primary' else endpoint]
    return certificate.get('endpoint_methods',{}).get(endpoint,certificate.get('method_id') if endpoint=='primary' else None)


def request_selection(request):
    if request.get('schema_version')==POWER_REQUEST:return validate_selection(request.get('endpoint_protocol'))
    require('endpoint_protocol'not in request,'LEGACY_REQUEST_CANNOT_CHANGE_ENDPOINT')
    return None


def report_schema(certificate):return REPORT if primary(certificate)==PERCEIVED else 'ltx-campaign-paired-measurements-v1'
def unit_schema(certificate,*,control=False):
    if primary(certificate)==PERCEIVED:return CONTROL_UNIT if control else UNIT
    return 'ltx-canonical-baseline-control-unit-v1' if control else 'ltx-canonical-validation-unit-v1'
