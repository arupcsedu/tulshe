"""Fake HTTP + owned tempFS only. No real HTTP, models, GPU or Docker."""
import io, json, os, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import test_gpu_model_manifest as fixture
ROOT=fixture.ROOT
put=fixture.put
sys.path.insert(0,str(ROOT/'tools'))
import gpu_model_manifest as metadata
import gpu_model_download as d

class FakeResponse(io.BytesIO):
    status=200
    def __init__(self,data):
        super().__init__(data);self.headers={'Content-Length':str(len(data))};self.timeouts=[];self.fp=SimpleNamespace(raw=SimpleNamespace(_sock=SimpleNamespace(settimeout=self.timeouts.append)))
    def read1(self,n):return self.read(n)

class FakeOpener:
    def __init__(self,f):self.f=f;self.calls=[];self.file_factory=None;self.access_changes={}
    def open(self,request,timeout):
        self.calls.append(request)
        if '/api/models/' in request.full_url:
            value={'sha':self.f.rev,'private':False,'gated':False,'cardData':{'license':'Apache-2.0'}};value.update(self.access_changes)
            return FakeResponse(json.dumps(value).encode())
        if '/git/commits/' in request.full_url:return FakeResponse(json.dumps({'sha':self.f.rev}).encode())
        return self.file_factory() if self.file_factory else FakeResponse(self.f.data)
    def files(self):return [x for x in self.calls if '/api/models/' not in x.full_url and '/git/commits/' not in x.full_url]

