"""Private cell admission is bounded by live ownership, not lifetime ports."""
from unittest.mock import Mock
from .test_private_registry import world,create
from .pipeline import TrainingError
from . import launch_private as launch
import pytest

def prepare(world,monkeypatch,live):
 registry,_,_,_=world;manifest=create(world);cid='d'*64;network=launch.network_name(manifest['release_id'])
 rows=[({'release_id':'synthetic-'+str(i)},{'State':{'Running':running}}) for i,running in enumerate(live)]
 monkeypatch.setattr(launch,'owned_candidates',lambda registry:rows)
 monkeypatch.setattr(launch,'attest_owned',lambda *args,**kwargs:True)
 net={'Name':network,'Id':'network_id','Internal':True,'Labels':{launch.LABEL:manifest['release_id']},'Containers':{}}
 monkeypatch.setattr(launch,'inspect_network',lambda name:net)
 monkeypatch.setattr(launch,'inspect',lambda name:{'Id':cid,'NetworkSettings':{'Networks':{network:{'IPAddress':'10.3.0.2'}}}} if name==cid else None)
 docker=Mock(return_value=cid);monkeypatch.setattr(launch,'docker',docker)
 return registry,manifest,docker

def test_twenty_live_owned_cells_including_pre_warm_candidates_block_before_launch(world,monkeypatch):
 registry,manifest,docker=prepare(world,monkeypatch,[True]*20)
 assert registry.state()['warm']=={} # All twenty can be pre-warm physical cells.
 with registry.locked(),pytest.raises(TrainingError) as exc:launch._start(registry,manifest,registry.root/'model',None)
 assert exc.value.code=='PRIVATE_CELL_CAPACITY_EXHAUSTED';docker.assert_not_called()

def test_retired_lifetime_port_metadata_does_not_exhaust_private_listener_ports(world,monkeypatch):
 registry,manifest,docker=prepare(world,monkeypatch,[False]*25)
 state=registry.state()
 state['warm']={f'private-release-{i:024x}':{'port':18210+i,'container_id':str(i),'workspace_namespace':'old_workspace'} for i in range(20)}
 registry.save(state)
 with registry.locked():started=launch._start(registry,manifest,registry.root/'model',None)
 assert started['port']==18210
 args=docker.call_args.args[0];assert args[0]=='run' and '--publish' not in args and '-p' not in args
 assert args[args.index('--network')+1]==launch.network_name(manifest['release_id'])

def test_nineteen_live_plus_stopped_cells_allows_exactly_the_twentieth(world,monkeypatch):
 registry,manifest,docker=prepare(world,monkeypatch,[True]*19+[False]*50)
 with registry.locked():started=launch._start(registry,manifest,registry.root/'model',18210)
 assert started['port']==18210 and docker.call_count==1

def test_removed_original_network_never_authorizes_same_name_replacement(world,monkeypatch):
 registry,_,_,_=world;manifest=create(world);old_network='e'*64;lookups=[]
 monkeypatch.setattr(launch,'inspect',lambda name:None)
 def network(name):
  lookups.append(name)
  if name==old_network:return None
  return {'Id':'f'*64,'Name':launch.network_name(manifest['release_id']),'Internal':True,'Labels':{launch.LABEL:manifest['release_id']},'Containers':{}}
 monkeypatch.setattr(launch,'inspect_network',network);docker=Mock();monkeypatch.setattr(launch,'docker',docker)
 assert launch.remove_owned(registry,manifest,'d'*64,expected_network_id=old_network) is True
 assert lookups==[old_network];docker.assert_not_called()

def test_network_identity_change_fails_before_any_container_removal(world,monkeypatch):
 registry,_,_,_=world;manifest=create(world);name=launch.network_name(manifest['release_id'])
 monkeypatch.setattr(launch,'inspect',lambda name:{'Id':'d'*64,'NetworkSettings':{'Networks':{launch.network_name(manifest['release_id']):{'NetworkID':'e'*64}}}})
 monkeypatch.setattr(launch,'attest_owned',lambda *args,**kwargs:True);docker=Mock();monkeypatch.setattr(launch,'docker',docker)
 with pytest.raises(TrainingError) as exc:launch.remove_owned(registry,manifest,'d'*64,expected_network_id='f'*64)
 assert exc.value.code=='PRIVATE_NETWORK_CHANGED';docker.assert_not_called()
