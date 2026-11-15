"""No-model private runtime tombstones prevent resurrection after deletion."""
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from services.workers.image.server import create_app
from services.workers.image.registry import MODELS
from services.workers.media.native.server import Store
from services.workers.media.native.validation import MediaError


def test_image_delete_before_dispatch_is_scoped_and_permanently_blocks_generation(tmp_path):
    model=MODELS['image-flux-klein'];calls=[]
    class Generator:
        def health(self):return {'ready':True,**model,'model_id':model['model_id'],'release_id':model['release_id'],'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':'sha256:'+'a'*64}
        def generate(self,*args,**kwargs):calls.append(True);raise AssertionError('A purged attempt must never generate')
    token='synthetic-independent-image-workload-token';app=create_app(Generator(),token,tmp_path)
    headers={'Authorization':'Bearer '+token,'X-Workspace-ID':'workspace-one'}
    body={'schema_version':'1.0.0','request_id':'purged-before-dispatch','job_id':'job-one','workspace_id':'workspace-one','model_id':model['model_id'],'release_id':model['release_id'],'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':'sha256:'+'a'*64,'prompt':'Synthetic deleted image request','parameters':{}}
    with TestClient(app) as client:
        assert client.delete('/v1/images/purged-before-dispatch',headers=headers).status_code==200
        assert client.delete('/v1/images/purged-before-dispatch',headers=headers).status_code==200
        assert client.get('/v1/images/purged-before-dispatch',headers={**headers,'X-Workspace-ID':'workspace-other'}).status_code==404
        assert client.post('/v1/images/generate',headers=headers,json=body).status_code==409
        response=client.get('/v1/images/purged-before-dispatch',headers=headers)
        assert response.status_code==200 and 'image_base64' not in response.json() and response.json()['artifact_purged'] is True
    assert calls==[] and not list(tmp_path.rglob('image.png'))


def test_native_media_delete_before_dispatch_is_scoped_and_never_resurrects(tmp_path):
    calls=[]
    class Generator:
        def health(self):return {'model_id':'test-model','release_id':'test-release','checkpoint_digest':'a'*64,'runtime_image_digest':'sha256:'+'b'*64}
        def generate(self,*args,**kwargs):calls.append(True);raise AssertionError('A purged attempt must never generate')
    store=Store(tmp_path,Generator());assert store.purge('purged-before-dispatch','workspace-one')['deleted'] is True
    with pytest.raises(MediaError):store.purge('purged-before-dispatch','workspace-other')
    body={'schema_version':'1.0.0','request_id':'purged-before-dispatch','job_id':'job-one','workspace_id':'workspace-one','capability_id':'speech-qwen3-06b','model_id':'test-model','release_id':'test-release','checkpoint_digest':'a'*64,'runtime_image_digest':'sha256:'+'b'*64,'prompt':'Synthetic deleted speech request','parameters':{}}
    with pytest.raises(MediaError):store.submit(body)
    assert calls==[] and store.status('purged-before-dispatch','workspace-one')['artifact_purged'] is True
    assert not list(tmp_path.glob('*.wav'))
