"""CPU-only cold media descriptors, fresh health and per-device readiness fences."""
import copy,json,os,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi import HTTPException
from . import model_preparation as prep,model_preparation_worker as worker,capacity,routing
from . import test_model_preparation as base
from .test_model_preparation import Cursor,PROFILE,SHA,W

MEDIA=('image-flux-klein','song-acestep15','video-kandinsky6-lite','video-kandinsky-native720')

class ColdMediaProfiles(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);(self.root/'.data/two-a100').mkdir(parents=True)
  self.settings={flag:'1'for flag in prep.OPTIONAL_FLAGS.values()}
  for key,name in(('TULSHE_IMAGE_TOKEN_FILE','image-runtime.token'),('TULSHE_MEDIA_TOKEN_FILE','media-runtime.token')):
   token=self.root/'.data'/name;token.write_text('unit-private-token-'+'x'*48);token.chmod(0o600);self.settings[key]=str(token)
  self.settings.update(TULSHE_IMAGE_URL='http://127.0.0.1:18101',TULSHE_MUSIC_URL='http://127.0.0.1:18105',TULSHE_VIDEO_URL='http://127.0.0.1:18106')
  self.cells={prep.PROFILES[c][1]:{'assigned_device':prep.DEVICES[c],'id':SHA,'image':'sha256:'+SHA,'fingerprint':SHA}for c in MEDIA};self.cells['image-reference']={'assigned_device':0,'id':'e'*64,'image':'sha256:'+'f'*64,'fingerprint':SHA};self.write_cells()
  from services.workers.media.native import video_hd
  self.hd=video_hd;self.hdcfg={'base_url':'http://127.0.0.1:18115','model_id':video_hd.MODEL,'release_id':video_hd.profile()['release_id'],'checkpoint_digest':video_hd.CHECKPOINT,'runtime_image_digest':'sha256:'+SHA,'adapter_digest':video_hd.source_digest(),'upstream_revision':video_hd.REVISION}
  for p in (patch.object(prep,'ROOT',self.root),patch.object(prep,'operator_settings',side_effect=lambda:self.settings),patch.dict(os.environ,self.settings),patch.object(video_hd,'configuration',return_value=(self.hdcfg,'unit-private-token-'+'x'*48))):
   p.start();self.addCleanup(p.stop)
 def write_cells(self):
  p=self.root/'.data/two-a100/applied.json';p.write_text(json.dumps({'profile':'two-a100','cells':self.cells}));p.chmod(0o600)
 def test_cold_descriptors_use_installed_images_without_any_health_or_generation(self):
  with patch.object(httpx,'Client',side_effect=AssertionError('No health before preparation')):
   for cap in MEDIA:
    value=prep.runtime_profile(cap);self.assertEqual(value['physical_device'],prep.DEVICES[cap]);self.assertEqual(value['pins']['runtime_image_digest'],'sha256:'+SHA)
    self.assertTrue(value['pins']['checkpoint_digest']);self.assertEqual(value['controller_key'],prep.PROFILES[cap][1])
 def test_wrong_placement_and_noncanonical_origins_are_not_preparable(self):
  self.cells['music']['assigned_device']=0;self.write_cells()
  with self.assertRaises(ValueError):prep.runtime_profile('song-acestep15')
  self.settings['TULSHE_IMAGE_URL']='http://127.0.0.1:9999'
  with patch.dict(os.environ,{'TULSHE_IMAGE_URL':self.settings['TULSHE_IMAGE_URL']}),self.assertRaises(ValueError):prep.runtime_profile('image-flux-klein')
 def test_optional_unsupported_flags_do_not_expand_original_inventory(self):
  self.settings={prep.OPTIONAL_FLAGS[prep.LONG_CAPABILITY]:'1','TULSHE_VIDEO_HD_1080_ENABLED':'1','TULSHE_MUSIC120_ENABLED':'1','TULSHE_LTX_ENABLED':'1'}
  self.assertEqual(prep.configured_profiles(),prep.BASE_PROFILES|{prep.LONG_CAPABILITY})
 def test_fresh_readiness_is_GET_only_and_rejects_wrong_model_or_image(self):
  for cap in MEDIA:
   profile=prep.runtime_profile(cap);calls=[]
   health={'ready':True,'qualified':False,'capability_id':cap,**profile['pins']}
   if cap=='video-kandinsky-native720':health.update(self.hd.geometry(cap),resident_model_loads=0,max_duration_seconds=5,max_execution_seconds=900,resource_pool_id='gpu-media')
   def response(request):calls.append(request.method);return httpx.Response(200,json=health)
   transport=httpx.MockTransport(response)
   self.assertTrue(prep.live(profile,transport=transport));self.assertEqual(calls,['GET'])
   health['runtime_image_digest']='sha256:'+'b'*64
   self.assertFalse(prep.live(profile,transport=transport))
 def test_withdrawn_flag_blocks_existing_descriptor_before_live_probe(self):
  profile=prep.runtime_profile('song-acestep15');self.settings['TULSHE_MUSIC_ENABLED']='0'
  with patch.object(httpx,'Client',side_effect=AssertionError('No withdrawn health')):self.assertFalse(prep.live(profile))
 def test_video_entitlement_is_checked_before_operator_or_hardware(self):
  with patch.object(prep,'enabled',return_value=True),patch.object(prep,'runtime_profile',side_effect=AssertionError('No profile read')):
   with self.assertRaises(HTTPException)as raised:prep.resolve(None,{'plan':'free'},'video-kandinsky-native720')
  self.assertEqual(raised.exception.status_code,403)
 def test_quote_accepts_public_checkpoint_revision_and_rejects_stale_revision(self):
  for ident in MEDIA:
   profile=prep.runtime_profile(ident);cap={'id':ident,'available':True,**prep.public_pins(profile['pins'])}
   self.assertNotIn('upstream_revision',cap)
   with patch.object(prep,'enabled',return_value=True),patch.object(prep,'resolve',return_value=(profile,SHA)),patch.object(prep,'live',return_value=True):
    prep.assert_live_for_quote(None,W,cap)
    cap['checkpoint_revision']='stale-revision'
    with self.assertRaises(HTTPException)as raised:prep.assert_live_for_quote(None,W,cap)
    self.assertEqual(raised.exception.status_code,503)
 def test_cold_catalog_fills_only_matching_pins_and_rebuilds_preview(self):
  profile=prep.runtime_profile('image-flux-klein');cap={'id':'image-flux-klein','mode':'image','available':False,'readiness':'blocked','unavailable_code':'route_unavailable','checkpoint_digest':None,'runtime_image_digest':None}
  with patch.object(prep,'enabled',return_value=True),patch.object(prep,'resolve',return_value=(profile,SHA)),patch.object(routing,'preview',return_value={'fresh':True})as preview:
   result=prep.decorate(None,W,{'capabilities':[cap],'routing':{'stale':True}})
  cold=result['capabilities'][0];self.assertFalse(cold['available']);self.assertEqual(cold['readiness'],'blocked');self.assertEqual(cold['checkpoint_digest'],profile['pins']['checkpoint_digest']);self.assertTrue(cold['preparation']['available']);self.assertEqual(result['routing'],{'fresh':True});preview.assert_called_once_with(result['capabilities'])
  cap['runtime_image_digest']='sha256:'+'b'*64
  with patch.object(prep,'enabled',return_value=True),patch.object(prep,'resolve',return_value=(profile,SHA)):
   self.assertNotIn('preparation',prep.decorate(None,W,{'capabilities':[cap]})['capabilities'][0])

