"""Protocol and adversarial fixtures; these tests never qualify native model quality."""
import base64,hashlib,json,tempfile,threading
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from PIL import Image
from . import reference as edit
from .adapter import NativeImageGenerator
from .registry import MODELS,capabilities,service_endpoint
from .server import create_app
from .validation import ImageError,settings,synthetic_png

TOKEN='reference-protocol-fixture-service-identity'
RUNTIME='sha256:'+'a'*64

def health():
    model=MODELS['image-flux-klein']
    value={'ready':True,'capability_id':'image-flux-klein','model_id':model['model_id'],
        'release_id':model['release_id'],'upstream_revision':model['revision'],
        'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':RUNTIME}
    value['reference_edit_profile']=edit.profile(value)
    return value

class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.source=self.root/'source.png';synthetic_png(self.source,64,96)
        self.raw=self.source.read_bytes()
        self.ref={'asset_id':'asset-reference','workspace_id':'workspace-fixture','project_id':'project-fixture',
            'sha256':hashlib.sha256(self.raw).hexdigest(),'mime_type':'image/png','size_bytes':len(self.raw),
            'width':64,'height':96,'expires_at':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()}
        self.refs={'reference':self.ref}
        self.local=edit.TransportReference(self.ref['asset_id'],self.ref['workspace_id'],self.source,self.ref['mime_type'],self.ref['sha256'])
        self.headers={'Authorization':'Bearer '+TOKEN,'X-Workspace-ID':self.ref['workspace_id']}
    def tearDown(self):self.temp.cleanup()
    def envelope(self,request_id='edit-fixture'):
        model=MODELS[edit.CAPABILITY]
        return {'schema_version':'2.0.0','capability_id':edit.CAPABILITY,'request_id':request_id,
            'job_id':'job-fixture','workspace_id':self.ref['workspace_id'],'model_id':model['model_id'],
            'release_id':edit.RELEASE,'prompt':'Fixture: change the color of the reference object',
            'parameters':{'width':256,'height':256},'checkpoint_digest':model['checkpoint_digest'],
            'runtime_image_digest':RUNTIME,'conditioning_adapter_digest':edit.source_digest(),
            'conditioning_refs':deepcopy(self.refs),'reference_base64':base64.b64encode(self.raw).decode()}
    def stub(self):
        outer=self
        class Stub:
            calls=0
            def health(self):return health()
            def generate(self,prompt,parameters,path,*,cancelled,capability_id,reference,conditioning_refs):
                self.calls+=1
                outer.assertEqual(capability_id,edit.CAPABILITY)
                outer.assertEqual(edit.local_bytes(reference,conditioning_refs,outer.ref['workspace_id']),outer.raw)
                outer.assertEqual(reference.path.stat().st_mode&0o777,0o600)
                meta=synthetic_png(path,256,256)
                meta.update(model_id=MODELS[edit.CAPABILITY]['model_id'],release_id=edit.RELEASE,
                    upstream_revision=MODELS[edit.CAPABILITY]['revision'],checkpoint_digest=MODELS[edit.CAPABILITY]['checkpoint_digest'],
                    runtime_image_digest=RUNTIME,synthetic=False,qualified=False,environment_profile='gpu-staging')
                meta.update(edit.manifest(outer.ref));return meta
        return Stub()
    def test_frozen_scope_types_expiry_alignment_and_mime_are_required(self):
        self.assertEqual(edit.local_bytes(self.local,self.refs,self.ref['workspace_id']),self.raw)
        for key,value in [('width',True),('height',97),('width',1056),('size_bytes',True),('mime_type',[]),
                ('expires_at','2000-01-01T00:00:00Z'),('expires_at','2099-01-01T00:00:00'),('sha256','0'*64),
                ('workspace_id','other')]:
            refs=deepcopy(self.refs);refs['reference'][key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ImageError):edit.local_bytes(self.local,refs,self.ref['workspace_id'])
        with self.assertRaises(ImageError):edit.validate_refs({**self.refs,'second':self.ref},self.ref['workspace_id'])
        with self.assertRaises(ImageError):edit.validate_refs({'reference':{**self.ref,'unexpected':'value'}},self.ref['workspace_id'])
    def test_decode_is_rgb_without_spatial_changes_and_rejects_source_replacement(self):
        decoded=edit.pixels(self.local,self.refs,self.ref['workspace_id'])
        try:self.assertEqual(decoded.mode,'RGB');self.assertEqual(decoded.size,(64,96));self.assertEqual(decoded.getpixel((0,0)),(32,64,96))
        finally:decoded.close()
        self.assertEqual(self.source.read_bytes(),self.raw)
        self.source.write_bytes(self.raw+b'changed')
        with self.assertRaises(ImageError):edit.pixels(self.local,self.refs,self.ref['workspace_id'])
        self.source.unlink();self.source.symlink_to(self.root/'other.png')
        with self.assertRaises(ImageError):edit.local_bytes(self.local,self.refs,self.ref['workspace_id'])
    def test_decode_rejects_false_dimensions_and_animated_png(self):
        refs=deepcopy(self.refs);refs['reference']['height']=64
        with self.assertRaises(ImageError):edit.pixels(self.local,refs,self.ref['workspace_id'])
        for encoded in ['*invalid*',base64.b64encode(self.raw[:-1]).decode()]:
            with self.assertRaises(ImageError):edit.decode_payload(encoded,self.refs,self.ref['workspace_id'])
        first=Image.new('RGB',(64,96),'red');second=Image.new('RGB',(64,96),'blue')
        first.save(self.source,save_all=True,append_images=[second],format='PNG');first.close();second.close()
        raw=self.source.read_bytes();refs=deepcopy(self.refs);refs['reference'].update(sha256=hashlib.sha256(raw).hexdigest(),size_bytes=len(raw))
        local=edit.TransportReference(self.ref['asset_id'],self.ref['workspace_id'],self.source,'image/png',refs['reference']['sha256'])
        with self.assertRaises(ImageError):edit.pixels(local,refs,self.ref['workspace_id'])
    def test_readiness_requires_explicit_matching_edit_health_not_old_flux_or_z(self):
        ready=health();rows=capabilities('free',7,status=ready);self.assertTrue(rows[2]['available']);self.assertFalse(rows[2]['qualified']);self.assertFalse(rows[2]['auto_eligible'])
        self.assertEqual(rows[2]['conditioning']['adapter_digest'],rows[2]['conditioning_adapter_digest'])
        bad=deepcopy(ready);bad.pop('reference_edit_profile')
        self.assertFalse(capabilities('free',7,status=bad)[2]['available'])
        for field,value in [('release_id','wrong'),('conditioning_adapter_digest','0'*64),('max_reference_images',2),('ready',1)]:
            bad=deepcopy(ready);bad['reference_edit_profile'][field]=value
            with self.subTest(field=field):self.assertFalse(capabilities('free',7,status=bad)[2]['available'])
        bad=deepcopy(ready);bad['capability_id']='image-z-turbo'
        self.assertFalse(capabilities('free',7,status=bad)[2]['available'])
    def test_native_adapter_dispatches_reference_pixels_and_keeps_text_protocol_unconditioned(self):
        class Pipeline:
            def __init__(self):self.images=[]
            def __call__(self,image=None,**kwargs):
                self.images.append(image.copy()if image else None)
                kwargs['callback_on_step_end'](self,0,0,{})
                return SimpleNamespace(images=[Image.new('RGB',(kwargs['width'],kwargs['height']),'white')])
        pipeline=Pipeline();generator=object.__new__(NativeImageGenerator)
        generator.model=MODELS['image-flux-klein'];generator.capability_id='image-flux-klein';generator.runtime_image_digest=RUNTIME
        generator.device='cpu';generator.lock=threading.Lock();generator.pipeline=pipeline;generator.torch=None
        generator.snapshot={'checkpoint_digest':generator.model['checkpoint_digest']};generator.versions={};generator.reference_edit_supported=True
        with patch('services.workers.image.adapter.gpu_serial',return_value=nullcontext()):
            result=generator.generate('Fixture edit',{'width':256,'height':256},self.root/'edit.png',capability_id=edit.CAPABILITY,reference=self.local,conditioning_refs=self.refs)
            self.assertEqual(pipeline.images[0].size,(64,96));self.assertEqual(pipeline.images[0].getpixel((0,0)),(32,64,96))
            self.assertEqual(result['source_assets'],[{'asset_id':self.ref['asset_id'],'sha256':self.ref['sha256'],'role':'reference'}])
            self.assertEqual(result['release_id'],edit.RELEASE);self.assertEqual(self.source.read_bytes(),self.raw)
            generator.generate('Fixture generation',{'width':256,'height':256},self.root/'base.png')
            self.assertIsNone(pipeline.images[1])
            invalid=deepcopy(self.refs);invalid['reference']['height']=True
            with self.assertRaises(ImageError):generator.generate('Fixture invalid',{},self.root/'bad.png',capability_id=edit.CAPABILITY,reference=self.local,conditioning_refs=invalid)
            self.assertFalse(generator.lock.locked())
            with self.assertRaises(ImageError):generator.generate('Fixture invalid',{},self.root/'bad.png',reference=self.local)
        for image in pipeline.images:
            if image:image.close()
    def test_private_v2_deduplicates_keeps_only_hash_and_cleans_original_reference(self):
        stub=self.stub();folder=self.root/'worker';body=self.envelope()
        with TestClient(create_app(stub,TOKEN,folder))as client:
            response=client.post('/v1/images/generate',headers=self.headers,json=body)
            self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['state'],'completed')
            self.assertEqual(client.post('/v1/images/generate',headers=self.headers,json=body).json()['state'],'completed');self.assertEqual(stub.calls,1)
            self.assertEqual(client.post('/v1/images/generate',headers=self.headers,json={**body,'prompt':'Changed immutable input'}).status_code,409)
            self.assertEqual(client.get('/v1/images/edit-fixture',headers={**self.headers,'X-Workspace-ID':'other'}).status_code,404)
            state=json.loads((folder/'edit-fixture/state.json').read_text());self.assertEqual(state['body_hash'],hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest())
            persisted=''.join(path.read_text()for path in folder.rglob('*.json'))
            self.assertNotIn(body['reference_base64'],persisted);self.assertNotIn(body['prompt'],persisted);self.assertFalse(list(folder.rglob('image-reference-*')))
            self.assertTrue(client.request('DELETE','/v1/images/edit-fixture',headers=self.headers,json={}).json()['deleted'])
            self.assertFalse((folder/'edit-fixture/image.png').exists())
    def test_private_rejects_bad_runtime_source_and_foreign_scope_before_model_execution(self):
        stub=self.stub();body=self.envelope()
        with TestClient(create_app(stub,TOKEN,self.root/'worker'))as client:
            for key,value in [('conditioning_adapter_digest','0'*64),('release_id','wrong'),('runtime_image_digest','sha256:'+'b'*64)]:
                self.assertEqual(client.post('/v1/images/generate',headers=self.headers,json={**body,key:value}).status_code,409)
            self.assertEqual(client.post('/v1/images/generate',headers={**self.headers,'X-Workspace-ID':'other'},json=body).status_code,404)
            response=client.post('/v1/images/generate',headers=self.headers,json={**body,'reference_base64':'invalid!'})
            self.assertEqual(response.json()['state'],'failed');self.assertEqual(response.json()['error']['code'],'REFERENCE_INTEGRITY');self.assertEqual(stub.calls,0)
            self.assertFalse(list((self.root/'worker').rglob('image-reference-*')))
    def test_legacy_v1_envelope_hash_and_scope_less_purge_proof_remain_compatible(self):
        model=MODELS['image-flux-klein']
        class Stub:
            def health(self):return health()
            def generate(self,prompt,parameters,path,*,cancelled):return synthetic_png(path,256,256)
        body={'schema_version':'1.0.0','request_id':'legacy','job_id':'job','workspace_id':self.ref['workspace_id'],
            'model_id':model['model_id'],'release_id':model['release_id'],'prompt':'Legacy fixture','parameters':{}}
        folder=self.root/'worker';app=create_app(Stub(),TOKEN,folder)
        with TestClient(app)as client:
            self.assertEqual(client.post('/v1/images/generate',headers=self.headers,json=body).json()['state'],'completed')
            state_path=folder/'legacy/state.json';state=json.loads(state_path.read_text())
            normalized={**body,'checkpoint_digest':None,'runtime_image_digest':None}
            expected=hashlib.sha256(json.dumps(normalized,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            self.assertEqual(state['body_hash'],expected)
            state.pop('workspace_id');state.pop('job_id');state_path.write_text(json.dumps(state))
            self.assertEqual(client.request('DELETE','/v1/images/legacy',headers=self.headers,json={'proof':body}).status_code,200)
    def test_orphaned_reference_source_is_removed_at_restart_without_duplicate_generation(self):
        folder=self.root/'worker';operation=folder/'orphan';source=operation/'image-reference-abandoned';source.mkdir(parents=True)
        (source/'reference.png').write_bytes(self.raw)
        (operation/'state.json').write_text(json.dumps({'request_id':'orphan','workspace_id':self.ref['workspace_id'],'state':'processing','body_hash':'0'*64}))
        stub=self.stub()
        with TestClient(create_app(stub,TOKEN,folder))as client:
            response=client.get('/v1/images/orphan',headers=self.headers)
            self.assertEqual(response.json()['error']['code'],'WORKER_RESTARTED');self.assertFalse(source.exists());self.assertEqual(stub.calls,0)
    def test_cancellation_waits_for_source_use_then_purges_source_and_result(self):
        started=threading.Event();gate=threading.Event();outer=self;paths=[]
        class Late:
            def health(self):return health()
            def generate(self,prompt,parameters,path,*,cancelled,capability_id,reference,conditioning_refs):
                paths.append(reference.path);started.set();gate.wait(3)
                outer.assertTrue(reference.path.exists())
                meta=synthetic_png(path,256,256);meta.update(edit.manifest(outer.ref));return meta
        folder=self.root/'worker';results=[]
        with TestClient(create_app(Late(),TOKEN,folder))as client:
            thread=threading.Thread(target=lambda:results.append(client.post('/v1/images/generate',headers=self.headers,json=self.envelope())))
            thread.start();self.assertTrue(started.wait(2))
            try:
                self.assertTrue(client.request('DELETE','/v1/images/edit-fixture',headers=self.headers,json={}).json()['pending'])
                self.assertTrue(paths[0].exists())
            finally:gate.set();thread.join(5)
            self.assertFalse(thread.is_alive());self.assertEqual(results[0].json()['state'],'cancelled')
            self.assertFalse(paths[0].exists());self.assertFalse((folder/'edit-fixture/image.png').exists())
            state=client.get('/v1/images/edit-fixture',headers=self.headers).json();self.assertTrue(state['artifact_purged']);self.assertNotIn('image_base64',state)
    def test_expired_source_revokes_cached_result_transfer(self):
        folder=self.root/'worker'
        with TestClient(create_app(self.stub(),TOKEN,folder))as client:
            self.assertEqual(client.post('/v1/images/generate',headers=self.headers,json=self.envelope()).json()['state'],'completed')
            with patch.object(edit,'live',side_effect=ImageError('REFERENCE_EXPIRED','Fixture source expired')):
                result=client.get('/v1/images/edit-fixture',headers=self.headers).json()
            self.assertEqual(result['state'],'failed');self.assertEqual(result['error']['code'],'REFERENCE_EXPIRED')
            self.assertNotIn('image_base64',result);self.assertFalse((folder/'edit-fixture/image.png').exists())
    def test_per_model_endpoints_and_health_caches_do_not_cross_contaminate(self):
        from . import registry
        calls=[];real_client=httpx.Client
        def handler(request):
            calls.append(str(request.url));value=health()
            if request.url.port==18114:
                model=MODELS['image-z-turbo'];value={**value,'capability_id':'image-z-turbo','model_id':model['model_id'],'release_id':model['release_id'],'upstream_revision':model['revision'],'checkpoint_digest':model.get('checkpoint_digest','b'*64)};value.pop('reference_edit_profile')
            return httpx.Response(200,json=value)
        def client_factory(**kwargs):return real_client(transport=httpx.MockTransport(handler),**kwargs)
        with patch.dict('os.environ',{'TULSHE_IMAGE_ENABLED':'1','TULSHE_IMAGE_URL':'http://127.0.0.1:18101','TULSHE_IMAGE_Z_URL':'http://127.0.0.1:18114'}),patch.object(registry,'_CACHE',{}),patch.object(registry,'service_token',return_value=TOKEN),patch('httpx.Client',side_effect=client_factory):
            rows=capabilities('free',7);self.assertTrue(all(row['available']for row in rows));capabilities('free',7)
            self.assertEqual(calls,['http://127.0.0.1:18101/healthz','http://127.0.0.1:18114/healthz'])
            self.assertEqual(service_endpoint(edit.CAPABILITY),'http://127.0.0.1:18101');self.assertEqual(service_endpoint('image-z-turbo'),'http://127.0.0.1:18114')
    def test_client_reconciles_original_edit_id_without_resubmission_or_source_persistence(self):
        from . import client as image_client
        body=self.envelope();metadata=synthetic_png(self.root/'result.png',256,256)
        metadata.update(model_id=body['model_id'],release_id=edit.RELEASE,upstream_revision=MODELS[edit.CAPABILITY]['revision'],checkpoint_digest=body['checkpoint_digest'],runtime_image_digest=RUNTIME,synthetic=False,qualified=False,environment_profile='gpu-staging')
        metadata.update(edit.manifest(self.ref));calls=[];real_client=httpx.Client
        def handler(request):
            calls.append((request.method,str(request.url)))
            if request.method=='POST':
                payload=json.loads(request.content);self.assertEqual(payload['schema_version'],'2.0.0');self.assertEqual(payload['conditioning_refs'],self.refs);self.assertEqual(base64.b64decode(payload['reference_base64']),self.raw)
                raise httpx.ReadTimeout('Fixture original response was lost',request=request)
            return httpx.Response(200,json={'request_id':body['request_id'],'state':'completed','manifest':metadata,'image_base64':base64.b64encode((self.root/'result.png').read_bytes()).decode()})
        def client_factory(**kwargs):return real_client(transport=httpx.MockTransport(handler),**kwargs)
        with patch.object(image_client,'service_token',return_value=TOKEN),patch('httpx.Client',side_effect=client_factory):
            output=self.root/'published.png';result=image_client.generate_image(body['prompt'],body['parameters'],output,capability_id=edit.CAPABILITY,request_id=body['request_id'],job_id=body['job_id'],workspace_id=body['workspace_id'],model_id=body['model_id'],release_id=body['release_id'],checkpoint_digest=body['checkpoint_digest'],runtime_image_digest=RUNTIME,reference=self.local,conditioning_refs=self.refs,conditioning_adapter_digest=edit.source_digest())
        self.assertEqual(result['reference_source_sha256'],self.ref['sha256']);self.assertEqual([method for method,_ in calls],['POST','GET']);self.assertTrue(output.is_file());self.assertEqual(self.source.read_bytes(),self.raw)
    def test_z_purge_uses_its_own_origin_and_legacy_proof_shape(self):
        from . import client as image_client
        model=MODELS['image-z-turbo'];calls=[];real_client=httpx.Client
        quote={'capability_id':'image-z-turbo','model_id':model['model_id'],'release_id':model['release_id'],
            'input':{'prompt':'Legacy Z fixture'},'parameters':{},'checkpoint_digest':'b'*64,'runtime_image_digest':RUNTIME}
        def handler(request):
            calls.append(request);return httpx.Response(200,json={'deleted':True})
        def client_factory(**kwargs):return real_client(transport=httpx.MockTransport(handler),**kwargs)
        with patch.dict('os.environ',{'TULSHE_IMAGE_Z_URL':'http://127.0.0.1:18114'}),patch.object(image_client,'service_token',return_value=TOKEN),patch('httpx.Client',side_effect=client_factory):
            self.assertTrue(image_client.purge_image('original-z-attempt',self.ref['workspace_id'],job_id='job-z',quote=quote))
        self.assertEqual(str(calls[0].url),'http://127.0.0.1:18114/v1/images/original-z-attempt')
        proof=json.loads(calls[0].content)['proof']
        self.assertEqual(set(proof),{'schema_version','request_id','job_id','workspace_id','model_id','release_id','prompt','parameters','checkpoint_digest','runtime_image_digest'})
        self.assertEqual(proof['schema_version'],'1.0.0');self.assertEqual(proof['parameters'],settings({},model))

if __name__=='__main__':unittest.main()
