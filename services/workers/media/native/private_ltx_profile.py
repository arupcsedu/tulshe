"""Closed private LTX serving protocol. Importing it never loads CUDA.

This profile establishes engineering execution only. A signature does not grant
training, perceptual-quality, curriculum-completion or redistribution authority.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives import serialization

from . import story_video_spec as story
from .validation import MediaError

SCHEMA = 'ltx-private-production-native-v1'
PROFILE_ID = 'ltx25-private-production-v1'
WORKER_MODULE = 'services.workers.media.native.private_ltx_worker'
CELL = 'private-ltx-eval'
PORT = 18128
DEVICE = 4
BASE_IMAGE = 'sha256:10d9a027c8fccebd16b482d96c5507b87fe768fb0721368b87191ef683dc2e05'
CONFIG_ENV = 'TULSHE_PRIVATE_LTX_RUNTIME_FILE'
MAX_SECONDS = 1800
PREVIEW_MAX_SECONDS = 7200
PREVIEW_SCHEMA = 'ltx-private-video-preview-scope-v1'
TIMED_PREVIEW_SCHEMA = 'ltx-private-video-preview-scope-v2'
MAX_RESPONSE = story.MAX_BYTES * 4 // 3 + 512 * 1024
ROOT = Path(__file__).resolve().parents[4]
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$')
SHA = re.compile(r'^[0-9a-f]{64}$')
IMAGE = re.compile(r'^sha256:[0-9a-f]{64}$')
UUID = re.compile(r'^GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
PIN_FIELDS = {'runtime_image_digest','executor_digest','binding_source_digest',
              'story_source_digest','physical_uuid'}
CONTEXT_FIELDS = {'experiment_id','config_sha256','campaign_id','head_epoch','pair_digest',
                  'variant','native_action_id','native_attempt_id','parent_lease_token','parent_worker_id'}


def physical_device(value=4):
    require(type(value)is int and value in{0,4},'PRIVATE_LTX_DEVICE')
    return value


def device(value):
    require(type(value)is dict,'PRIVATE_LTX_DEVICE')
    return physical_device(value.get('physical_device',4))


def cell(value):
    return 'private-ltx-eval-gpu0'if physical_device(value)==0 else CELL


def port(value):
    return 18129 if physical_device(value)==0 else PORT


def lock(value):
    return '/shared/gpu'+str(physical_device(value))+'.lock'


def require(value, code):
    if not value:
        raise MediaError(code, code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def file_sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def private_read(path, maximum=1024 * 1024):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path, 'PRIVATE_LTX_PATH')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                and not before.st_mode & 0o077 and before.st_nlink == 1
                and 0 < before.st_size <= maximum, 'PRIVATE_LTX_FILE')
        raw = stream.read(maximum + 1)
        after = os.fstat(stream.fileno())
    seal = lambda row: (row.st_dev,row.st_ino,row.st_size,row.st_mtime_ns,row.st_ctime_ns)
    require(len(raw) == before.st_size and seal(before) == seal(after) == seal(path.lstat()),
            'PRIVATE_LTX_FILE_CHANGED')
    return raw


def load(path, maximum=1024 * 1024):
    try:
        return json.loads(private_read(path, maximum))
    except (ValueError, UnicodeError):
        raise MediaError('PRIVATE_LTX_JSON', 'PRIVATE_LTX_JSON') from None


def atomic(path, value, *, exclusive=False):
    """Owner-private durable journal; native requests persist before any POST."""
    import secrets
    path = Path(path)
    require(path.parent.is_dir() and path.parent.resolve() == path.parent
            and not path.parent.stat().st_mode & 0o077, 'PRIVATE_LTX_DIRECTORY')
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8))
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(packed(value)); stream.flush(); os.fsync(stream.fileno())
        if exclusive:
            os.link(temporary, path, follow_symlinks=False)
            temporary.unlink()
        else:
            os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try: os.fsync(directory)
        finally: os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def pins(value):
    require(type(value) is dict and set(value) == PIN_FIELDS, 'PRIVATE_LTX_PINS')
    require(all(type(item)is str for item in value.values())and IMAGE.fullmatch(str(value['runtime_image_digest']))
            and UUID.fullmatch(str(value['physical_uuid']))
            and all(SHA.fullmatch(str(value[key])) for key in PIN_FIELDS - {'runtime_image_digest','physical_uuid'}),
            'PRIVATE_LTX_PINS')
    return value


def campaign_scope(value, *, seed=None,variant=None):
    fields={'schema_version','run_id','attempt_id','campaign_pair_id','comparison_id','sample_id','seed','matrix_digest','control_kind'}
    require(type(value)is dict and set(value)==fields
            and value['schema_version']=='ltx-scientific-pair-scope-v1'
            and all(type(value.get(key))is str and ID.fullmatch(value[key])for key in
                    ['run_id','attempt_id','campaign_pair_id','comparison_id','sample_id'])
            and type(value.get('matrix_digest'))is str and SHA.fullmatch(value['matrix_digest'])
            and type(value.get('seed'))is int and 0<=value['seed']<=2147483647
            and type(value.get('control_kind'))is str and value['control_kind']in{'adapter-pair','base-only'},'PRIVATE_LTX_CAMPAIGN_SCOPE')
    require(seed is None or type(seed)is int and value['seed']==seed,'PRIVATE_LTX_CAMPAIGN_SEED')
    require(variant is None or variant in{'baseline','candidate'}and
            (value['control_kind']!='base-only'or variant=='baseline'),'PRIVATE_LTX_CAMPAIGN_VARIANT')
    return value


def preview_scope(value, *, prompt_digest=None, duration_seconds=None):
    """Validate the distinct host-authorized preview, never a scientific scope.

    request_id is the original browser request; the outer request_id remains
    the original canonical native attempt. The admitting API binds the former
    to its durable parent before this exact scope is signed for each variant.
    """
    fields={'schema_version','profile_id','profile_sha256','request_id',
            'prompt_digest','duration_seconds','source_pair_digest'}
    require(type(value) is dict, 'PRIVATE_LTX_PREVIEW_SCOPE')
    version = value.get('schema_version')
    timed = version == TIMED_PREVIEW_SCHEMA
    if timed:
        fields.add('timeline_sha256')
    require(set(value) == fields and type(version) is str and version in {PREVIEW_SCHEMA, TIMED_PREVIEW_SCHEMA}
            and all(type(value.get(key))is str and ID.fullmatch(value[key])
                    for key in ['profile_id','request_id'])
            and all(type(value.get(key))is str and SHA.fullmatch(value[key])
                    for key in fields - {'schema_version', 'profile_id', 'request_id', 'duration_seconds'})
            and type(value.get('duration_seconds'))is int and 20<=value['duration_seconds']<=30,
            'PRIVATE_LTX_PREVIEW_SCOPE')
    require(prompt_digest is None or type(prompt_digest)is str
            and value['prompt_digest']==prompt_digest,'PRIVATE_LTX_PREVIEW_PROMPT')
    require(duration_seconds is None or type(duration_seconds)is int
            and value['duration_seconds']==duration_seconds,'PRIVATE_LTX_PREVIEW_DURATION')
    return value


def accepted_timeline(prompt, duration_seconds, preview):
    """Recompile the accepted timed input at the exact native dispatch boundary."""
    if preview is None:
        return None
    preview_scope(preview, prompt_digest=hashlib.sha256(prompt.encode()).hexdigest(),
                  duration_seconds=duration_seconds)
    if preview['schema_version'] == PREVIEW_SCHEMA:
        return None
    from .ltx_timeline import compile_timeline, timeline_digest
    plan = compile_timeline(prompt, duration_seconds)
    require(plan is not None and timeline_digest(plan) == preview['timeline_sha256'],
            'PRIVATE_LTX_TIMELINE_CHANGED')
    return plan


def timeline_evidence(metadata, preview, *, prompts=None):
    """Check timed-stage evidence at receipt consumption and publication."""
    timeline_sha256 = preview.get('timeline_sha256') if preview is not None else None
    if timeline_sha256 is None:
        require('timeline_conditioning' not in metadata, 'PRIVATE_LTX_TIMELINE_RECEIPT')
        return None
    from .ltx_timeline_conditioning import validate_receipt
    from .story_ltx_binding import chunk_layout
    evidence = metadata.get('timeline_conditioning')
    require(type(evidence) is dict and set(evidence) == {'timeline_sha256', 'receipt'}
            and evidence['timeline_sha256'] == timeline_sha256
            and metadata.get('scene_plan_prompts_applied') is True,
            'PRIVATE_LTX_TIMELINE_RECEIPT')
    validate_receipt(evidence['receipt'], prompts=prompts, windows=chunk_layout(preview['duration_seconds']))
    require(evidence['receipt']['source_prompt_sha256'] == preview['prompt_digest']
            and metadata.get('scene_plan_sha256') == timeline_sha256,
            'PRIVATE_LTX_TIMELINE_RECEIPT')
    return evidence


def execution_seconds(preview=None):
    if preview is None:return MAX_SECONDS
    preview_scope(preview)
    return PREVIEW_MAX_SECONDS


def parameters(prompt, value, *, scope=None, preview=None):
    story.require_format(value)
    normalized = story.settings('video-ltx25', prompt, value)
    require(scope is None or preview is None,'PRIVATE_LTX_SCOPE_CONFLICT')
    if preview is not None:
        preview_scope(preview,prompt_digest=hashlib.sha256(prompt.encode()).hexdigest(),
                      duration_seconds=normalized['duration_seconds'])
    require(value == normalized and (normalized['duration_seconds'] == 5 if preview is None
                                     else 20<=normalized['duration_seconds']<=30)
            and normalized['resolution'] == '480p' and normalized['aspect_ratio'] == '16:9'
            and (scope is not None or normalized['seed'] == 42) and normalized['num_inference_steps'] == 30,
            'PRIVATE_LTX_BOUNDED_PROFILE')
    if scope is not None:campaign_scope(scope,seed=normalized['seed'])
    return normalized


def context(value):
    require(type(value) is dict and set(value) in (CONTEXT_FIELDS,CONTEXT_FIELDS|{'physical_device'}), 'PRIVATE_LTX_CONTEXT')
    device(value)
    require(all(type(value[key]) is str and ID.fullmatch(value[key]) for key in
                ['experiment_id','campaign_id','native_action_id','native_attempt_id','parent_lease_token','parent_worker_id'])
            and all(SHA.fullmatch(str(value[key])) for key in ['config_sha256','pair_digest'])
            and type(value['head_epoch']) is int and value['head_epoch'] > 0
            and type(value['variant'])is str and value['variant'] in {'baseline','candidate'}, 'PRIVATE_LTX_CONTEXT')
    return value


def public_key(raw):
    try:
        key = serialization.load_pem_public_key(raw)
        require(isinstance(key, Ed25519PublicKey), 'PRIVATE_LTX_SIGNING_KEY')
        return key
    except (TypeError, ValueError):
        raise MediaError('PRIVATE_LTX_SIGNING_KEY', 'PRIVATE_LTX_SIGNING_KEY') from None


def signed(value, key):
    require(type(value) is dict and 'signature' not in value, 'PRIVATE_LTX_SIGNATURE')
    return {**value, 'signature': base64.b64encode(key.sign(packed(value))).decode('ascii')}


def verify(value, key):
    require(type(value) is dict and type(value.get('signature')) is str, 'PRIVATE_LTX_SIGNATURE')
    body = {key_: item for key_, item in value.items() if key_ != 'signature'}
    try:
        key.verify(base64.b64decode(value['signature'], validate=True), packed(body))
    except Exception:
        raise MediaError('PRIVATE_LTX_SIGNATURE', 'PRIVATE_LTX_SIGNATURE') from None
    return body


def validate_envelope(value, profile, key, *, now=None):
    body = verify(value, key)
    fields = {'schema_version','request_id','workspace_id','job_id','context','pins',
              'source_adapter_campaign_id','adapter_sha256','approval_digest','prompt','prompt_digest',
              'reference_digest','settings_digest','command_digest','parameters','conditioning_refs',
              'assets','issued_at','expires_at'}
    require(set(body) in(fields,fields|{'campaign_scope'},fields|{'preview_scope'})
            and body['schema_version'] == SCHEMA, 'PRIVATE_LTX_ENVELOPE')
    require(all(type(body[key_]) is str and ID.fullmatch(body[key_]) for key_ in
                ['request_id','workspace_id','job_id','source_adapter_campaign_id']), 'PRIVATE_LTX_SCOPE')
    context(body['context']); pins(body['pins'])
    require(device(body['context'])==device(profile),'PRIVATE_LTX_DEVICE_CHANGED')
    require(body['pins'] == {key_: profile[key_] for key_ in PIN_FIELDS}, 'PRIVATE_LTX_RUNTIME_CHANGED')
    require(type(body['prompt'])is str and 1<=len(body['prompt'])<=2000
            and all(type(body[key_])is str and SHA.fullmatch(body[key_]) for key_ in
                ['adapter_sha256','approval_digest','prompt_digest','settings_digest','command_digest'])
            and hashlib.sha256(body['prompt'].encode()).hexdigest() == body['prompt_digest'], 'PRIVATE_LTX_PAIR_CHANGED')
    if 'preview_scope'in body:
        preview_scope(body['preview_scope'],prompt_digest=body['prompt_digest'],
                      duration_seconds=body['parameters'].get('duration_seconds')
                      if type(body['parameters'])is dict else None)
    parameters(body['prompt'], body['parameters'],scope=body.get('campaign_scope'),
               preview=body.get('preview_scope'))
    if 'campaign_scope'in body:campaign_scope(body['campaign_scope'],seed=body['parameters']['seed'],variant=body['context']['variant'])
    from .story_video_runtime import validate_refs
    validate_refs(body['conditioning_refs'], workspace_id=body['workspace_id'],
                  duration_seconds=body['parameters']['duration_seconds'], master_offset_ms=0)
    roles = {'reference'} if body['reference_digest'] is not None else set()
    require(set(body['conditioning_refs']) == roles | {'duration_ms','master_offset_ms'}
            and type(body['assets']) is dict and set(body['assets']) == roles
            and (not roles or body['reference_digest'] == body['conditioning_refs']['reference']['sha256']),
            'PRIVATE_LTX_REFERENCE')
    try:
        issued = datetime.fromisoformat(body['issued_at']); expires = datetime.fromisoformat(body['expires_at'])
        at = now or datetime.now(timezone.utc)
        require(issued.tzinfo is not None and expires.tzinfo is not None
                and issued <= at < expires and 0 < (expires-issued).total_seconds()
                    <= execution_seconds(body.get('preview_scope')) + 120,
                'PRIVATE_LTX_EXPIRED')
    except (ValueError,TypeError):
        raise MediaError('PRIVATE_LTX_EXPIRED', 'PRIVATE_LTX_EXPIRED') from None
    return body


def health(profile, *, ready):
    return {'schema_version':SCHEMA,'profile_id':PROFILE_ID,'ready':ready,
            **{key:profile[key] for key in PIN_FIELDS}, 'physical_device':device(profile),
            'qualified':False,'synthetic':False,'private_evaluation_only':True,
            'quality_qualified':False,'release_qualified':False}


def source_files():
    """New image closure; none of the historical runtime digests is extended."""
    paths = set()
    for directory in ['services/workers/media/native','services/asset_processing']:
        paths.update(str(path.relative_to(ROOT)) for path in (ROOT/directory).glob('*.py')
                     if not path.name.startswith('test_'))
    paths.update(['services/__init__.py','services/workers/__init__.py','services/workers/media/__init__.py',
                  'services/workers/gpu_device.py','services/workers/gpu_policy.py',
                  'services/model_lab/__init__.py','services/model_lab/production.py',
                  'ml/__init__.py','ml/ltx_lab/__init__.py','ml/ltx_lab/campaign.py','ml/ltx_lab/spec.py',
                  'ml/native/__init__.py','ml/native/profiles.py',
                  'infra/sandbox/Dockerfile','infra/sandbox/fonts.conf',
                  'services/workers/media/native/story_wan_manifest.json'])
    return {name:file_sha(ROOT/name) for name in sorted(paths)}


def source_digest():
    return digest(source_files())