class ColdImageReferenceProfiles(ColdMediaProfiles):
 def test_reference_preparation_uses_dedicated_reference_cell_and_freezes_reference_identity(self):
  from services.workers.image import reference,registry
  value=prep.runtime_profile(reference.CAPABILITY);base=prep.runtime_profile('image-flux-klein')
  self.assertEqual(value['profile_id'],'flux-klein-reference-v1')
  self.assertEqual(value['controller_key'],'image-reference');self.assertEqual(value['physical_device'],0)
  self.assertEqual(value['pins']['runtime_image_digest'],self.cells['image-reference']['image'])
  self.assertNotEqual(value['pins']['runtime_image_digest'],base['pins']['runtime_image_digest'])
  self.assertEqual(value['pins']['release_id'],reference.RELEASE)
  self.assertEqual(value['pins']['conditioning_adapter_digest'],reference.source_digest())
  health={'ready':True,'qualified':False,'capability_id':'image-flux-klein',**base['pins'],'runtime_image_digest':value['pins']['runtime_image_digest']}
  health['reference_edit_profile']=reference.profile(health)
  calls=[]
  def response(request):calls.append(request.method);return httpx.Response(200,json=health)
  transport=httpx.MockTransport(response)
  self.assertTrue(prep.live(value,transport=transport));self.assertEqual(calls,['GET'])
  del health['reference_edit_profile']
  self.assertFalse(prep.live(value,transport=transport))
  health['reference_edit_profile']={**reference.profile(health),'conditioning_adapter_digest':'b'*64}
  self.assertFalse(prep.live(value,transport=transport))
 def test_new_migration_adds_only_the_image_reference_capability_on_gpu0(self):
  import re
  source=(Path(prep.__file__).parent/'migrations/048_model_preparations_image_reference.sql').read_text()
  statements=' '.join(line for line in source.splitlines()if not line.startswith('--'))
  self.assertEqual(set(re.findall("'([^']+)'",statements)),set(prep.PROFILES))
  self.assertIn("'image-flux-klein','image-flux-klein-edit') AND physical_device=0",statements)
  self.assertNotRegex(statements,r'(?i)\b(?:INSERT|DELETE|UPDATE|CREATE|TRUNCATE)\b')

