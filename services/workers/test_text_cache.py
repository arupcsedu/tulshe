"""Synthetic dedicated-cell signatures, durable fencing and native reset guards."""
import asyncio,copy,json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from .text_adapter import RuntimeConfig,TextAdapter,TextAdapterError
from .text_cache import DedicatedCacheStore,CacheError,PINS,CHECKS,digest,control_code_digest
from .text_cache_runtime import Guard
from .test_text_adapter import config,envelope,chunks

class CacheFixture:
 def setup_cache(self):
  self.hardware_patch=patch('services.workers.text_cache.attest_container',return_value=self.cache_hardware());self.hardware=self.hardware_patch.start()
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.env=patch.dict(os.environ,TULSHE_TEXT_CACHE_ROOT=str(self.root/'cache'));self.env.start();self.store=DedicatedCacheStore();self.raw=vars(config()).copy();self.proof=self.root/'proof.json';self.proof.write_text(json.dumps({'pins':{key:self.raw[key] for key in PINS},'limits':{key:self.raw[key] for key in ['max_input_tokens','max_output_tokens','context_window','concurrency']},'checks':{key:True for key in CHECKS},'control_code_sha256':control_code_digest()}))
  self.service=self.root/'inference';self.control=self.root/'control'
  for path in [self.service,self.control]:path.write_text('synthetic-private-'+path.name+'-token-'*3);path.chmod(0o600)
  self.cfg=self.register('cache-alpha','workspace_alpha','a'*64)
 def cache_hardware(self):return {'State':{'Running':True},'HostConfig':{'DeviceRequests':[{'DeviceIDs':['0'],'Count':0}],'Runtime':'runc','Devices':[],'Privileged':False},'Config':{'Env':[]}}
 def register(self,ident,workspace,container):return self.store.register(self.raw,cell_id=ident,workspace_id=workspace,container_id=container,service_token_file=self.service,control_token_file=self.control,proof_path=self.proof,expires_at=time.time()+600,attest=lambda row:self.cache_hardware())
 def cleanup_cache(self):self.hardware_patch.stop();self.env.stop();self.temp.cleanup()

