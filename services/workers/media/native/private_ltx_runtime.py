"""Dedicated, attested Story LTX executor with one scoped private LoRA.

The historical Story generator intentionally rejects injected native claims.
This independent executor proves its own image/source/adapter identities and
always uses the real pinned Story binding; CPU fixtures remain unverified.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile
import time
import subprocess

from services.model_lab import production
from . import private_ltx_profile as profile
from . import story_video_spec as story
from .story_video_runtime import (decode_asset, file_sha, placement, validate_local_source,
                                  validate_output, verify_snapshot)
from .conditioned_native_runtime import configure_cpu_threads
from services.workers.gpu_device import serial, fenced, synchronize_loaded_cuda


class AuditedPrivateAdapterBinding(production.PrivateAdapterBinding):
    """Read the native fuser and timeline proofs before temporary cleanup."""

    def __init__(self, *args, timeline=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.timeline = timeline
        self.timeline_receipt = None

    def command(self, *args, **kwargs):
        argv = super().command(*args, **kwargs)
        if self.timeline is not None:
            from .ltx_timeline import window_prompt_argument
            argv.insert(argv.index('--output-path'), window_prompt_argument(self.timeline))
        return argv

    def _run(self,command,*,cancelled):
        from .private_ltx_adapter import validate_application
        profile.require(command[:3]==['/opt/ltx/bin/python','-m',profile.WORKER_MODULE],
                        'PRIVATE_LTX_NATIVE_WORKER_CHANGED')
        output=Path(command[command.index('--output-path')+1])
        audit=Path(str(output)+'.adapter-audit.json')
        profile.require(not audit.exists()and not audit.is_symlink(),'PRIVATE_LTX_ADAPTER_AUDIT_CONFLICT')
        timeline_audit = output.with_name(output.name + '.timeline-conditioning.json')
        profile.require(not timeline_audit.exists() and not timeline_audit.is_symlink(),
                        'PRIVATE_LTX_TIMELINE_RECEIPT_CONFLICT')
        super()._run(command,cancelled=cancelled)
        self.application=validate_application(profile.load(audit),variant=self.variant,
                                              adapter_sha256=self.adapter_sha256)
        if self.timeline is not None:
            from .ltx_timeline import window_prompts
            from .ltx_timeline_conditioning import validate_receipt
            from .story_ltx_binding import chunk_layout
            self.timeline_receipt = validate_receipt(
                profile.load(timeline_audit, maximum=16384),
                prompts=window_prompts(self.timeline),
                windows=chunk_layout(self.timeline['duration_seconds']),
            )


class PrivateLTXGenerator:
    suffix = '.mp4'
    max_output_bytes = story.MAX_BYTES

    def __init__(self, launch, *, root):
        expected = {'schema_version',*profile.PIN_FIELDS,'story_profile','adapter_store',
                    'signing_public_key_file','receipt_private_key_file',
                    'signing_public_key_sha256','receipt_public_key_sha256'}
        profile.require(type(launch) is dict and set(launch) in (expected,expected|{'physical_device'})
                        and launch['schema_version'] == profile.SCHEMA, 'PRIVATE_LTX_LAUNCH')
        self.device=profile.device(launch);self.lock=profile.lock(self.device)
        if self.device==0 or os.getenv('TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE')is not None:
            profile.require(os.getenv('TULSHE_STORY_PHYSICAL_DEVICE')==str(self.device)
                        and os.getenv('TULSHE_MEDIA_GPU_LOCK')==self.lock
                        and (self.device==4 or os.getenv('TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE')=='0'),
                        'PRIVATE_LTX_DEVICE_CHANGED')
        profile.pins({key:launch[key] for key in profile.PIN_FIELDS})
        profile.require(launch['executor_digest'] == profile.source_digest()
                        and launch['story_source_digest'] == story.source_digest()
                        and launch['binding_source_digest'] == production.source_digest()
                        and os.getenv('TULSHE_RUNTIME_IMAGE_DIGEST') == launch['runtime_image_digest'],
                        'PRIVATE_LTX_SOURCE_CHANGED')
        p = launch['story_profile']
        expected_story = {**story.launch_profile('video-ltx25'),
                          'max_execution_seconds':profile.MAX_SECONDS,
                          'private_evaluation_worker':profile.WORKER_MODULE,
                          'runtime_image_digest':launch['runtime_image_digest']}
        if self.device==0:expected_story.update(private_physical_device=0,private_gpu_uuid=launch['physical_uuid'])
        profile.require(type(p) is dict and p == expected_story,
                        'PRIVATE_LTX_LAUNCH')
        self.profile = dict(launch); self.story_profile = dict(p)
        self.root = Path(root).absolute(); self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        profile.require(self.root.resolve() == self.root and not self.root.stat().st_mode & 0o077,
                        'PRIVATE_LTX_DIRECTORY')
        profile.require(Path(launch['adapter_store']).is_absolute(), 'PRIVATE_LTX_STORE')
        public_raw = profile.private_read(launch['signing_public_key_file'])
        profile.require(hashlib.sha256(public_raw).hexdigest()==launch['signing_public_key_sha256'],
                        'PRIVATE_LTX_SIGNING_KEY_CHANGED')
        self.public_key = profile.public_key(public_raw)
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.receipt_key = serialization.load_pem_private_key(profile.private_read(launch['receipt_private_key_file']), password=None)
        profile.require(isinstance(self.receipt_key, Ed25519PrivateKey), 'PRIVATE_LTX_RECEIPT_KEY')
        profile.require(hashlib.sha256(self.receipt_key.public_key().public_bytes(serialization.Encoding.PEM,
                        serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()==launch['receipt_public_key_sha256'],
                        'PRIVATE_LTX_RECEIPT_KEY_CHANGED')
        placement()
        try:
            observed=subprocess.check_output(['nvidia-smi','--query-gpu=uuid','--format=csv,noheader,nounits'],
                text=True,stderr=subprocess.DEVNULL,timeout=10).strip().splitlines()
            profile.require(observed==[launch['physical_uuid']], 'PRIVATE_LTX_GPU_UUID_CHANGED')
        except (OSError,subprocess.SubprocessError):
            raise profile.MediaError('PRIVATE_LTX_GPU_UUID_CHANGED','PRIVATE_LTX_GPU_UUID_CHANGED') from None
        self.cpu_threads = configure_cpu_threads(); self.cleanup_failed = False

    def health(self):
        value = profile.health(self.profile, ready=not self.cleanup_failed and not fenced(self.lock))
        return {**value,'cpu_threads':self.cpu_threads,'model_starts':0,
                'model_loading_policy':'Pinned offline components are verified per accepted private evaluation.'}

    def validate(self, value):
        return profile.validate_envelope(value, self.profile, self.public_key)

    def _drain(self):
        synchronize_loaded_cuda()
        profile.require(not self.cleanup_failed and not getattr(getattr(self,'active_binding',None),'cleanup_failed',False),
                        'PRIVATE_LTX_DRAIN_UNCONFIRMED')

    def generate_job(self, envelope, path, *, cancelled):
        body = self.validate(envelope); started = time.monotonic()
        preview = body.get('preview_scope')
        execution_seconds = profile.execution_seconds(preview)
        timeline = profile.accepted_timeline(body['prompt'], body['parameters']['duration_seconds'], preview)
        path = Path(path).absolute()
        profile.require(path.resolve() == path and not path.exists() and path.parent.is_dir(),
                        'PRIVATE_LTX_OUTPUT_SCOPE')
        adapter_path, approval = production.resolve_private_adapter(self.profile['adapter_store'],
            body['adapter_sha256'], workspace_id=body['workspace_id'], campaign_id=body['source_adapter_campaign_id'])
        profile.require(approval['digest'] == body['approval_digest']
                        and approval['runtime_image_digest'] == self.profile['runtime_image_digest'],
                        'PRIVATE_LTX_APPROVAL_CHANGED')
        refs = body['conditioning_refs']; source_ref = refs.get('reference')
        def interrupted():
            if cancelled(): return True
            profile.require(time.monotonic()-started <= execution_seconds, 'PRIVATE_LTX_TIMEOUT')
            return False
        with tempfile.TemporaryDirectory(prefix='conditioned-input-', dir=self.root) as temporary:
            source = None
            if source_ref is not None:
                source = Path(temporary)/('reference.png' if source_ref['mime_type'] == 'image/png' else 'reference.jpg')
                decode_asset(body['assets']['reference'], source_ref, source)
                validate_local_source(source, 'reference', body['parameters']['duration_seconds'], 0)
            # The installed launch and historical path retain their 1800s bound.
            # Only this validated, signed preview receives a separate finite copy.
            binding_profile=dict(self.story_profile)
            if 'preview_scope'in body:binding_profile['max_execution_seconds']=execution_seconds
            binding = AuditedPrivateAdapterBinding(binding_profile, store=self.profile['adapter_store'],
                adapter_sha256=body['adapter_sha256'], workspace_id=body['workspace_id'],
                campaign_id=body['source_adapter_campaign_id'], output_root=path.parent,
                variant=body['context']['variant'], timeline=timeline)
            self.active_binding = binding
            # Actual generated temporary output is normalized by an exact known
            # flag policy; the bytes, prompt, settings and component pins remain bound.
            command = binding.command(body['prompt'], body['parameters'], path.parent/'command-proof.native.mp4', reference_path=source)
            command_digest = production.normalized_command_digest_v2(command,
                variant=body['context']['variant'], model_path=self.story_profile['model_path'],
                approved_adapter_path=adapter_path, adapter_sha256=body['adapter_sha256'],
                reference_path=source, reference_sha256=body['reference_digest'])
            profile.require(command_digest == body['command_digest'], 'PRIVATE_LTX_COMMAND_CHANGED')
            if interrupted(): raise InterruptedError('Private LTX cancelled before native dispatch')
            try:
                with serial(self.lock, cancelled=interrupted, synchronize=self._drain):
                    verify_snapshot(self.story_profile)
                    native = binding.generate(body['prompt'], body['parameters'], path,
                        reference_path=source,
                        scene_plan=story.scene_plan(body['prompt'], body['parameters']) if timeline is None else None,
                        cancelled=interrupted)
                    self.cleanup_failed = binding.cleanup_failed
            finally:
                self.cleanup_failed = binding.cleanup_failed
            profile.require(not interrupted(), 'PRIVATE_LTX_CANCELLED')
            # Verify the complete signed source envelope again at publication;
            # polling never repeatedly serializes a potentially 20MB image.
            self.validate(envelope)
            profile.require(source is None or file_sha(source) == body['reference_digest'], 'PRIVATE_LTX_REFERENCE_CHANGED')
            # Resolve and hash the immutable adapter again before any publication.
            production.resolve_private_adapter(self.profile['adapter_store'], body['adapter_sha256'],
                workspace_id=body['workspace_id'], campaign_id=body['source_adapter_campaign_id'])
            checked = validate_output(path, 'video-ltx25', body['parameters'], has_master=False)
            metadata = {**native,**checked,'schema_version':profile.SCHEMA,
                'context':body['context'],'pair_digest':body['context']['pair_digest'],
                'variant':body['context']['variant'],'canonical_job_id':body['job_id'],
                'request_id':body['request_id'],'workspace_id':body['workspace_id'],
                'campaign_id':body['context']['campaign_id'],'head_epoch':body['context']['head_epoch'],
                'source_adapter_campaign_id':body['source_adapter_campaign_id'],
                **{key:body[key] for key in ['approval_digest','prompt_digest','reference_digest','settings_digest','command_digest']},
                **body['pins'],'adapter_sha256':body['adapter_sha256'] if body['context']['variant']=='candidate' else None,
                'approved_adapter_sha256':body['adapter_sha256'],'command_schema_version':2,
                'native_execution_verified':True,'native_process_drained':not self.cleanup_failed,
                'physical_device':self.device,'physical_uuid':self.profile['physical_uuid'],
                'base_revision':story.profile('video-ltx25')['revision'],
                'checkpoint_digest':story.profile('video-ltx25')['checkpoint_digest'],
                'adapter_application':binding.application,
                'completion_seconds':time.monotonic()-started,'private_evaluation_only':True,
                'qualified':False,'quality_qualified':False,'release_qualified':False,
                'synthetic':False,'original_sources_unchanged':True,
                'envelope_sha256':profile.digest(envelope)}
            if 'campaign_scope'in body:metadata['campaign_scope']=body['campaign_scope']
            if 'preview_scope'in body:metadata['preview_scope']=body['preview_scope']
            if timeline is not None:
                metadata.update(scene_plan_prompts_applied=True,
                                scene_plan_sha256=preview['timeline_sha256'],
                                native_prompt_policy='Each carried native window uses the accepted time-specific description',
                                timeline_conditioning={'timeline_sha256': preview['timeline_sha256'],
                                                       'receipt': binding.timeline_receipt})
                profile.timeline_evidence(metadata, preview)
            return profile.signed(metadata, self.receipt_key)