class MediaDeviceFences(unittest.TestCase):
 setUp=base.Cases.setUp;tearDown=base.Cases.tearDown;accept=base.Cases.accept;consumer=base.Cases.consumer
 def media(self):
  profile=copy.deepcopy(PROFILE);profile.update(profile_id='acestep15-song-v1',capability_id='song-acestep15',controller_key='music',physical_device=4,route='native-acestep-music');prep.resolve.return_value=(profile,SHA);return profile
 def test_gpu4_receipt_intent_and_protection_never_use_gpu0(self):
  profile=self.media();self.accept(body={'capability_id':'song-acestep15'});self.assertEqual(self.db.rows[0]['physical_device'],4)
  self.db.protect={'profile_id':'different-gpu0-profile','protected_until':prep.now()+__import__('datetime').timedelta(seconds=30)}
  obj,events,live,stack,patches=self.consumer()
  with stack:
   for p in patches:stack.enter_context(p)
   self.assertTrue(obj.locked_once())
  self.assertEqual(self.db.rows[0]['activation_intent']['physical_device'],4);self.assertEqual(self.db.rows[0]['state'],'ready');self.assertEqual(self.db.protects[4]['profile_id'],profile['profile_id']);self.assertEqual(self.db.protect['profile_id'],'different-gpu0-profile')
 def test_gpu4_reverse_profile_grace_consumes_no_activation_intent(self):
  self.media();self.accept(body={'capability_id':'song-acestep15'});self.db.protects[4]={'profile_id':'video720','protected_until':prep.now()+__import__('datetime').timedelta(seconds=30)}
  obj,events,live,stack,patches=self.consumer()
  with stack:
   for p in patches:stack.enter_context(p)
   self.assertFalse(obj.locked_once())
  self.assertIsNone(self.db.rows[0]['activation_token']);self.assertFalse(any(type(e)is tuple for e in events))
 def test_allowed_create_enum_remains_closed(self):
  for cap in MEDIA:self.assertEqual(prep.PreparationCreate(capability_id=cap).capability_id,cap)
  for cap in('video-kandinsky-native1080-crop','song-acestep15-120','image-z-turbo','video-ltx'):
   with self.assertRaises(Exception):prep.PreparationCreate(capability_id=cap)

class SelectedDeviceBusy(unittest.TestCase):
 def test_other_device_work_does_not_block_but_selected_lease_training_or_fault_does(self):
  class Conn:
   lease=False;training=False
   def execute(self,q,p=()):
    if q.startswith('SELECT payload FROM jobs'):return Cursor([{'payload':{'route':'native-vllm-text'}}])
    if q.startswith('SELECT p.route,j.payload FROM runtime_purges'):return Cursor()
    if q.startswith('SELECT 1 FROM execution_leases'):return Cursor([{'busy':True}]if self.lease and p==(4,)else[])
    if q.startswith('SELECT 1 FROM admin_actions'):return Cursor()
    if q.startswith('SELECT 1 FROM native_training_actions'):return Cursor([{'busy':True}]if self.training and p==(4,)else[])
    raise AssertionError(q)
  conn=Conn()
  with patch.object(capacity,'device_unavailable',return_value=False):
   self.assertFalse(worker.busy(conn,4));self.assertTrue(worker.busy(conn,0));conn.lease=True;self.assertTrue(worker.busy(conn,4));conn.lease=False;conn.training=True;self.assertTrue(worker.busy(conn,4));conn.training=False
  with patch.object(capacity,'device_unavailable',side_effect=lambda device:device==4):self.assertTrue(worker.busy(conn,4))