class CacheStoreTests(CacheFixture,unittest.TestCase):
 def setUp(self):self.setup_cache()
 def tearDown(self):self.cleanup_cache()
 def test_signed_exact_profile_namespace_and_permit_invalidation(self):
  cfg=RuntimeConfig(**self.cfg);permit=self.store.acquire(cfg,'workspace_alpha',time.time()+30);self.assertTrue(permit.valid())
  with self.assertRaises(CacheError):self.store.acquire(cfg,'workspace_beta',time.time()+30)
  other=DedicatedCacheStore(self.store.root);result=other.invalidate('workspace_alpha',event_id='asset:one',reason='asset_deleted');self.assertEqual(result['retired'],1);self.assertFalse(permit.valid());permit.close()
  with self.assertRaises(CacheError):self.store.acquire(cfg,'workspace_alpha',time.time()+30)
  self.assertEqual(other.invalidate('workspace_alpha',event_id='asset:one',reason='asset_deleted'),result)
  with self.assertRaises(CacheError):other.invalidate('workspace_beta',event_id='asset:one',reason='asset_deleted')
 def test_release_global_fence_retires_all_matching_workspaces_only(self):
  self.raw['base_url']='http://runtime.test:8001';beta=self.register('cache-beta','workspace_beta','b'*64)
  self.raw.update(base_url='http://runtime.test:8002',release_id='other-release');self.proof.write_text(json.dumps({'pins':{key:self.raw[key] for key in PINS},'limits':{key:self.raw[key] for key in ['max_input_tokens','max_output_tokens','context_window','concurrency']},'checks':{key:True for key in CHECKS},'control_code_sha256':control_code_digest()}));gamma=self.register('cache-gamma','workspace_gamma','c'*64)
  permit=self.store.acquire(RuntimeConfig(**gamma),'workspace_gamma',time.time()+30);result=self.store.invalidate(release_id=self.cfg['release_id'],event_id='global-release-change',reason='release_changed');self.assertEqual(set(result['cell_ids']),{'cache-alpha','cache-beta'});self.assertTrue(permit.valid());permit.close()
  with self.assertRaises(CacheError):self.store.resolve('workspace_alpha')
  with self.assertRaises(CacheError):self.store.resolve('workspace_beta')
  self.assertEqual(self.store.resolve('workspace_gamma')['id'],'cache-gamma')
 def test_control_schema_preserves_old_three_column_writer_and_migrates_side_index(self):
  with self.store.connection() as db:
   db.execute("INSERT INTO invalidations VALUES('old-process','old-scope',0)");db.execute("ALTER TABLE invalidations ADD COLUMN cell_ids TEXT NOT NULL DEFAULT '[]'");db.execute("UPDATE invalidations SET cell_ids='[\"cache-alpha\"]' WHERE event_id='old-process'")
  other=DedicatedCacheStore(self.store.root)
  with other.connection() as db:
   self.assertEqual(len(list(db.execute('PRAGMA table_info(invalidations)'))),3);self.assertEqual(json.loads(db.execute("SELECT cell_ids FROM invalidation_cells WHERE event_id='old-process'").fetchone()[0]),['cache-alpha']);db.execute("INSERT INTO invalidations VALUES('old-process-after-upgrade','scope-two',0)")
 def test_signature_pin_ttl_scope_and_immutable_cell(self):
  changed=copy.deepcopy(self.cfg);changed['cache_profile']['manifest']['workspace_namespace']='workspace_beta'
  with self.assertRaises(TextAdapterError):RuntimeConfig(**changed)
  for key in ['release_id','template_digest','deployment_cell_id','base_url']:
   changed=copy.deepcopy(self.cfg);changed[key]=('http://runtime.test:1234' if key=='base_url' else 'other') if key!='template_digest' else 'f'*64
   with self.assertRaises(TextAdapterError):RuntimeConfig(**changed)
  with self.assertRaises(CacheError):self.store.invalidate(event_id='unsafe',reason='all')
  with self.assertRaises(Exception):self.register('cache-alpha','workspace_beta','b'*64)
  self.store.invalidate(release_id=self.raw['release_id'],event_id='release:one',reason='release_changed');self.assertEqual(self.store.status()[0]['state'],'retired')
 def test_workspace_only_catalog_and_changed_profile_are_not_rebound(self):
  from . import text_registry
  ready=patch.object(text_registry,'dedicated_ready',return_value=True);ready.start();self.addCleanup(ready.stop)
  self.assertEqual(text_registry.dedicated_capabilities(7,'workspace_beta'),[]);cap=text_registry.dedicated_capabilities(7,'workspace_alpha')[0];self.assertFalse(cap['auto_eligible']);self.assertEqual(cap['deployment_cell_id'],'cache-alpha')
  with self.assertRaises(TextAdapterError):text_registry.dedicated_configuration('workspace_beta',cap['cache_profile_id'])
  with self.assertRaises(TextAdapterError):text_registry.dedicated_configuration('workspace_alpha',cap['cache_profile_id'],cache_profile_digest='f'*64)
  self.store.invalidate('workspace_alpha',event_id='delete',reason='deletion');self.assertEqual(text_registry.dedicated_capabilities(7,'workspace_alpha'),[])
  self.register('cache-new','workspace_alpha','b'*64)
  self.store.invalidate('workspace_alpha',event_id='delete',reason='deletion');self.assertEqual(self.store.resolve('workspace_alpha')['id'],'cache-new')
  with self.assertRaises(TextAdapterError):text_registry.dedicated_configuration('workspace_alpha',cap['cache_profile_id'])

