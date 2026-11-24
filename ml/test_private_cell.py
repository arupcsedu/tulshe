"""Namespace policy and encrypted-response tests without any model inference."""
import json,os,subprocess
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from .private_registry import signed
from .pipeline import packed,TrainingError
from .serve_private import Cell
from . import launch_private

@pytest.fixture
def cell(tmp_path):
 c=Cell.__new__(Cell);c.namespace='one';c.release_id='private-release-'+'b'*24;c.checkpoint='a'*64
 c.response_key=os.urandom(32);c.policy_dir=tmp_path;key=Ed25519PrivateKey.generate();c.public=key.public_key()
 value={'release_id':c.release_id,'workspace_namespace':'one','checkpoint_digest':c.checkpoint,'allowed':True,'expires_at':(datetime.now(timezone.utc)+timedelta(seconds=30)).isoformat()}
 (tmp_path/'policy.json').write_bytes(packed(signed(key,value)))
 return c,key,value

def test_encrypted_receipt_cannot_cross_namespace_release_or_request(cell):
 c,_,_=cell;cipher=c.seal({'text':'original CC0 fixture response'},'job_one')
 assert 'fixture' not in cipher and c.opened(cipher,'job_one')['text'].startswith('original')
 with pytest.raises(InvalidTag):c.opened(cipher,'job_two')
 c.namespace='two'
 with pytest.raises(InvalidTag):c.opened(cipher,'job_one')
 c.namespace='one';c.release_id='private-release-'+'c'*24
 with pytest.raises(InvalidTag):c.opened(cipher,'job_one')

@pytest.mark.parametrize('change',[{'allowed':False},{'workspace_namespace':'two'},{'release_id':'other'},{'checkpoint_digest':'wrong'},{'expires_at':'2000-01-01T00:00:00+00:00'},{'expires_at':'2099-01-01T00:00:00'}])
def test_signed_policy_still_requires_current_exact_namespace_pins_and_expiry(cell,change):
 c,key,value=cell;assert c.policy_check()['allowed'] is True
 (c.policy_dir/'policy.json').write_bytes(packed(signed(key,{**value,**change})))
 with pytest.raises(ValueError):c.policy_check()

def test_policy_signature_tampering_fails_closed(cell):
 c,_,_=cell;path=c.policy_dir/'policy.json';value=json.loads(path.read_text());value['manifest']['workspace_namespace']='two';path.write_text(json.dumps(value))
 with pytest.raises(Exception):c.policy_check()

def test_foreign_purge_never_reaches_shared_attempt_store(cell,monkeypatch):
 c,_,_=cell;purge=Mock();monkeypatch.setattr('ml.serve_pretrained.Cell.purge',purge)
 with pytest.raises(ValueError):c.purge('job','two')
 purge.assert_not_called()

def test_container_absence_is_distinct_from_daemon_or_authorization_failure(monkeypatch):
 monkeypatch.setattr(subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=1,stderr='error: no such container: owned'))
 assert launch_private.inspect('owned') is None
 monkeypatch.setattr(subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=1,stderr='permission denied contacting daemon'))
 with pytest.raises(TrainingError) as exc:launch_private.inspect('owned')
 assert exc.value.code=='PRIVATE_CELL_INSPECTION_FAILED'

def test_source_image_is_readable_by_nonroot_even_under_private_host_umask(tmp_path,monkeypatch):
 from pathlib import Path
 import shutil
 from .private_registry import CODE,code_digest
 source=tmp_path/'closed-code';source.mkdir()
 for name in CODE:shutil.copyfile(Path(__file__).with_name(name),source/name)
 expected=code_digest(source);image='sha256:'+'c'*64
 def docker(args,timeout=30):
  if args[0]=='build':
   context=Path(args[-1]);directory=context/'ml'
   assert directory.stat().st_mode&0o777==0o755
   assert all((directory/name).stat().st_mode&0o777==0o644 for name in CODE)
   Path(args[args.index('--iidfile')+1]).write_text(image);return ''
  return json.dumps([{'Config':{'Labels':{'com.tulshe.private-code':expected}}}])
 monkeypatch.setattr(launch_private,'docker',docker)
 previous=os.umask(0o077)
 try:assert launch_private.build_image(source,expected)==image
 finally:os.umask(previous)

@pytest.mark.parametrize('current',[False,True])
def test_source_image_copies_the_exact_verified_legacy_or_current_format(tmp_path,monkeypatch,current):
 from .private_registry import code_digest
 from .serving_http import PRIVATE_SOURCES,LEGACY_PRIVATE_SOURCES
 source=tmp_path/'source';source.mkdir();names=PRIVATE_SOURCES if current else LEGACY_PRIVATE_SOURCES
 for name in names:(source/name).write_text('frozen '+name)
 expected=code_digest(source);image='sha256:'+'d'*64
 def docker(args,timeout=30):
  if args[0]=='build':
   context=Path(args[-1]);target=context/'ml'
   assert set(path.name for path in target.iterdir())==set(names)
   assert code_digest(target)==expected
   Path(args[args.index('--iidfile')+1]).write_text(image);return ''
  return json.dumps([{'Config':{'Labels':{'com.tulshe.private-code':expected}}}])
 from pathlib import Path
 monkeypatch.setattr(launch_private,'docker',docker)
 assert launch_private.build_image(source,expected)==image

@pytest.mark.parametrize('message',['Error response from daemon: network absent not found\n','Error: No such network: absent\n'])
def test_network_absence_does_not_mask_daemon_or_authorization_failure(monkeypatch,message):
 monkeypatch.setattr(subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=1,stderr=message))
 assert launch_private.inspect_network('absent') is None
 monkeypatch.setattr(subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=1,stderr='permission denied contacting daemon'))
 with pytest.raises(TrainingError):launch_private.inspect_network('absent')