class PendingRuntimePurges(unittest.TestCase):
 class Conn:
  def __init__(self,rows):self.rows=rows;self.queries=[]
  def execute(self,q,p=()):
   self.queries.append(q)
   if q.startswith('SELECT payload FROM jobs'):return Cursor()
   if q.startswith('SELECT p.route,j.payload FROM runtime_purges'):return Cursor([r for r in self.rows if r.get('state','pending')=='pending'])
   if q.startswith(('SELECT 1 FROM execution_leases','SELECT 1 FROM admin_actions','SELECT 1 FROM native_training_actions')):return Cursor()
   raise AssertionError(q)
 def profile(self,capability):
  name,key,route=prep.PROFILES[capability]
  return {'profile_id':name,'capability_id':capability,'controller_key':key,'physical_device':prep.DEVICES[capability],'route':route,
   'pins':{'model_id':'synthetic-'+key,'release_id':'synthetic-v1','checkpoint_digest':SHA,'runtime_image_digest':'sha256:'+SHA,'upstream_revision':'synthetic-revision'}}
 def pending(self,capability):
  profile=self.profile(capability)
  return {'route':profile['route'],'payload':{'route':profile['route'],'capability_id':capability,**prep.public_pins(profile['pins'])},'state':'pending','job_state':'completed'}
 def test_completed_pending_image_and_video_block_only_their_physical_device(self):
  for cap,device,other in (('image-flux-klein',0,4),('video-kandinsky-native720',4,0)):
   conn=self.Conn([self.pending(cap)])
   with patch.object(capacity,'device_unavailable',return_value=False):
    self.assertTrue(worker.busy(conn,device));self.assertFalse(worker.busy(conn,other))
   query=next(q for q in conn.queries if q.startswith('SELECT p.route,j.payload'))
   self.assertIn("p.state='pending'",query);self.assertNotIn('j.state',query)
 def test_only_acknowledged_deletion_releases_switch_without_guard_writes(self):
  row=self.pending('image-flux-klein');conn=self.Conn([row]);original=copy.deepcopy(row)
  self.assertTrue(worker.runtime_purge_busy(conn,0));self.assertEqual(row,original)
  row['state']='done';self.assertFalse(worker.runtime_purge_busy(conn,0))
  self.assertTrue(all(q.startswith('SELECT ')for q in conn.queries))
 def test_exact_pinned_original_endpoint_can_be_restored_but_stale_or_missing_pins_cannot(self):
  for cap in ('image-flux-klein','video-kandinsky-native720'):
   profile=self.profile(cap);row=self.pending(cap);device=profile['physical_device']
   self.assertFalse(worker.runtime_purge_busy(self.Conn([row]),device,profile))
   for key in ('capability_id',*prep.public_pins(profile['pins'])):
    changed=copy.deepcopy(row);changed['payload'][key]='different'
    self.assertTrue(worker.runtime_purge_busy(self.Conn([changed]),device,profile),key)
    del changed['payload'][key]
    self.assertTrue(worker.runtime_purge_busy(self.Conn([changed]),device,profile),key)
 def test_other_pending_peer_still_blocks_exact_endpoint_recovery(self):
  profile=self.profile('video-kandinsky-native720')
  self.assertTrue(worker.runtime_purge_busy(self.Conn([self.pending('video-kandinsky-native720'),self.pending('song-acestep15')]),4,profile))
 def test_unknown_or_inconsistent_pending_native_envelopes_fail_closed(self):
  for row in ({'route':'native-unknown','payload':{'route':'native-unknown'}},{'route':'native-diffusers-image','payload':{}},{'route':'native-diffusers-image','payload':None}):
   self.assertTrue(worker.runtime_purge_busy(self.Conn([row]),0))
 def test_pending_scan_is_bounded_and_cpu_or_provider_cleanup_does_not_block_gpu(self):
  rows=[{'route':'trained-smollm-cpu','payload':{'route':'trained-smollm-cpu'}},{'route':'live-provider-test','payload':{'route':'live-provider-test'}}]
  self.assertFalse(worker.runtime_purge_busy(self.Conn(rows),0))
  self.assertTrue(worker.runtime_purge_busy(self.Conn(rows[:1]*10001),0))

