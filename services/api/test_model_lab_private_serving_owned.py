"""Owned SQL scope/registration checks only; no native or model execution.

Run under the nonce-owned PostgreSQL wrapper. The existing approved fixture's
native/source/adapter boundaries are explicitly synthetic; registration and
HTTP/config/manifest/source guards use the real application implementation.
"""
from copy import deepcopy
import pytest
from fastapi import HTTPException
from . import db,model_lab as lab,model_lab_production as production
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary
from .test_model_lab_production_owned import approved,create,private


@pytest.mark.parametrize('approved',[{'agent_scope':'private-serving-v1'}],indirect=True)
def test_server_approved_private_scope_is_frozen_without_model_or_native_admission(approved):
 response=create(approved);assert response.status_code==201,response.text
 value=response.json();cfg=value['config']
 assert cfg['agents']['scope']=='private-serving-v1'
 assert cfg['agents']['digest']==cfg['production']['agent_manifest_digest']==db.digest(lab.role_manifest(required=True,scope='private-serving-v1'))
 assert all(row['skill_file'].startswith('agents/model_lab_private_serving_v1/')for row in cfg['agents']['manifest'])
 assert cfg['policy']['production_eligible']is False and cfg['production']['quality_qualified']is False
 assert value['release_gate']['qualified']is False
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_native_actions').fetchone()['n']==0


def test_registered_legacy_pair_cannot_silently_gain_scope_or_rewrite_old_identity(approved):
 with db.transaction()as conn:before=conn.execute('SELECT * FROM model_lab_production_pairs').fetchall()
 pair=approved['document']['approved_pairs'][0]
 pair.update(agent_scope='private-serving-v1',agent_manifest_digest=db.digest(lab.role_manifest(required=True,scope='private-serving-v1')))
 private(approved['path'],approved['document'])
 with pytest.raises(HTTPException)as error,db.transaction()as conn:
  production.register_approved_pair(conn,pair['id'],workspace_id='workspaceA',operator_id='operator')
 assert error.value.status_code==409 and error.value.detail['code']=='model_lab_production_pair_immutable'
 assert create(approved).status_code==503
 with db.transaction()as conn:
  assert conn.execute('SELECT * FROM model_lab_production_pairs').fetchall()==before
  assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==0


@pytest.mark.parametrize('approved',[{'agent_scope':'private-serving-v1'}],indirect=True)
def test_changed_scoped_manifest_after_admission_blocks_new_authority(approved,monkeypatch):
 response=create(approved);assert response.status_code==201,response.text
 with db.transaction()as conn:
  row=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(response.json()['id'],)).fetchone()
  assert production.authority_readonly(conn,row)is True
 original=lab.role_manifest
 def changed(**kwargs):
  value=deepcopy(original(**kwargs))
  if kwargs.get('scope')=='private-serving-v1':value[0]['skill_sha256']='0'*64
  return value
 monkeypatch.setattr(lab,'role_manifest',changed)
 with db.transaction()as conn:assert production.authority_readonly(conn,row)is False
 assert create(approved,key='new-after-manifest-change').status_code==503
 with db.transaction()as conn:
  assert conn.execute('SELECT config FROM model_lab_experiments WHERE id=%s',(row['id'],)).fetchone()['config']==row['config']
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0


@pytest.mark.parametrize('extra',[{'agent_scope':'private-serving-v1'},{'agent_manifest_digest':'a'*64},{'agents':{'scope':'private-serving-v1'}}])
def test_http_caller_cannot_choose_role_scope_or_manifest(approved,extra):
 assert create(approved,**extra).status_code==422
 with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==0
