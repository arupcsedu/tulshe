"""Offline exact LTX cell, using physical4 exclusion without old closure edits."""
import hashlib,os,tempfile,time
from pathlib import Path
from services.workers.gpu_device import serial,fenced,synchronize_loaded_cuda
from . import conditioned_ltx_profile as spec
from .conditioned import LocalAsset,digest as file_digest
from .conditioned_protocol import adapter_digest,decode_asset,digest
from .conditioned_runtime import ConditionedGenerator
from .conditioned_native_runtime import configure_cpu_threads
from .conditioned_ltx import NativeLTXAdapter,placement_environment
from .validation import MediaError

def source_digest():
    root=Path(__file__).parent
    names=['conditioned_ltx_profile.py','conditioned_ltx.py','conditioned_ltx_worker.py',
           'conditioned_ltx_runtime.py','conditioned_ltx_server.py',
           'conditioned_native_runtime.py',
           'conditioned-ltx-requirements.txt','conditioned-ltx-overlay.lock','Dockerfile.conditioned-ltx']
    return digest({'common':adapter_digest(),'gpu_device':hashlib.sha256((root.parents[1]/'gpu_device.py').read_bytes()).hexdigest(),
                   **{name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in names}})

class NativeLTXGenerator(ConditionedGenerator):
    def __init__(self,profile,*,root,adapter=None):
        if profile.target!=spec.TARGET:raise MediaError('UNSUPPORTED_PROFILE','This runtime serves only LTX2.5 audio-driven video')
        placement_environment();started=time.monotonic()
        self.cpu_threads=configure_cpu_threads()
        chosen=adapter or NativeLTXAdapter(profile,asset_root=root)
        if adapter is None:
            with serial('/shared/gpu4.lock'):chosen.load()
        super().__init__(profile,root=root,adapter=chosen)
        self.source_digest=source_digest();self.load_seconds=time.monotonic()-started
    def health(self):
        return {**super().health(),**spec.health_fields(),
                'ready':not fenced('/shared/gpu4.lock')and not self.adapter.cleanup_failed,
                'runtime_image_digest':self.profile.runtime_image_digest,'adapter_digest':self.source_digest,
                'load_seconds':self.load_seconds,'runtime_versions':getattr(self.adapter,'versions',{}),
                'cpu_threads':self.cpu_threads,'attention':'pytorch-sdpa; upstream DiffVAE Triton/eager fallback',
                'offload':'cpu','model_loaded':False,'model_loading_policy':'Verified offline files; isolated native pipeline is instantiated for each accepted request.'}
    def _drain(self):
        synchronize_loaded_cuda()
        if self.adapter.cleanup_failed:raise RuntimeError('LTX_NATIVE_PROCESS_DRAIN_FAILED')
    def generate_job(self,body,path,*,cancelled):
        p=self.validate(body);workspace=body['workspace_id'];refs=body['conditioning_refs'];started=time.monotonic()
        def interrupted():
            if cancelled():return True
            if time.monotonic()-started>spec.MAX_EXECUTION_SECONDS:
                raise MediaError('INFERENCE_TIMEOUT','LTX exceeded the accepted execution window')
            self.validate(body)
            return False
        with tempfile.TemporaryDirectory(prefix='conditioned-input-',dir=self.root)as temporary:
            folder=Path(temporary);ref=refs['master'];local=folder/'master.wav'
            decode_asset(body['assets']['master'],ref,local)
            master=LocalAsset(ref['asset_id'],workspace,local,ref['mime_type'],ref['sha256'])
            if interrupted():raise InterruptedError('LTX cancelled before physical4 dispatch')
            with serial('/shared/gpu4.lock',cancelled=interrupted,synchronize=self._drain):
                metadata=self.adapter.generate(body['prompt'],path,workspace_id=workspace,job_id=body['job_id'],
                    master=master,master_offset_ms=body['master_offset_ms'],seed=p['seed'],cancelled=interrupted)
            if file_digest(master.path)!=master.sha256:raise MediaError('ASSET_INTEGRITY','Accepted master changed during native LTX generation')
            metadata.update(release_id=spec.RELEASE_ID,engine='native-conditioned-video',environment_profile='gpu-staging',
                conditioning_adapter_digest=self.source_digest,resource_pool_id=spec.RESOURCE_POOL_ID,
                physical_device=spec.PHYSICAL_DEVICE,native_source_revision=spec.NATIVE_SOURCE_REVISION,
                master_asset_id=master.asset_id,master_offset_ms=body['master_offset_ms'],
                master_source_sha256=master.sha256,master_source_unchanged=True,master_audio_preserved=False,
                completion_seconds=time.monotonic()-started,seed=p['seed'],num_inference_steps=p['num_inference_steps'],
                frame_rate=spec.FRAME_RATE,model_conditions_on_audio=True,
                audio_preservation_policy='The original accepted master remains unchanged for P2 composition; the native output is not byte-identical audio or human lip-sync qualification.')
            return metadata