class Download(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ModelMetadata();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.args=SimpleNamespace(**vars(self.f.args));self.args.action='download'
        self.cache=self.f.root/'cache';self.state=self.f.root/'state';self.cache.mkdir(mode=0o700);self.state.mkdir(mode=0o700)
        self.args.cache_root=str(self.cache);self.args.state_root=str(self.state);self.args.deadline_seconds=60
        self.opener=FakeOpener(self.f);self.fake=patch.object(d,'make_opener',return_value=self.opener);self.fake.start();self.addCleanup(self.fake.stop)
    def run_download(self):return d.download(self.args)
    @property
    def model(self):return self.cache/'Public'/self.f.rev
    def test_fresh_download_then_exact_original_manifest(self):
        value=self.run_download();self.assertEqual(value['files_fetched_this_run'],1);self.assertFalse(value['model_loaded'])
        self.assertEqual((self.model/'nested/config.json').read_bytes(),self.f.data)
        self.assertEqual((self.model/'snapshot-manifest.json').read_bytes(),self.f.manifest_path.read_bytes())
        self.assertEqual({x.relative_to(self.model).as_posix() for x in self.model.rglob('*') if x.is_file()},{'nested/config.json','snapshot-manifest.json'})
        self.assertEqual(len(self.opener.files()),1)
    def test_repeat_verifies_existing_without_file_http(self):
        first=self.run_download();self.opener.calls.clear();second=self.run_download()
        self.assertEqual(second['files_fetched_this_run'],0);self.assertEqual(self.opener.files(),[])
        self.assertEqual(first['checkpoint_digest'],second['checkpoint_digest'])
    def test_anonymous_requests_never_use_ambient_hf_or_proxy_credentials(self):
        with patch.dict(os.environ,{'HF_TOKEN':'synthetic-do-not-use','HUGGING_FACE_HUB_TOKEN':'synthetic-do-not-use','HTTPS_PROXY':'https://private.invalid'}):self.run_download()
        for request in self.opener.calls:
            self.assertIsNone(request.get_header('Authorization'));self.assertIsNone(request.get_header('Cookie'));self.assertIsNone(request.get_header('Proxy-authorization'));self.assertIsNone(request.get_header('Range'))
    def test_response_reads_are_at_most_two_mib(self):
        sizes=[]
        class Response(FakeResponse):
            def read(s,n=-1):sizes.append(n);return super().read(n)
        self.opener.file_factory=lambda:Response(self.f.data);self.run_download()
        self.assertTrue(sizes);self.assertTrue(all(0<n<=2*1024*1024 for n in sizes))
    def test_complete_unpublished_partial_after_interrupt_is_verified_without_refetch(self):
        class Response(FakeResponse):
            def read(s,n=-1):
                if s.tell():raise KeyboardInterrupt()
                return super().read(n)
        self.opener.file_factory=lambda:Response(self.f.data)
        with self.assertRaises(KeyboardInterrupt):self.run_download()
        self.assertFalse((self.model/'nested/config.json').exists())
        self.opener.file_factory=None;self.opener.calls.clear();value=self.run_download()
        self.assertEqual(value['files_fetched_this_run'],0);self.assertEqual(self.opener.files(),[]);self.assertEqual((self.model/'nested/config.json').read_bytes(),self.f.data)
    def test_short_partial_is_never_used_as_range_prefix(self):
        class Response(FakeResponse):
            def read(s,n=-1):
                if s.tell():raise OSError('synthetic interruption')
                return super().read(5)
        self.opener.file_factory=lambda:Response(self.f.data)
        with self.assertRaises(OSError):self.run_download()
        self.opener.file_factory=None;self.opener.calls.clear();value=self.run_download()
        self.assertEqual(value['files_fetched_this_run'],1);self.assertEqual(len(self.opener.files()),1);self.assertIsNone(self.opener.files()[0].get_header('Range'))
    def test_wrong_bytes_not_published_then_fresh_retry(self):
        self.opener.file_factory=lambda:FakeResponse(b'x'*len(self.f.data))
        with self.assertRaisesRegex(d.Refused,'PUBLIC_FILE_SHA256'):self.run_download()
        self.assertFalse((self.model/'nested/config.json').exists())
        self.opener.file_factory=None;self.run_download();self.assertEqual((self.model/'nested/config.json').read_bytes(),self.f.data)
    def test_declared_and_actual_byte_bounds(self):
        class Response(FakeResponse):
            def __init__(s,data):super().__init__(data);s.headers={}
        self.opener.file_factory=lambda:Response(self.f.data+b'extra')
        with self.assertRaisesRegex(d.Refused,'DOWNLOAD_SIZE_EXCEEDED'):self.run_download()
        self.assertFalse((self.model/'nested/config.json').exists())
    def test_existing_complete_target_change_refuses_without_overwrite(self):
        self.run_download();target=self.model/'nested/config.json';put(target,b'foreign changed')
        self.opener.calls.clear()
        with self.assertRaisesRegex(d.Refused,'EXISTING_DOWNLOAD_BYTES_CHANGED'):self.run_download()
        self.assertEqual(target.read_bytes(),b'foreign changed');self.assertEqual(self.opener.files(),[])
    def test_existing_nonempty_unowned_cache_refused(self):
        (self.model/'nested').mkdir(parents=True);foreign=self.model/'nested/foreign';put(foreign,b'unchanged')
        with self.assertRaisesRegex(d.Refused,'DOWNLOAD_DIRECTORY_UNOWNED'):self.run_download()
        self.assertEqual(foreign.read_bytes(),b'unchanged');self.assertEqual(self.opener.calls,[])
    def test_model_root_replacement_refused(self):
        self.run_download();held=self.model.with_name('held');self.model.rename(held);self.model.mkdir(mode=0o700)
        self.opener.calls.clear()
        with self.assertRaisesRegex(d.Refused,'MODEL_ROOT_REPLACED'):self.run_download()
        self.assertEqual(self.opener.calls,[]);self.assertEqual((held/'nested/config.json').read_bytes(),self.f.data)
    def test_state_intent_change_refused(self):
        self.run_download();intent=next(self.state.glob('*/intent.json'));v=json.loads(intent.read_text());v['metadata_index_sha256']='f'*64;put(intent,v);self.opener.calls.clear()
        with self.assertRaisesRegex(d.Refused,'DOWNLOAD_INTENT_BINDING'):self.run_download()
        self.assertEqual(self.opener.calls,[])
    def test_unknown_extra_file_does_not_count_as_clean_inventory(self):
        self.run_download();put(self.model/'foreign',b'preserved')
        with self.assertRaisesRegex(d.Refused,'MODEL_INVENTORY_CHANGED'):self.run_download()
        self.assertEqual((self.model/'foreign').read_bytes(),b'preserved')
    def test_fresh_access_and_license_withdrawal_refuses_file_http(self):
        for change in ({'private':True},{'gated':True},{'sha':'f'*40},{'cardData':{'license':'custom'}},{'cardData':None}):
            with self.subTest(change=change):
                self.opener.access_changes=change
                with self.assertRaises(d.Refused):self.run_download()
                self.assertEqual(self.opener.files(),[])
    def test_maya_has_no_snapshot_or_state_files_inside_asset_root(self):
        f=self.f;f.pin['model_id']='Example/Public';put(f.pins,{'schema_version':'tulshe-public-model-pins-v1','profiles':{'maya-code':f.pin}})
        f.entry.update(profile='maya-code',fetch_origin='https://raw.githubusercontent.com',target_manifest_filename=None);f.refresh();self.args.profile='maya-code'
        value=self.run_download();self.assertTrue(value['weights_verified'])
        self.assertEqual({x.relative_to(self.model).as_posix() for x in self.model.rglob('*') if x.is_file()},{'nested/config.json'})
    def test_hardlink_publication_ack_loss_is_reconciled_by_exact_same_inode(self):
        original=d.publish
        def interrupted(fd,temp,name):
            os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False);os.fsync(fd);raise KeyboardInterrupt()
        with patch.object(d,'publish',side_effect=interrupted),self.assertRaises(KeyboardInterrupt):self.run_download()
        self.opener.calls.clear();value=self.run_download();self.assertTrue(value['weights_verified']);self.assertEqual(self.opener.files(),[]);self.assertEqual((self.model/'nested/config.json').stat().st_nlink,1)
    def test_deadline_and_origin_limits(self):
        self.args.deadline_seconds=0
        with self.assertRaisesRegex(d.Refused,'DOWNLOAD_DEADLINE_BOUND'):self.run_download()
        for url in ('http://huggingface.co/file','https://evil.invalid/file','https://user:secret@huggingface.co/file','https://huggingface.co:bad/file','https://huggingface.co.evil.invalid/file'):
            with self.subTest(url=url),self.assertRaises(d.Refused):d.public_url(url)
        d.public_url('https://cas-bridge.xethub.hf.co/public?signed=opaque')
    def test_open_is_bounded_by_remaining_deadline(self):
        self.args.deadline_seconds=1;timeouts=[];original=self.opener.open
        def observed(req,timeout):timeouts.append(timeout);return original(req,timeout)
        with patch.object(self.opener,"open",side_effect=observed):self.run_download()
        self.assertTrue(timeouts);self.assertTrue(all(0<x<=1 for x in timeouts))
    def test_slow_metadata_trickle_expires_before_file_request(self):
        now=[0.0];original=self.opener.open
        class Slow(FakeResponse):
            def read1(inner,n):now[0]+=.6;return super().read1(min(n,3))
        def slow(req,timeout):
            if '/api/models/' in req.full_url:return Slow(json.dumps({'sha':self.f.rev,'private':False,'gated':False,'cardData':{'license':'Apache-2.0'}}).encode())
            return original(req,timeout)
        self.args.deadline_seconds=1
        with patch.object(d.time,'monotonic',side_effect=lambda:now[0]),patch.object(self.opener,'open',side_effect=slow),self.assertRaisesRegex(d.Refused,'DOWNLOAD_DEADLINE'):self.run_download()
        self.assertEqual(self.opener.files(),[])
    def test_slow_file_trickle_expires_without_publication(self):
        now=[0.0]
        class Slow(FakeResponse):
            def read1(inner,n):now[0]+=.6;return super().read1(min(n,3))
        self.opener.file_factory=lambda:Slow(self.f.data);self.args.deadline_seconds=1
        with patch.object(d.time,'monotonic',side_effect=lambda:now[0]),self.assertRaisesRegex(d.Refused,'DOWNLOAD_DEADLINE'):self.run_download()
        self.assertFalse((self.model/'nested/config.json').exists())
    def test_unknown_http_wrapper_refuses_unbounded_fallback(self):
        class Unbounded(FakeResponse):read1=None
        self.opener.file_factory=lambda:Unbounded(self.f.data)
        with self.assertRaisesRegex(d.Refused,'BOUNDED_HTTP_TRANSPORT_REQUIRED'):self.run_download()
    def test_metadata_index_second_read_must_match_plan_bytes(self):
        original=d.read
        def changed(path):
            value,sha=original(path)
            return value,'f'*64 if str(path)==self.args.index else sha
        with patch.object(d,'read',side_effect=changed),self.assertRaisesRegex(d.Refused,'MODEL_INDEX_CHANGED'):self.run_download()
        self.assertEqual(self.opener.calls,[])
    def test_all_profile_batch_pins_metadata_revision(self):
        self.args.profile='all';original=d.download_one
        def changed(args, *, expected_index_sha=None):
            result=original(args,expected_index_sha=expected_index_sha);self.f.index['source_revision']='c'*40;self.f.refresh();return result
        with patch.object(d,'download_one',side_effect=changed),self.assertRaisesRegex(d.Refused,'MODEL_BATCH_INDEX_CHANGED'):self.run_download()
    def test_batch_member_plan_a_to_b_to_a_refuses_before_state_or_http(self):
        self.args.profile='all';original_download=d.download_one;original_plan=d.plan;original_bytes=self.f.index_path.read_bytes()
        def plan_b(args):
            self.f.index['source_revision']='c'*40;self.f.refresh()
            return original_plan(args)
        def restored(args,**kwargs):
            try:return original_download(args,**kwargs)
            finally:put(self.f.index_path,original_bytes)
        with patch.object(d,'plan',side_effect=plan_b),patch.object(d,'download_one',side_effect=restored),\
             patch.object(d,'directory',wraps=d.directory)as directory,patch.object(d,'make_opener',return_value=self.opener)as opener,\
             self.assertRaisesRegex(d.Refused,'MODEL_BATCH_INDEX_CHANGED'):
            self.run_download()
        self.assertEqual(self.f.index_path.read_bytes(),original_bytes)
        self.assertEqual(list(self.cache.iterdir()),[]);self.assertEqual(list(self.state.iterdir()),[])
        directory.assert_not_called();opener.assert_not_called();self.assertEqual(self.opener.calls,[])
    def test_batch_passes_original_index_sha_to_each_member(self):
        self.args.profile='all';self.f.index['entries'].append({**self.f.entry,'profile':'synthetic_second'});self.f.refresh()
        _,expected=d.read(self.args.index)
        with patch.object(d,'download_one',return_value={'synthetic_result':True})as member:
            result=self.run_download()
        self.assertEqual(member.call_count,2)
        self.assertEqual([call.args[0].profile for call in member.call_args_list],[self.f.entry['profile'],'synthetic_second'])
        self.assertTrue(all(call.kwargs=={'expected_index_sha':expected}for call in member.call_args_list))
        self.assertEqual(result['metadata_index_sha256'],expected)
    def test_single_profile_keeps_optional_batch_guard_default(self):
        with patch.object(d,'download_one',return_value={'synthetic_result':True})as member:
            self.assertEqual(self.run_download(),{'synthetic_result':True})
        member.assert_called_once_with(self.args)
    def test_network_error_diagnostic_omits_url_and_auth_query(self):
        from contextlib import redirect_stdout
        output=io.StringIO()
        with patch.object(self.opener,"open",side_effect=OSError("https://private.invalid/?token=never-print")),redirect_stdout(output):
            status=metadata.main(["download","--pins",self.args.pins,"--index",self.args.index,"--metadata-dir",self.args.metadata_dir,"--profile",self.args.profile,"--cache-root",str(self.cache),"--state-root",str(self.state)])
        self.assertEqual(status,2);self.assertNotIn("private.invalid",output.getvalue());self.assertNotIn("never-print",output.getvalue())
    def test_fifo_partial_is_rejected_without_following_or_waiting(self):
        fd=os.open(self.cache,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.mkfifo(self.cache/"fifo",0o600)
            with self.assertRaisesRegex(d.Refused,"OWNED_DOWNLOAD_FILE_REQUIRED"):d.owned_regular(fd,"fifo")
        finally:os.close(fd)
    def test_no_gpu_docker_or_model_imports(self):
        source=(ROOT/'tools/gpu_model_download.py').read_text()
        for token in ('import torch','import subprocess','pynvml','docker.from_env','HfApi','login('):self.assertNotIn(token,source)

class OriginalProjectedMetadata(unittest.TestCase):
    def test_all_fifteen_exact_public_manifests_plan_without_weights(self):
        pins=ROOT/'infra/gpu/rebuild/models-v1.json';index=ROOT/'infra/gpu/rebuild/public-model-metadata.release.json';folder=index.parent
        rows=json.loads(index.read_text())['entries'];self.assertEqual(len(rows),15)
        for row in rows:
            with self.subTest(profile=row['profile']):
                a=SimpleNamespace(pins=str(pins),index=str(index),metadata_dir=str(folder),profile=row['profile'],action='plan',model_root=None)
                value=metadata.plan(a);self.assertGreater(len(value['files']),0);self.assertFalse(value['network_executed'])
                if row['profile'].startswith('maya-'):self.assertIsNone(value['target_manifest_filename'])
        self.assertIn('qwen38-fp8',[r['profile'] for r in rows])
    def test_fp8_original_metadata_plan_and_publication_are_complete(self):
        pins=ROOT/'infra/gpu/rebuild/models-v1.json';index=ROOT/'infra/gpu/rebuild/public-model-metadata.release.json';folder=index.parent
        rows=json.loads(index.read_text())['entries'];fp8=next(row for row in rows if row['profile']=='qwen38-fp8')
        self.assertEqual(fp8['model_bytes'],30890040135)
        self.assertEqual(fp8['checkpoint_digest'],'108224f1aa17a00f78d9bca688c849718ae78836c45b333e5a67db7ede362ae9')
        self.assertEqual(fp8['upstream_revision'],'c3a462cc3d38cf351f3b26cbd763469eeb74ef81')
        args=SimpleNamespace(pins=str(pins),index=str(index),metadata_dir=str(folder),profile='qwen38-fp8',action='plan',model_root=None)
        planned=metadata.plan(args)
        self.assertEqual(len(planned['files']),80)
        self.assertEqual(sum(x['size_bytes'] for x in planned['files']),30890040135)
        self.assertFalse(planned['network_executed'])
        profiles=json.loads(pins.read_text())['profiles']
        self.assertTrue(all(x['full_per_file_manifest_tracked'] and x['published_manifest'] for x in profiles.values()))
        self.assertEqual(profiles['maya-code']['upstream_service'],'github')

if __name__=='__main__':unittest.main()
