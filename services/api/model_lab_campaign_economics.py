"""Authenticate an approved actual-pricing issuer, never invent operating cost."""
import base64,hashlib,os
from pathlib import Path
from . import model_lab_curriculum as core
from .db import digest,now

METHODS={'metered_gpu_allocation_invoice_v1','metered_provider_usage_invoice_v1'}


def require(value,code):
 if not value:raise ValueError(code)


def source_digest():
 root=Path(__file__).resolve().parents[2]
 names=['services/api/model_lab_campaign_economics.py','services/api/model_lab_metrics.py']
 return digest({name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in names})


def validate_pricing(conn,row,payload,authority):
 from . import model_lab_campaign_evidence as evidence
 from .model_lab_campaigns import _timestamp
 require(type(payload)is dict and set(payload)=={'pricing_record_sha256','method_id'},'ECONOMICS_CERTIFICATE_SCHEMA')
 path=os.environ.get('TULSHE_MODEL_LAB_ECONOMICS_AUTHORITY_FILE')
 require(path,'ECONOMICS_APPROVED_ISSUER_UNAVAILABLE')
 issuer,issuer_sha=core._private_record(path)
 require(type(issuer)is dict and set(issuer)=={'schema_version','public_key','provider_ids','methods','source_digest'}
  and issuer['schema_version']=='ltx-model-lab-economics-authority-v1'and issuer['source_digest']==source_digest()
  and type(issuer['provider_ids'])is list and issuer['provider_ids']and len(issuer['provider_ids'])<=16
  and all(type(value)is str and core.ID.fullmatch(value)for value in issuer['provider_ids'])
  and type(issuer['methods'])is list and set(issuer['methods'])<=METHODS,'ECONOMICS_ISSUER_CHANGED')
 envelope=evidence._proof(authority,payload['pricing_record_sha256'])
 require(type(envelope)is dict and set(envelope)=={'algorithm','claims','signature'}and envelope['algorithm']=='Ed25519','ECONOMICS_ISSUER_SIGNATURE')
 from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
 from ml.ltx_lab.spec import packed
 try:Ed25519PublicKey.from_public_bytes(base64.b64decode(issuer['public_key'],validate=True)).verify(
  base64.b64decode(envelope['signature'],validate=True),packed(envelope['claims']))
 except Exception as error:raise ValueError('ECONOMICS_ISSUER_SIGNATURE')from error
 claims=envelope['claims']
 require(type(claims)is dict and set(claims)=={'schema_version','provider_id','method_id','pricing_source_sha256','valid_from','expires_at','currency','basis','usage_export_schema'}
  and claims['schema_version']=='ltx-model-lab-actual-pricing-v1'and claims['provider_id']in issuer['provider_ids']
  and claims['method_id']==payload['method_id']and claims['method_id']in issuer['methods']
  and type(claims['pricing_source_sha256'])is str and core.definitions.SHA.fullmatch(claims['pricing_source_sha256'])
  and claims['currency']=='USD'and claims['basis']=='authenticated_actual_usage_invoice'
  and claims['usage_export_schema']=='ltx-canonical-actual-cost-record-v1','ECONOMICS_ACTUAL_SOURCE_REQUIRED')
 start=_timestamp(claims['valid_from']);end=_timestamp(claims['expires_at'])
 require(start<=now()<end and 0<(end-start).total_seconds()<=366*86400,'ECONOMICS_PRICING_EXPIRED')
 require(core._private_record(path)[1]==issuer_sha,'ECONOMICS_ISSUER_CHANGED')
 imported=evidence._imported(conn,row)
 return {'dataset_digest':imported['manifest_digest'],'method_id':claims['method_id'],
  'pricing_source_sha256':claims['pricing_source_sha256'],'provider_id':claims['provider_id'],
  'expires_at':claims['expires_at'],'currency':'USD','basis':claims['basis'],
  'pricing_record_sha256':payload['pricing_record_sha256'],'finance_authority_sha256':issuer_sha,
  'gpu_usage_inferred_from_wall_time':False,'credits_are_operating_cost':False}
