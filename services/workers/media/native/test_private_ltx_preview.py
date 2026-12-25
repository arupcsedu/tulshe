"""Inert preview protocol controls: no model, GPU, provider or real media.

Synthetic signatures and adapter proofs exercise transport/dispatch boundaries;
they provide no native, per-window, perceptual or scientific qualification.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from . import private_ltx_profile as p, private_ltx_client as client
from .validation import MediaError
from .test_private_ltx import protocol, synthetic_application
from .test_story_ltx_binding import native


def preview_body(protocol,duration=20,variant='candidate'):
    body=deepcopy(protocol.body)
    body['context']['variant']=variant
    body['parameters']=p.story.settings('video-ltx25',body['prompt'],
        {'duration_seconds':duration,'resolution':'480p','aspect_ratio':'16:9','seed':42})
    body['conditioning_refs']['duration_ms']=duration*1000
    body['preview_scope']={'schema_version':p.PREVIEW_SCHEMA,'profile_id':'preview-profile',
        'profile_sha256':'6'*64,'request_id':'original-browser-request',
        'prompt_digest':body['prompt_digest'],'duration_seconds':duration,'source_pair_digest':'7'*64}
    body['expires_at']=(protocol.at+timedelta(seconds=7200)).isoformat()
    return body


def preview_receipt(protocol,duration=20,variant='candidate'):
    body=preview_body(protocol,duration,variant)
    expected={'canonical_job_id':body['job_id'],'pair_digest':body['context']['pair_digest'],
        'variant':variant,'prompt_digest':body['prompt_digest'],'preview_scope':body['preview_scope'],
        'envelope_sha256':p.digest(p.signed(body,protocol.key))}
    intent={'expected_metadata':expected,'context':body['context'],'parameters':body['parameters'],
            **{key:body[key]for key in ('request_id','workspace_id','job_id')}}
    application=synthetic_application(body['adapter_sha256'])if variant=='candidate'else{
        'schema_version':'ltx-private-adapter-application-v1','variant':'baseline',
        'native_pipeline_completed':True,'adapter_sha256':None,'additional_lora_count':0,
        'private_adapter_applied':False}
    value={**expected,'native_execution_verified':True,'native_process_drained':True,
        'synthetic':False,'quality_qualified':False,'release_qualified':False,'codec':'h264+aac',
        'frame_count':24*duration,'duration_ms':1000*duration,'width':854,'height':480,
        'decode_sandbox':{'full_decode':True},'approved_adapter_sha256':body['adapter_sha256'],
        'adapter_application':application}
    return intent,value


@pytest.mark.parametrize('duration',range(20,31))
@pytest.mark.parametrize('variant',['baseline','candidate'])
def test_scoped_envelope_accepts_only_original_bounded_preview(protocol,duration,variant):
    body=preview_body(protocol,duration,variant)
    assert body['preview_scope']['request_id']!=body['request_id']
    assert p.validate_envelope(p.signed(body,protocol.key),protocol.launch,
                              protocol.key.public_key(),now=protocol.at)==body
    assert p.execution_seconds(body['preview_scope'])==7200
    assert p.MAX_SECONDS==p.execution_seconds()==1800


@pytest.mark.parametrize('mutation',[
    lambda b:b.pop('preview_scope'),
    lambda b:b.update(preview_scope=None),lambda b:b.update(preview_scope=True),
    lambda b:b.update(preview_scope=False),lambda b:b['preview_scope'].update(extra=True),
    lambda b:b['preview_scope'].update(schema_version='ltx-scientific-pair-scope-v1'),
    lambda b:b['preview_scope'].update(profile_id='../unapproved'),
    lambda b:b['preview_scope'].update(request_id=True),
    lambda b:b['preview_scope'].update(profile_sha256='missing'),
    lambda b:b['preview_scope'].update(source_pair_digest='missing'),
    lambda b:b['preview_scope'].update(prompt_digest='0'*64),
    lambda b:b['preview_scope'].update(duration_seconds=21),
    lambda b:b['preview_scope'].update(duration_seconds=True),
    lambda b:b['parameters'].update(duration_seconds=19),
    lambda b:b['parameters'].update(duration_seconds=31),
    lambda b:b['parameters'].update(seed=43),
    lambda b:b['parameters'].update(num_inference_steps=8),
    lambda b:b['parameters'].update(resolution='1080p'),
    lambda b:b['conditioning_refs'].update(duration_ms=5000),
    lambda b:b.update(campaign_scope={}),
    lambda b:b.update(expires_at=(__import__('datetime').datetime.fromisoformat(b['issued_at'])
                                 +timedelta(seconds=7321)).isoformat()),
])
def test_even_host_signed_preview_cannot_widen_or_alias_a_scope(protocol,mutation):
    body=preview_body(protocol);mutation(body)
    with pytest.raises(MediaError):
        p.validate_envelope(p.signed(body,protocol.key),protocol.launch,
                            protocol.key.public_key(),now=protocol.at)


def test_historical_envelope_cannot_borrow_preview_lifetime_or_duration(protocol):
    body=deepcopy(protocol.body)
    body['expires_at']=(protocol.at+timedelta(seconds=1921)).isoformat()
    with pytest.raises(MediaError,match='PRIVATE_LTX_EXPIRED'):
        p.validate_envelope(p.signed(body,protocol.key),protocol.launch,
                            protocol.key.public_key(),now=protocol.at)
    with pytest.raises(MediaError,match='PRIVATE_LTX_SCOPE_CONFLICT'):
        body=preview_body(protocol)
        p.parameters(body['prompt'],body['parameters'],scope={},preview=body['preview_scope'])


@pytest.mark.parametrize('duration',[20,25,30])
@pytest.mark.parametrize('variant',['baseline','candidate'])
def test_signed_receipt_uses_original_scope_and_exact_delivered_frames(protocol,duration,variant):
    intent,value=preview_receipt(protocol,duration,variant)
    assert client._signed_metadata(p.signed(value,protocol.key),intent,protocol.key.public_key())==value


@pytest.mark.parametrize('mutation',[
    lambda v:v.update(frame_count=120),lambda v:v.update(frame_count=True),
    lambda v:v.update(duration_ms=5000),lambda v:v.update(duration_ms=True),
    lambda v:v.update(width=1280),lambda v:v.pop('preview_scope'),
    lambda v:v['preview_scope'].update(source_pair_digest='8'*64),
    lambda v:v['preview_scope'].update(request_id='another-browser-request'),
    lambda v:v.update(campaign_scope={}),
    lambda v:v['adapter_application'].update(private_adapter_applied=False),
    lambda v:v['adapter_application']['stages'].pop('stage_2'),
])
def test_scoped_receipt_cannot_change_original_authority_or_drop_adapter_proof(protocol,mutation):
    intent,value=preview_receipt(protocol);value=deepcopy(value);mutation(value)
    with pytest.raises(MediaError):
        client._signed_metadata(p.signed(value,protocol.key),intent,protocol.key.public_key())


@pytest.mark.parametrize('mutation',[
    lambda i:i['expected_metadata'].update(preview_scope=True),
    lambda i:i['expected_metadata'].update(campaign_scope={}),
    lambda i:i['expected_metadata'].pop('prompt_digest'),
    lambda i:i['expected_metadata'].pop('envelope_sha256'),
    lambda i:i['parameters'].update(duration_seconds=30),
    lambda i:i['parameters'].update(seed=43),
])
def test_malformed_original_preview_intent_stops_before_any_post(protocol,mutation):
    intent,_=preview_receipt(protocol);mutation(intent);calls=[]
    def handler(request):calls.append(request.method);raise AssertionError('No native request permitted')
    with httpx.Client(base_url='http://inert',transport=httpx.MockTransport(handler))as http:
        with pytest.raises(MediaError):client._observe(http,intent,first_body={'synthetic':True})
    assert calls==[]


def test_preview_observation_waits_beyond_legacy_bound_without_reposting(protocol,monkeypatch):
    intent,_=preview_receipt(protocol);calls=[];clock=iter([0,1900])
    monkeypatch.setattr(client.time,'monotonic',lambda:next(clock))
    monkeypatch.setattr(client.time,'sleep',lambda _:None)
    def handler(request):
        calls.append(request.method)
        return httpx.Response(202 if request.method=='POST'else 200,json={
            **{key:intent[key]for key in ('request_id','workspace_id','job_id')},
            'state':'processing'if request.method=='POST'else'completed'})
    with httpx.Client(base_url='http://inert',transport=httpx.MockTransport(handler))as http:
        assert client._observe(http,intent,first_body={'synthetic':True})['state']=='completed'
    assert calls==['POST','GET']


def test_unbound_preview_flag_cannot_extend_legacy_observation(protocol,monkeypatch):
    intent,_=preview_receipt(protocol)
    intent['preview_scope']=intent['expected_metadata'].pop('preview_scope')
    calls=[];clock=iter([0,1900])
    monkeypatch.setattr(client.time,'monotonic',lambda:next(clock))
    def handler(request):
        calls.append(request.method)
        return httpx.Response(202,json={**{key:intent[key]for key in ('request_id','workspace_id','job_id')},
                                       'state':'processing'})
    with httpx.Client(base_url='http://inert',transport=httpx.MockTransport(handler))as http:
        with pytest.raises(client.NativeUncertain):
            client._observe(http,intent,first_body={'synthetic':True})
    assert calls==['POST']


def test_long_signed_receipt_without_original_preview_authority_remains_rejected(protocol):
    intent,value=preview_receipt(protocol)
    intent['expected_metadata'].pop('preview_scope');value.pop('preview_scope')
    with pytest.raises(MediaError):
        client._signed_metadata(p.signed(value,protocol.key),intent,protocol.key.public_key())


@pytest.mark.parametrize('variant',['baseline','candidate'])
@pytest.mark.parametrize('duration',[20,30])
def test_existing_native_command_retains_one_temporal_stream_and_exact_adapter(native,tmp_path,monkeypatch,variant,duration):
    from services.model_lab import production
    from . import conditioned_ltx_profile as pins, story_ltx_binding as story
    adapter=tmp_path/'adapter.safetensors';adapter.write_bytes(b'INERT NOT A MODEL')
    monkeypatch.setattr(production,'resolve_private_adapter',lambda *a,**k:(adapter,{'runtime_image_digest':'sha256:'+'a'*64}))
    profile={'model_path':str(native.model_path),'source_path':str(native.source_path),
        'checkpoint_digest':pins.CHECKPOINT_DIGEST,'component_files':deepcopy(pins.COMPONENT_FILES),
        'max_execution_seconds':7200,'capability_id':'video-ltx25',
        'runtime_image_digest':'sha256:'+'a'*64,'private_evaluation_worker':p.WORKER_MODULE}
    binding=production.PrivateAdapterBinding(profile,store=tmp_path,adapter_sha256='1'*64,
        workspace_id='workspaceA',campaign_id='campaignA',output_root=tmp_path,variant=variant)
    parameters=p.story.settings('video-ltx25','Scene.',{'duration_seconds':duration,
        'resolution':'480p','aspect_ratio':'16:9','seed':42})
    argv=binding.command('Scene.',parameters,tmp_path/'native.mp4')
    assert argv[:4]==['/opt/ltx/bin/python','-m',p.WORKER_MODULE,'ti2vid']
    assert argv[argv.index('--num-frames')+1]==str(24*duration+1)
    assert argv[argv.index('--chunk-pixel-frames')+1]=='121'
    assert argv[argv.index('--chunk-carry-frames')+1]=='25'
    assert argv[argv.index('--chunk-blend-frames')+1]=='25'
    assert ('--lora'in argv)==(variant=='candidate')
    if variant=='candidate':assert argv[-3:]==['--lora',str(adapter),'1.0']
    layout=story.chunk_layout(duration)
    assert sum(v['pixel_frames']-v['incoming_carry_frames']for v in layout)==24*duration+1
    assert len(layout)==(5 if duration==20 else 8)


TIMED_PROMPT = ('One continuous shot of a toy rover in the same studio.\n'
                '[0:00–0:08] The rover waits beside a green arch.\n'
                '[0:08–0:17] The rover drives under the arch.\n'
                '[0:17–0:30] The rover stops beyond the arch.')


def test_timed_native_argv_matches_both_api_command_commitments(native, tmp_path, monkeypatch):
    from services.api import model_lab_private_video_preview as api
    from services.model_lab import production
    from . import conditioned_ltx_profile as pins, ltx_timeline
    from .private_ltx_runtime import AuditedPrivateAdapterBinding
    adapter = tmp_path/'adapter.safetensors'
    adapter.write_bytes(b'INERT NOT A MODEL')
    adapter.chmod(0o600)
    adapter_digest = p.file_sha(adapter)
    runtime_image = 'sha256:'+'a'*64
    monkeypatch.setattr(production, 'resolve_private_adapter',
                        lambda *a, **k: (adapter, {'runtime_image_digest': runtime_image}))
    profile = {'model_path':str(native.model_path), 'source_path':str(native.source_path),
               'checkpoint_digest':pins.CHECKPOINT_DIGEST, 'component_files':deepcopy(pins.COMPONENT_FILES),
               'max_execution_seconds':7200, 'capability_id':'video-ltx25',
               'runtime_image_digest':runtime_image, 'private_evaluation_worker':p.WORKER_MODULE}
    parameters = p.story.settings('video-ltx25', TIMED_PROMPT,
                                  {'duration_seconds':30, 'resolution':'480p', 'aspect_ratio':'16:9', 'seed':42})
    timeline = ltx_timeline.compile_timeline(TIMED_PROMPT, 30)
    commitments = api.command_digests(TIMED_PROMPT, parameters, adapter_digest, timeline_plan=timeline)
    commands = {}
    for variant in ('baseline', 'candidate'):
        binding = AuditedPrivateAdapterBinding(profile, store=tmp_path, adapter_sha256=adapter_digest,
            workspace_id='workspaceA', campaign_id='campaignA', output_root=tmp_path, variant=variant, timeline=timeline)
        command = binding.command(TIMED_PROMPT, parameters, tmp_path/'native.mp4')
        commands[variant] = command
        assert command[command.index('--output-path')-1] == ltx_timeline.window_prompt_argument(timeline)
        assert production.normalized_command_digest_v2(command, variant=variant, model_path=native.model_path,
            approved_adapter_path=adapter, adapter_sha256=adapter_digest) == commitments[variant]
    assert commands['candidate'] == commands['baseline'] + ['--lora', str(adapter), '1.0']


def test_timed_signed_receipt_requires_exact_window_proof_at_publication(protocol):
    from services.api import model_lab_production_jobs as media
    from . import ltx_timeline, ltx_timeline_conditioning as conditioning, story_ltx_binding
    intent, metadata = preview_receipt(protocol, 30)
    timeline = ltx_timeline.compile_timeline(TIMED_PROMPT, 30)
    prompts = ltx_timeline.window_prompts(timeline)
    timeline_sha = ltx_timeline.timeline_digest(timeline)
    scope = {**metadata['preview_scope'], 'schema_version':p.TIMED_PREVIEW_SCHEMA, 'timeline_sha256':timeline_sha,
             'prompt_digest':timeline['prompt_sha256']}
    metadata.update(preview_scope=scope, prompt_digest=timeline['prompt_sha256'],
                    scene_plan_prompts_applied=True, scene_plan_sha256=timeline_sha)
    intent['expected_metadata'].update(preview_scope=scope, prompt_digest=timeline['prompt_sha256'])
    assert p.accepted_timeline(TIMED_PROMPT, 30, scope) == timeline
    with pytest.raises(MediaError, match='TIMELINE_CHANGED'):
        p.accepted_timeline(TIMED_PROMPT, 30, {**scope, 'timeline_sha256':'0'*64})
    with pytest.raises(MediaError, match='TIMELINE_RECEIPT'):
        client._signed_metadata(p.signed(metadata, protocol.key), intent, protocol.key.public_key())
    rows = [{**window, 'prompt_sha256':conditioning.text_sha(prompt), 'prompt_tokens':8,
             'prompt_token_ids_sha256':'a'*64, 'stage1_context_consumptions':1, 'stage2_context_consumptions':1}
            for window, prompt in zip(story_ltx_binding.chunk_layout(30), prompts)]
    receipt = {'schema_version':conditioning.SCHEMA, 'source_prompt_sha256':timeline['prompt_sha256'],
               'window_prompts_sha256':conditioning.prompts_digest(prompts), 'negative_prompt_sha256':'b'*64,
               'negative_token_count':4, 'negative_token_ids_sha256':'c'*64, 'tokenizer_max_length':1024,
               'encoding_method':conditioning.METHOD, 'prompt_encoder_calls':1, 'text_encoder_forward_batches':9,
               'unique_positive_prompts':8, 'context_application':conditioning.APPLICATION,
               'stage2_audio_frozen':True, 'completed':True, 'windows':rows}
    metadata['timeline_conditioning'] = {'timeline_sha256':timeline_sha, 'receipt':receipt}
    assert client._signed_metadata(p.signed(metadata, protocol.key), intent, protocol.key.public_key()) == metadata
    pair = {'preview_scope':scope, 'settings':{'timeline':timeline}}
    media._validate_timeline_output(pair, metadata)
    receipt['windows'][0]['prompt_sha256'] = 'd'*64
    with pytest.raises(ValueError, match='WINDOW_RECEIPT_PROMPTS'):
        media._validate_timeline_output(pair, metadata)


@pytest.mark.parametrize('duration',[5,20,30])
def test_generator_copies_preview_budget_only_and_signs_exact_scope(protocol,tmp_path,monkeypatch,duration):
    """Actual executor control flow with all native/media seams explicitly inert."""
    from . import private_ltx_runtime as runtime
    body=deepcopy(protocol.body)if duration==5 else preview_body(protocol,duration)
    envelope=p.signed(body,protocol.key);seen=[]
    generator=runtime.PrivateLTXGenerator.__new__(runtime.PrivateLTXGenerator)
    generator.profile={**protocol.launch,'adapter_store':'/inert/store'}
    generator.story_profile={'model_path':'/inert/model','max_execution_seconds':1800}
    generator.public_key=protocol.key.public_key();generator.receipt_key=protocol.key
    generator.device=4;generator.lock='/inert/gpu.lock';generator.root=tmp_path
    generator.cleanup_failed=False
    monkeypatch.setattr(runtime.production,'resolve_private_adapter',lambda *a,**k:(
        Path('/inert/adapter'),{'digest':body['approval_digest'],
                              'runtime_image_digest':protocol.launch['runtime_image_digest']}))
    monkeypatch.setattr(runtime.production,'normalized_command_digest_v2',lambda *a,**k:body['command_digest'])
    monkeypatch.setattr(runtime,'verify_snapshot',lambda profile:seen.append(('snapshot',dict(profile))))
    @contextmanager
    def inert_serial(*args,**kwargs):yield
    monkeypatch.setattr(runtime,'serial',inert_serial)
    class InertBinding:
        cleanup_failed=False;application=synthetic_application(body['adapter_sha256'])
        def __init__(self,profile,**kwargs):seen.append(('binding',dict(profile)))
        def command(self,*args,**kwargs):return ['INERT NO PROCESS']
        def generate(self,prompt,parameters,path,**kwargs):
            assert not kwargs['cancelled']()
            seen.append(('generate',deepcopy(parameters),deepcopy(kwargs['scene_plan'])))
            return {'native_pipeline':'ti2vid_two_stages'}
    monkeypatch.setattr(runtime,'AuditedPrivateAdapterBinding',InertBinding)
    monkeypatch.setattr(runtime,'validate_output',lambda *args,**kwargs:{
        'frame_count':duration*24,'duration_ms':duration*1000,'codec':'h264+aac'})
    signed=generator.generate_job(envelope,tmp_path/'output.mp4',cancelled=lambda:False)
    metadata=p.verify(signed,protocol.key.public_key())
    assert generator.story_profile['max_execution_seconds']==1800
    assert next(v[1]['max_execution_seconds']for v in seen if v[0]=='binding')==(1800 if duration==5 else 7200)
    assert len([v for v in seen if v[0]=='generate'])==1
    assert metadata['frame_count']==duration*24 and metadata['duration_ms']==duration*1000
    assert metadata.get('preview_scope')==body.get('preview_scope')
    assert metadata['quality_qualified']is metadata['release_qualified']is False