class PurgeHandoffRace(unittest.TestCase):
 setUp=base.Cases.setUp;tearDown=base.Cases.tearDown;accept=base.Cases.accept;consumer=base.Cases.consumer
 def test_purge_committed_before_authoritative_idle_blocks_handoff_without_intent(self):
  self.accept();obj,events,live,stack,patches=self.consumer()
  with stack:
   for p in patches:stack.enter_context(p)
   stack.enter_context(patch.object(worker,'runtime_purge_busy',return_value=True))
   self.assertFalse(obj.locked_once())
  self.assertIn('authoritative-idle',events);self.assertEqual(self.db.rows[0]['state'],'queued');self.assertIsNone(self.db.rows[0]['activation_token']);self.assertFalse(any(type(e)is tuple for e in events))

class DevelopmentPreparationRate(unittest.TestCase):
 def test_default_is_eight_and_only_matched_development_values_can_raise_it(self):
  with patch.object(prep.config,'PROFILE','cpu-dev'),patch.object(prep,'operator_settings',return_value={}):
   with patch.dict(os.environ,{},clear=True):self.assertEqual(prep.requests_per_hour(),8)
  for value in ('8','9','32','64'):
   with patch.object(prep.config,'PROFILE','cpu-dev'),patch.object(prep,'operator_settings',return_value={prep.RATE_KEY:value}),patch.dict(os.environ,{prep.RATE_KEY:value}):
    self.assertEqual(prep.requests_per_hour(),int(value))
 def test_invalid_or_mismatched_development_policy_refuses(self):
  for loaded,current in [('7','7'),('65','65'),('0','0'),('08','08'),('8.0','8.0'),(' 64',' 64'),('',''),('64','8'),('8','64')]:
   with patch.object(prep.config,'PROFILE','cpu-dev'),patch.object(prep,'operator_settings',return_value={prep.RATE_KEY:current}),patch.dict(os.environ,{prep.RATE_KEY:loaded}):
    with self.assertRaises(HTTPException)as raised:prep.requests_per_hour()
    self.assertEqual(raised.exception.status_code,503);self.assertEqual(raised.exception.detail['code'],'model_preparation_policy_unavailable')
  with patch.object(prep.config,'PROFILE','cpu-dev'),patch.object(prep,'operator_settings',side_effect=ValueError('Private input unavailable')):
   with self.assertRaises(HTTPException):prep.requests_per_hour()
 def test_production_keeps_eight_without_reading_or_trusting_override(self):
  for profile in ('production','staging','unknown'):
   with patch.object(prep.config,'PROFILE',profile),patch.object(prep,'operator_settings',side_effect=AssertionError('No development override read')),patch.dict(os.environ,{prep.RATE_KEY:'64'}):
    self.assertEqual(prep.requests_per_hour(),8)
 def test_rate_change_alters_operator_binding(self):
  settings={}
  with patch.object(prep,'operator_settings',side_effect=lambda:settings):
   original=prep.operator_binding();settings[prep.RATE_KEY]='64';self.assertNotEqual(prep.operator_binding(),original)

class DevelopmentPreparationRateAdmission(unittest.TestCase):
 setUp=base.Cases.setUp;tearDown=base.Cases.tearDown;accept=base.Cases.accept
 def fill(self,count):
  for n in range(count):self.accept(key='unit-rate-original-'+str(n).zfill(4));self.db.rows[-1]['state']='failed'
 def test_default_eight_blocks_ninth_and_matched_development_64_allows_it(self):
  self.fill(8)
  with patch.object(prep.config,'PROFILE','cpu-dev'):
   with self.assertRaises(HTTPException)as raised:self.accept(key='unit-rate-new-original-0009')
   self.assertEqual(raised.exception.status_code,429)
   with patch.object(prep,'operator_settings',return_value={prep.RATE_KEY:'64'}),patch.dict(os.environ,{prep.RATE_KEY:'64'}):
    out=self.accept(key='unit-rate-new-original-0009')
  self.assertEqual(out['state'],'queued');self.assertEqual(len(self.db.rows),9);self.assertEqual(out['generation_calls'],out['credits_reserved']);self.assertEqual(out['credits_reserved'],0)
 def test_invalid_new_policy_never_consumes_receipt_and_original_retry_recovers(self):
  first=self.accept()
  with patch.object(prep.config,'PROFILE','cpu-dev'),patch.object(prep,'operator_settings',return_value={prep.RATE_KEY:'64'}),patch.dict(os.environ,{prep.RATE_KEY:'8'}):
   self.assertEqual(self.accept()['id'],first['id'])
   self.db.rows[0]['state']='failed'
   with self.assertRaises(HTTPException)as raised:self.accept(key='unit-rate-new-original-0002')
   self.assertEqual(raised.exception.status_code,503)
  self.assertEqual(len(self.db.rows),1)

if __name__=='__main__':unittest.main()