class CacheAdapterTests(CacheFixture,unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):self.setup_cache()
 async def asyncTearDown(self):self.cleanup_cache()
 async def test_dedicated_meter_headers_and_cross_workspace_pretransport_denial(self):
  calls=[]
  def respond(request):calls.append(request);return httpx.Response(200,text=chunks(usage={'prompt_tokens':3,'completion_tokens':2,'total_tokens':5,'prompt_tokens_details':{'cached_tokens':2}}),headers={'content-type':'text/event-stream'})
  async with httpx.AsyncClient(base_url='http://runtime.test',transport=httpx.MockTransport(respond)) as client:
   cfg=RuntimeConfig(**self.cfg);adapter=TextAdapter(cfg,lambda messages:[1,2,3],service_token='privatefixture',http_client=client,cache_store=self.store);request=envelope();request['deployment_cell_id']='cache-alpha';events=[event async for event in adapter.stream(request)];self.assertEqual(events[-2]['data']['cached_tokens'],2);self.assertEqual(calls[0].headers['X-Workspace-ID'],'workspace_alpha');self.assertEqual(calls[0].headers['X-Release-ID'],cfg.release_id)
   request=envelope();request.update(workspace_id='workspace_beta',tenant_cache_namespace='workspace_beta',deployment_cell_id='cache-alpha')
   with self.assertRaises(TextAdapterError):[event async for event in adapter.stream(request)]
   self.assertEqual(len(calls),1)
 async def test_active_stream_is_fenced_without_new_usage_or_completion(self):
  async with httpx.AsyncClient(base_url='http://runtime.test',transport=httpx.MockTransport(lambda request:httpx.Response(200,text=chunks(),headers={'content-type':'text/event-stream'}))) as client:
   adapter=TextAdapter(RuntimeConfig(**self.cfg),lambda messages:[1,2,3],service_token='privatefixture',http_client=client,cache_store=self.store);request=envelope();request['deployment_cell_id']='cache-alpha';events=[]
   with self.assertRaises(TextAdapterError) as caught:
    async for event in adapter.stream(request):
     events.append(event)
     if event['type']=='token':self.store.invalidate('workspace_alpha',event_id='delete-midstream',reason='deletion')
   self.assertEqual(caught.exception.code,'LEASE_LOST');self.assertEqual([event['type'] for event in events],['token']);self.assertEqual(self.store.status()[0]['active_leases'],0)
 async def test_pending_reset_bool_and_destruction_failure_are_honest(self):
  self.store.invalidate('workspace_alpha',event_id='delete',reason='deletion');destroyed=[]
  def reply(request):
   if request.url.path.endswith('status'):return httpx.Response(200,json={'cell_id':'cache-alpha','workspace_namespace':'workspace_alpha','pins_sha256':digest({key:self.raw[key] for key in PINS}),'control_code_sha256':control_code_digest()})
   return httpx.Response(200,json={'reset_verified':False})
  factory=lambda **kw:httpx.AsyncClient(**kw,transport=httpx.MockTransport(reply))
  async def fail(row):raise RuntimeError('synthetic destroy failure')
  result=await self.store.process_pending(limit=1,http_factory=factory,destroy=fail);self.assertFalse(result[0]['destroyed']);self.assertEqual(self.store.status()[0]['purge_state'],'pending')
  async def destroy(row):destroyed.append(row['container_id'])
  await self.store.process_pending(limit=1,http_factory=factory,destroy=destroy);status=self.store.status()[0];self.assertEqual(destroyed,['a'*64]);self.assertEqual(status['purge_verified'],1);self.assertEqual(status['reset_verified'],0);self.assertEqual(status['state'],'retired')

class RuntimeGuardTests(unittest.IsolatedAsyncioTestCase):
 async def test_engine_startup_metadata_reaches_original_lifespan_app(self):
  class Application:pass
  original=Application();guard=Guard(original,{},'inference','control',None)
  for name,value in [('is_single_tokenizer_mode',True),('server_args',object()),('warmup_thread_kwargs',{'public_fixture':True})]:setattr(guard,name,value);self.assertIs(getattr(original,name),value)
  guard.active=2;self.assertEqual(guard.active,2);self.assertFalse(hasattr(original,'active'))
 async def test_auth_namespace_release_full_stream_drain_and_verified_native_bool(self):
  entered=asyncio.Event();release=asyncio.Event();resets=[];verified=False
  async def native_reset():resets.append(1);return verified
  async def app(scope,receive,send):
   entered.set();await release.wait();await send({'type':'http.response.start','status':200,'headers':[]});await send({'type':'http.response.body','body':b'public fixture'})
  cfg=vars(config()).copy();cfg.update(deployment_cell_id='cache-alpha',workspace_namespace='workspace_alpha');guard=Guard(app,cfg,'inference-token','control-token',native_reset)
  async with httpx.AsyncClient(base_url='http://test',transport=httpx.ASGITransport(app=guard)) as client:
   service={'Authorization':'Bearer inference-token','X-Workspace-ID':'workspace_alpha','X-Release-ID':cfg['release_id']};control={'Authorization':'Bearer control-token'}
   self.assertEqual((await client.get('/internal/cache/status',headers=service)).status_code,401)
   self.assertEqual((await client.post('/v1/chat/completions',headers={**service,'X-Workspace-ID':'workspace_beta'})).status_code,403)
   self.assertEqual((await client.post('/v1/chat/completions',headers={**service,'X-Release-ID':'other'})).status_code,409)
   self.assertEqual((await client.post('/reset_prefix_cache',headers=service)).status_code,404)
   pending=asyncio.create_task(client.post('/v1/chat/completions',headers=service));await entered.wait();self.assertEqual((await client.get('/internal/cache/status',headers=control)).json()['active'],1)
   self.assertEqual((await client.post('/internal/cache/reset',headers=control,json={'timeout_seconds':.01})).status_code,409);self.assertFalse(resets)
   release.set();await pending;self.assertEqual((await client.post('/internal/cache/reset',headers=control,json={'timeout_seconds':1})).status_code,503);verified=True
   result=await client.post('/internal/cache/reset',headers=control,json={'timeout_seconds':1});self.assertEqual(result.status_code,200);self.assertTrue(result.json()['reset_verified']);self.assertEqual((await client.post('/v1/chat/completions',headers=service)).status_code,409)

if __name__=='__main__':unittest.main()
