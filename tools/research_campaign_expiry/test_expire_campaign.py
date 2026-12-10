"""Synthetic tempdir tests only: never freezes/deletes the real QA campaign."""
import hashlib,importlib.util,io,json,os,tempfile,unittest
from contextlib import redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('expiry_candidate',Path(__file__).with_name('expire_campaign.py'));e=importlib.util.module_from_spec(spec);spec.loader.exec_module(e)

class ExpiryTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.base=Path(self.temp.name);self.base.chmod(0o700);self.root=self.base/'campaign';self.root.mkdir(mode=0o700);self.control=self.base/'control';self.control.mkdir(mode=0o700);self.proc=self.base/'fake-proc';self.proc.mkdir();self.mounts=self.base/'mountinfo';self.mounts.write_text('')
  (self.root/'a.txt').write_text('owned source');(self.root/'nested').mkdir();(self.root/'nested/b.txt').write_text('owned derivative')
  retrieved=e.instant()-timedelta(hours=1);expires=retrieved+timedelta(days=7)
  capture={'earliest_expires_at':expires.isoformat(),'profile_approval_expires_at':(expires+timedelta(days=30)).isoformat(),'pages':[{'status':'captured','expires_at':expires.isoformat()}],'reference_sources':[{'expires_at':expires.isoformat(),'retrieved_at':retrieved.isoformat(),'retention_days':7,'capture_receipt':{'expires_at':expires.isoformat()}}]}
  self.capture=self.root/'reference-capture.json';self.capture.write_text(json.dumps(capture));self.capture.chmod(0o600)
  self.guard=self.control/'main-runtime.json';self.guard.write_text('{"data_root":"/outside/live-models"}');self.guard.chmod(0o600);self.preserved=self.control/'sanitized-summary.json';self.preserved.write_text('{"contains_raw_sources":false}');self.preserved.chmod(0o600)
  handoff={'schema_version':e.VERSION,'campaign_root_sha256':hashlib.sha256(os.fsencode(self.root)).hexdigest(),'closed_at':(e.instant()-timedelta(minutes=1)).isoformat(),'known_owned_resources_closed':True,'all_agents_finished':True,'exclusive_writer_handoff':True,'main_runtime_points_into_campaign':False,'models_and_runtime_configs_outside_campaign':True,'sanitized_evidence_and_code_preserved':True,'known_processes':[]}
  self.handoff=self.control/'handoff.json';self.handoff.write_text(json.dumps(handoff));self.handoff.chmod(0o600);self.manifest=self.control/'manifest.json';self.source=e.self_hash();self.expires=expires
 def tearDown(self):self.temp.cleanup()
 def freeze(self):
  self.plan=e.freeze(self.root,self.manifest,'reference-capture.json',self.handoff,[self.guard],[self.preserved],self.source,proc=self.proc,mountinfo=self.mounts);return self.plan
 def sweep(self,**kwargs):
  return e.sweep(self.manifest,self.plan['manifest_sha256'],self.source,self.control,proc=self.proc,mountinfo=self.mounts,**kwargs)
 def due(self):return e.utc(self.plan['due_at'])+timedelta(seconds=1)
 def test_deadline_is_minimum_actual_policy_expiry_with_floor_second_buffer(self):
  plan=self.freeze();self.assertEqual(e.utc(plan['expires_at']),self.expires);self.assertEqual(e.utc(plan['due_at']),(self.expires-timedelta(hours=1)).replace(microsecond=0))
 def test_earliest_source_policy_wins_over_later_outer_or_approval_claim(self):
  value=json.loads(self.capture.read_text());value['earliest_expires_at']=(self.expires+timedelta(days=1)).isoformat();self.assertEqual(e.capture_deadline(value),self.expires)
 def test_dry_run_and_not_due_create_nothing_inside_campaign(self):
  self.freeze();before=e.scan(self.root);self.assertEqual(self.sweep(now=self.due())['status'],'dry_run');self.assertEqual(self.sweep(execute=True,now=e.utc(self.plan['due_at'])-timedelta(seconds=1))['status'],'not_due');self.assertEqual(e.scan(self.root),before);self.assertFalse(list(self.control.glob('*.journal.json')))
 def test_due_deletes_only_frozen_campaign_and_preserves_external_controls(self):
  self.freeze();result=self.sweep(execute=True,now=self.due());self.assertEqual(result['status'],'deleted',result);self.assertEqual(result['deleted_entries'],3);self.assertFalse(self.root.exists());self.assertTrue(self.manifest.exists() and self.guard.exists() and self.preserved.exists());self.assertEqual(self.sweep(execute=True,now=self.due())['status'],'already_absent')
 def test_symlink_is_unlinked_without_touching_its_outside_target(self):
  outside=self.base/'outside.txt';outside.write_text('must survive');(self.root/'owned-link').symlink_to(outside);self.freeze();result=self.sweep(execute=True,now=self.due());self.assertEqual(result['status'],'deleted',result);self.assertEqual(outside.read_text(),'must survive')
 def test_new_user_file_blocks_every_deletion(self):
  self.freeze();(self.root/'new.txt').write_text('unknown user content');result=self.sweep(execute=True,now=self.due());self.assertEqual(result['status'],'blocked');self.assertEqual(result['deleted_entries'],0);self.assertTrue((self.root/'a.txt').exists() and (self.root/'new.txt').exists())
 def test_changed_file_blocks_every_deletion(self):
  self.freeze();(self.root/'a.txt').write_text('changed user bytes');result=self.sweep(execute=True,now=self.due());self.assertEqual(result['status'],'blocked');self.assertEqual((self.root/'a.txt').read_text(),'changed user bytes')
 def test_root_symlink_replacement_never_escapes(self):
  self.freeze();original=self.base/'saved-original';self.root.rename(original);outside=self.base/'outside';outside.mkdir();(outside/'safe').write_text('safe');self.root.symlink_to(outside,target_is_directory=True);result=self.sweep(execute=True,now=self.due());self.assertEqual(result['status'],'blocked');self.assertEqual((outside/'safe').read_text(),'safe');self.assertTrue((original/'a.txt').exists())
 def test_unexpected_hardlink_prevents_freeze(self):
  os.link(self.root/'a.txt',self.base/'outside-hardlink')
  with self.assertRaises(e.Blocked):self.freeze()
 def test_nested_mount_prevents_freeze(self):
  self.mounts.write_text(f'1 2 0:1 / {self.root}/nested rw - tmpfs none rw\n')
  with self.assertRaises(e.Blocked):self.freeze()
 def test_manifest_tamper_blocks_without_mutation(self):
  self.freeze();self.manifest.write_text(self.manifest.read_text()+' ');result=self.sweep(execute=True,now=self.due());self.assertEqual(result['reason'],'MANIFEST_BINDING_CHANGED');self.assertEqual(result['deleted_entries'],0)
 def test_wrong_source_hash_blocks_without_mutation(self):
  self.freeze();result=e.sweep(self.manifest,self.plan['manifest_sha256'],'0'*64,self.control,execute=True,now=self.due(),proc=self.proc,mountinfo=self.mounts);self.assertEqual(result['reason'],'HELPER_SOURCE_CHANGED');self.assertTrue(self.root.exists())
 def test_external_runtime_pointer_to_campaign_blocks(self):
  self.freeze();self.guard.write_text(json.dumps({'model':str(self.root/'model.json')}));result=self.sweep(execute=True,now=self.due());self.assertEqual(result['reason'],'RUNTIME_CONFIG_POINTS_INTO_CAMPAIGN');self.assertEqual(result['deleted_entries'],0)
 def test_even_unrelated_runtime_guard_changes_require_a_reviewed_new_manifest(self):
  self.freeze();self.guard.write_text('{"data_root":"/outside/another-live-model"}');result=self.sweep(execute=True,now=self.due());self.assertEqual(result['reason'],'RUNTIME_GUARD_CHANGED',result);self.assertEqual(result['deleted_entries'],0)
 def test_missing_preserved_evidence_blocks(self):
  self.freeze();self.preserved.unlink();self.assertEqual(self.sweep(execute=True,now=self.due())['status'],'blocked')
 def fake_process(self,pid,start,*,reference=False):
  path=self.proc/str(pid);path.mkdir();fields=['S']+['0']*18+[str(start)]+['0']*5;(path/'stat').write_text(f'{pid} (synthetic worker) '+' '.join(fields));(path/'fd').mkdir()
  for name in ('cmdline','environ','mountinfo'):(path/name).write_bytes(os.fsencode(self.root/'private-keyring.json')+b' SECRET_NEVER_OUTPUT' if reference and name=='environ' else b'')
  return path
 def test_known_resource_with_same_pid_start_ticks_blocks(self):
  self.fake_process(12345,900);value=json.loads(self.handoff.read_text());value['known_processes']=[{'pid':12345,'uid':os.getuid(),'start_ticks':900}];self.handoff.write_text(json.dumps(value))
  with self.assertRaises(e.Blocked) as found:self.freeze()
  self.assertEqual(found.exception.code,'OWNED_RESOURCE_STILL_RUNNING')
 def test_reused_pid_does_not_control_or_stop_foreign_process(self):
  process=self.fake_process(12345,901);value=json.loads(self.handoff.read_text());value['known_processes']=[{'pid':12345,'uid':os.getuid(),'start_ticks':900}];self.handoff.write_text(json.dumps(value));self.freeze();self.assertTrue(process.exists())
 def test_current_owner_process_reference_blocks_without_secret_output(self):
  self.freeze();self.fake_process(12345,901,reference=True);result=self.sweep(execute=True,now=self.due());self.assertEqual(result['reason'],'CAMPAIGN_IN_USE');self.assertNotIn('SECRET_NEVER_OUTPUT',json.dumps(result));self.assertNotIn(str(self.root),json.dumps(result))
 def test_changed_source_during_rename_is_restored_and_not_deleted(self):
  self.freeze()
  def change(phase,path):
   if phase=='before_rename' and path.name=='a.txt':path.write_text('user replacement')
  result=self.sweep(execute=True,now=self.due(),hook=change);self.assertEqual(result['status'],'mutation_blocked',result);self.assertEqual((self.root/'a.txt').read_text(),'user replacement');self.assertEqual(result['deleted_entries'],0)
 def test_symlink_swap_during_rename_preserves_outside_target(self):
  outside=self.base/'outside.txt';outside.write_text('safe');self.freeze()
  def change(phase,path):
   if phase=='before_rename' and path.name=='a.txt':path.unlink();path.symlink_to(outside)
  result=self.sweep(execute=True,now=self.due(),hook=change);self.assertEqual(result['status'],'mutation_blocked');self.assertTrue((self.root/'a.txt').is_symlink());self.assertEqual(outside.read_text(),'safe')
 def test_atomic_quarantine_never_overwrites_unrecognized_destination(self):
  self.freeze();protected=[]
  def collision(phase,path):
   if phase=='before_rename' and path.name=='a.txt':
    journal=json.loads(next(self.control.glob('*.journal.json')).read_text());target=self.root/journal['quarantine']/journal['pending_move']['slot'];target.write_text('unrecognized');protected.append(target)
  result=self.sweep(execute=True,now=self.due(),hook=collision);self.assertEqual(result['status'],'mutation_blocked');self.assertEqual(protected[0].read_text(),'unrecognized');self.assertEqual((self.root/'a.txt').read_text(),'owned source')
 def test_unknown_file_after_staging_blocks_before_first_unlink(self):
  self.freeze()
  def unknown(phase,path):
   if phase=='before_rename' and path.name=='reference-capture.json':(self.root/'new-user.txt').write_text('unknown')
  result=self.sweep(execute=True,now=self.due(),hook=unknown);self.assertEqual(result['status'],'mutation_blocked',result);self.assertEqual(result['deleted_entries'],0);self.assertEqual((self.root/'new-user.txt').read_text(),'unknown')
 def test_partial_deletion_is_reported_and_next_run_is_fenced(self):
  self.freeze();count=0;changed=[]
  def modify_second(phase,path):
   nonlocal count
   if phase=='before_unlink':
    count+=1
    if count==2:path.write_text('changed quarantined user bytes');changed.append(path)
  result=self.sweep(execute=True,now=self.due(),hook=modify_second);self.assertEqual(result['status'],'partially_deleted',result);self.assertEqual(result['deleted_entries'],1);self.assertEqual(changed[0].read_text(),'changed quarantined user bytes');again=self.sweep(execute=True,now=self.due());self.assertEqual(again['status'],'partially_deleted');self.assertEqual(again['deleted_entries'],1);self.assertTrue(again['outcome_uncertain'])
 def test_source_inside_campaign_cannot_be_scheduled_for_its_own_erasure(self):
  with patch.object(e,'__file__',str(self.root/'helper.py')):
   with self.assertRaises(e.Blocked) as found:self.freeze()
  self.assertEqual(found.exception.code,'CONTROL_MUST_BE_OUTSIDE_CAMPAIGN')
 def test_manifest_requires_private_control_parent(self):
  self.control.chmod(0o755)
  with self.assertRaises(e.Blocked):self.freeze()
 def test_receipt_failure_after_deletion_never_claims_no_mutation(self):
  self.freeze();argv=['expire_campaign.py','sweep','--manifest',str(self.manifest),'--manifest-sha256',self.plan['manifest_sha256'],'--helper-sha256',self.source,'--control',str(self.control),'--execute','--receipt-directory',str(self.base/'missing')];out=io.StringIO()
  with patch.object(e,'instant',return_value=self.due()),patch.object(e,'processes_clear'),patch.object(e,'nested_mounts'),patch.object(e.sys,'argv',argv),redirect_stdout(out):code=e.main()
  result=json.loads(out.getvalue());self.assertEqual(code,2);self.assertEqual(result['status'],'deleted_receipt_unavailable',result);self.assertEqual(result['deleted_entries'],3);self.assertFalse(self.root.exists())

 def test_partial_capture_failed_page_with_no_retained_payload_does_not_invent_expiry(self):
  value=json.loads(self.capture.read_text());value['status']='PARTIAL';value['pages'].append({'status':'failed','error_code':'source_unavailable'});self.capture.write_text(json.dumps(value));self.assertEqual(e.utc(self.freeze()['expires_at']),self.expires)
 def test_failed_page_with_retained_hash_or_capture_without_expiry_blocks(self):
  value=json.loads(self.capture.read_text());value['pages'].append({'status':'failed','passage_sha256':'a'*64})
  with self.assertRaises(e.Blocked):e.capture_deadline(value)
  value['pages']=[{'status':'captured'}]
  with self.assertRaises(e.Blocked):e.capture_deadline(value)
 def test_changed_control_journal_is_not_overwritten(self):
  path=self.control/'journal.json';e.new_json(path,{'owned':True});path.write_text('{"changed_user_file":true}')
  with self.assertRaises(e.Blocked):e.update_json(path,{'replace':True})
  self.assertEqual(path.read_text(),'{"changed_user_file":true}')
 def test_control_parent_replacement_cannot_redirect_journal_write(self):
  path=self.control/'journal.json';e.new_json(path,{'owned':True});original=e.os.replace;calls=[]
  def redirect(source,target,**kwargs):
   moved=self.base/'moved-control';self.control.rename(moved);self.control.mkdir(mode=0o700);(self.control/'journal.json').write_text('unrecognized replacement');calls.append(kwargs);return original(source,target,**kwargs)
  with patch.object(e.os,'replace',side_effect=redirect):e.update_json(path,{'owned_next':True})
  self.assertEqual((self.control/'journal.json').read_text(),'unrecognized replacement');self.assertTrue(calls[0]['src_dir_fd']==calls[0]['dst_dir_fd']);self.assertEqual(json.loads((self.base/'moved-control/journal.json').read_text()),{'owned_next':True})

 def test_invalid_hash_argument_is_not_echoed_as_secret_output(self):
  self.freeze();secret='DO_NOT_ECHO_PRIVATE_TOKEN';result=e.sweep(self.manifest,self.plan['manifest_sha256'],secret,self.control,execute=True,now=self.due(),proc=self.proc,mountinfo=self.mounts);self.assertEqual(result['reason'],'HASH_PIN_REQUIRED');self.assertNotIn(secret,json.dumps(result))

 def test_json_escaped_runtime_path_is_still_detected(self):
  encoded=json.dumps({'model':str(self.root/'model.json')}).replace('/','\\u002f')
  self.assertTrue(e.references(encoded.encode(),self.root))

 def test_unlink_acknowledged_before_fsync_failure_is_counted_as_partial(self):
  self.freeze();original_unlink=e.os.unlink;original_fsync=e.os.fsync;unlinked=False
  def unlink(*args,**kwargs):
   nonlocal unlinked
   result=original_unlink(*args,**kwargs);unlinked=True;return result
  def fsync(fd):
   if unlinked:raise OSError('synthetic durability failure')
   return original_fsync(fd)
  with patch.object(e.os,'unlink',side_effect=unlink),patch.object(e.os,'fsync',side_effect=fsync):result=self.sweep(execute=True,now=self.due())
  self.assertEqual(result['status'],'partially_deleted',result);self.assertEqual(result['deleted_entries'],1);self.assertTrue(result['outcome_uncertain'])

 def test_process_exit_before_initial_owner_stat_is_skipped_without_later_metadata_access(self):
  process=self.fake_process(12345,900);original=Path.stat;calls=[]
  def race(path,*args,**kwargs):
   if path==process:calls.append('initial-owner-stat');raise FileNotFoundError('synthetic exited PID')
   return original(path,*args,**kwargs)
  with patch.object(Path,'stat',race),patch.object(e,'process_identity',side_effect=AssertionError('exited process metadata must not be inspected')):
   e.processes_clear(self.root,{'known_processes':[]},proc=self.proc)
  self.assertEqual(calls,['initial-owner-stat']);self.assertTrue(process.exists())

 def test_exited_enumeration_does_not_skip_later_live_campaign_reference(self):
  gone=self.fake_process(12345,900);self.fake_process(23456,901,reference=True);original=Path.stat
  def race(path,*args,**kwargs):
   if path==gone:raise FileNotFoundError('synthetic exited PID')
   return original(path,*args,**kwargs)
  with patch.object(Path,'stat',race):
   with self.assertRaises(e.Blocked)as found:e.processes_clear(self.root,{'known_processes':[]},proc=self.proc)
  self.assertEqual(found.exception.code,'CAMPAIGN_IN_USE')

 def test_initial_owner_stat_permission_denial_still_blocks(self):
  protected=self.fake_process(12345,900);original=Path.stat
  def denied(path,*args,**kwargs):
   if path==protected:raise PermissionError('synthetic protected PID')
   return original(path,*args,**kwargs)
  with patch.object(Path,'stat',denied):
   with self.assertRaises(e.Blocked)as found:e.processes_clear(self.root,{'known_processes':[]},proc=self.proc)
  self.assertEqual(found.exception.code,'PROCESS_OBSERVATION_UNAVAILABLE')

 def test_exited_enumeration_does_not_hide_later_pid_identity_change(self):
  gone=self.fake_process(12345,900);self.fake_process(23456,901);original=Path.stat
  def race(path,*args,**kwargs):
   if path==gone:raise FileNotFoundError('synthetic exited PID')
   return original(path,*args,**kwargs)
  with patch.object(Path,'stat',race),patch.object(e,'process_identity',side_effect=[(os.getuid(),901),(os.getuid(),902)]):
   with self.assertRaises(e.Blocked)as found:e.processes_clear(self.root,{'known_processes':[]},proc=self.proc)
  self.assertEqual(found.exception.code,'PROCESS_CHANGED_DURING_INSPECTION')

if __name__=='__main__':unittest.main()
