"""Bounded source contracts only; no qualified GPU, human or finance evidence."""
from copy import deepcopy
from datetime import timedelta
import base64
import json
import pytest
from fastapi import HTTPException
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from . import model_lab_campaigns as flow,model_lab_campaign_economics as economics
from . import model_lab_campaign_evidence as evidence,model_lab_production as production
from .db import now
from ml.ltx_lab.spec import packed


def test_operator_caps_are_finite_private_and_do_not_auto_increase(monkeypatch,tmp_path):
 monkeypatch.delenv('TULSHE_MODEL_LAB_CAMPAIGN_CAPS_FILE',raising=False)
 defaults,old=flow.server_caps();assert defaults['max_credits']==100000
 document={'schema_version':'ltx-campaign-server-caps-v1','limits':{**defaults,'max_credits':500000}}
 path=tmp_path/'caps.json';path.write_text(json.dumps(document));path.chmod(0o600)
 monkeypatch.setenv('TULSHE_MODEL_LAB_CAMPAIGN_CAPS_FILE',str(path))
 limits,changed=flow.server_caps();assert limits['max_credits']==500000 and changed!=old
 for bad in(True,100000001,0,1.5,float('inf')):
  document['limits']['max_credits']=bad;path.write_text(json.dumps(document))
  with pytest.raises(ValueError):flow.server_caps()


def dispatch_case():
 runtime={'runtime_image_digest':'sha256:'+'a'*64,'executor_digest':'b'*64,'engine_digest':'c'*64}
 dispatch={'value':{'device':0,'executor_digest':'b'*64,'engine_digest':'c'*64,'max_steps':2,'max_wall_seconds':600,'max_output_bytes':1024**3,'max_snapshot_bytes':1024**2},'image':{'image_digest':runtime['runtime_image_digest']}}
 matrix={'full_training_input_snapshot_bytes':10,'comparisons':[{'native_config':{'physical_device':0,'steps':2,'max_wall_seconds':600,'max_output_bytes':1024**3}}]}
 return dispatch,matrix,runtime

@pytest.mark.parametrize('field,value',[('steps',3),('physical_device',4),('max_wall_seconds',601),('max_output_bytes',1024**3+1)])
def test_dispatcher_never_admits_recipe_larger_than_engineering_profile(field,value):
 dispatch,matrix,runtime=dispatch_case();assert flow.validate_dispatch(dispatch,matrix,runtime,0)
 matrix['comparisons'][0]['native_config'][field]=value
 with pytest.raises(HTTPException):flow.validate_dispatch(dispatch,matrix,runtime,0)


def test_source_runtime_or_complete_snapshot_mismatch_blocks_dispatch():
 dispatch,matrix,runtime=dispatch_case()
 for corrupted,field,value in [(runtime,'engine_digest','e'*64),(matrix,'full_training_input_snapshot_bytes',1024**2+1)]:
  old=corrupted[field];corrupted[field]=value
  with pytest.raises(HTTPException):flow.validate_dispatch(dispatch,matrix,runtime,0)
  corrupted[field]=old


def test_planning_preflight_reads_only_selected_installed_route(monkeypatch):
 from . import model_preparation
 calls=[]
 monkeypatch.setattr(model_preparation,'resolve',lambda *args:(calls.append(args)or({'physical_device':0},'d'*64)))
 assert production.planning_preflight('connection',{'id':'synthetic'},'text-qwen35-9b')['inventory_sha256']=='d'*64
 assert len(calls)==1
 assert production.planning_preflight(None,{},'text-qwen38-27b-64k-bf16')is None
 assert len(calls)==1
 monkeypatch.setattr(model_preparation,'resolve',lambda *args:(_ for _ in()).throw(ValueError('changed')))
 with pytest.raises(ValueError):production.planning_preflight(None,{},'text-qwen35-9b')


@pytest.fixture
def pricing(monkeypatch):
 key=Ed25519PrivateKey.generate();issuer={'schema_version':'ltx-model-lab-economics-authority-v1',
  'public_key':base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode(),
  'provider_ids':['synthetic-issuer'],'methods':['metered_provider_usage_invoice_v1'],'source_digest':economics.source_digest()}
 claims={'schema_version':'ltx-model-lab-actual-pricing-v1','provider_id':'synthetic-issuer','method_id':'metered_provider_usage_invoice_v1',
  'pricing_source_sha256':'a'*64,'valid_from':(now()-timedelta(hours=1)).isoformat(),'expires_at':(now()+timedelta(days=1)).isoformat(),
  'currency':'USD','basis':'authenticated_actual_usage_invoice','usage_export_schema':'ltx-canonical-actual-cost-record-v1'}
 def envelope():return {'algorithm':'Ed25519','claims':deepcopy(claims),'signature':base64.b64encode(key.sign(packed(claims))).decode()}
 monkeypatch.setenv('TULSHE_MODEL_LAB_ECONOMICS_AUTHORITY_FILE','synthetic-private')
 monkeypatch.setattr(economics.core,'_private_record',lambda *a,**k:(issuer,'b'*64))
 monkeypatch.setattr(evidence,'_proof',lambda *a:envelope())
 monkeypatch.setattr(evidence,'_imported',lambda *a:{'manifest_digest':'c'*64})
 return claims,{'pricing_record_sha256':'d'*64,'method_id':claims['method_id']}


def test_actual_pricing_requires_separate_issuer_and_never_infers_gpu_time(pricing):
 claims,payload=pricing;verified=economics.validate_pricing(None,{},payload,{})
 assert verified['pricing_source_sha256']=='a'*64 and verified['gpu_usage_inferred_from_wall_time']is False
 assert verified['credits_are_operating_cost']is False

@pytest.mark.parametrize('field,value',[('basis','executor_wall_seconds'),('currency','credits'),('method_id','pipeline_wall_v1'),('expires_at','2020-01-01T00:00:00+00:00')])
def test_pricing_certificate_cannot_promote_estimates_or_expired_sources(pricing,field,value):
 claims,payload=pricing;claims[field]=value
 with pytest.raises(ValueError):economics.validate_pricing(None,{},payload,{})


def test_pair_files_require_reservation_visible_to_another_committed_connection(monkeypatch):
 from contextlib import contextmanager
 from services.model_lab import campaign_pairs as pairs
 class Result:
  def __init__(self,row):self.row=row
  def fetchone(self):return self.row
 class Connection:
  def __init__(self,row):self.row=row
  def execute(self,*args):return Result(self.row)
 observed=[]
 @contextmanager
 def another():
  observed.append(True);yield Connection(None)
 monkeypatch.setattr(pairs,'transaction',another)
 with pytest.raises(ValueError,match='STORAGE_COMMIT_REQUIRED'):
  pairs._committed_storage({'id':'original-run'},'original-output',10,{'original':True})
 assert observed==[True]
 detail={'original':True}
 @contextmanager
 def committed():yield Connection({'bytes':10,'detail':detail,'detail_sha256':flow.digest(detail)})
 monkeypatch.setattr(pairs,'transaction',committed)
 assert pairs._committed_storage({'id':'original-run'},'original-output',10,detail)['bytes']==10
 with pytest.raises(ValueError,match='STORAGE_COMMIT_REQUIRED'):
  pairs._committed_storage({'id':'original-run'},'original-output',11,detail)
