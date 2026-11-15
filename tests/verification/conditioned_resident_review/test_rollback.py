"""Independent failure injection; never talks to Docker or a resident cell."""
import json
from types import SimpleNamespace
import pytest
from infra.gpu import resident_hardening as rh


def test_successful_stop_followed_by_rename_failure_restores_original_cell(monkeypatch):
    name='tulshe-research-tokenizer'
    plan={'cell':name,'target':'tokenizer','gpu':None,'pool_id':'gpu-research','device_lock':None,'network':'tulshe-private-review','mounts':[],'old_container_id':'old-cell','old_fingerprint':'frozen','plan_id':'plan'}
    old={'Id':'old-cell','Name':'/'+name,'Image':'sha256:'+'1'*64,'Config':{'Labels':{}},'State':{'Running':True}}
    state={'running':True};calls=[]
    monkeypatch.setattr(rh,'attest_plan',lambda value:True)
    monkeypatch.setattr(rh,'idle',lambda value:True)
    monkeypatch.setattr(rh,'private_json',lambda path:{'plan_id':'plan','runtime_image_digest':'sha256:'+'2'*64})
    monkeypatch.setattr(rh,'private_write',lambda *args:None)
    monkeypatch.setattr(rh,'inspect',lambda value:{**old,'State':{'Running':state['running']}})
    monkeypatch.setattr(rh,'fingerprint',lambda value:'frozen')
    monkeypatch.setattr(rh,'stop_proxy',lambda value:None)
    monkeypatch.setattr(rh.subprocess,'run',lambda *args,**kwargs:SimpleNamespace(returncode=0))
    def docker(args,**kwargs):
        calls.append(args)
        if args[:2]==['network','inspect']:
            return json.dumps([{'Internal':True,'Labels':{rh.LABEL:name}}])
        if args[0]=='stop':state['running']=False;return ''
        if args[0]=='rename':raise rh.HardeningError('DOCKER_OPERATION_FAILED')
        if args[0]=='start':state['running']=True;return ''
        raise AssertionError('Unexpected mocked Docker command: '+repr(args))
    monkeypatch.setattr(rh,'docker',docker)
    with pytest.raises(rh.HardeningError):rh._apply(plan,maintenance_confirmed=True)
    assert state['running'], 'Original running resident stayed stopped when rename failed after stop; rollback must cover the first mutation.'
    assert any(args[0]=='start' and args[-1]=='old-cell' for args in calls)
