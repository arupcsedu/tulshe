"""Create or verify an operator-private portable campaign runtime profile.

This command never builds/starts a container, opens dataset media, changes an
application setting or grants scientific admission. Build the pinned CPU image
separately and supply its independently obtained record SHA256.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re

from infra.gpu import ltx_campaign_probe as probe
from ml.ltx_lab import spec
from services.model_lab import campaign_native as host

SCHEMA = 'ltx-campaign-runtime-profile-creation-v1'
DEFAULT_OUTPUT_BYTES = 8*1024**3
DEFAULT_SNAPSHOT_BYTES = 64*1024**2


def require(value, code):
    if not value: raise ValueError(code)


def _path(value, *, directory):
    path=Path(value)
    require(path.is_absolute() and path.resolve()==path
            and (path.is_dir() if directory else path.is_file()), 'CAMPAIGN_PROFILE_PATH')
    return path


def _directory(path):
    path.mkdir(mode=0o700)
    descriptor=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)


def _write(path,raw):
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(descriptor,'wb')as stream:
        stream.write(raw);stream.flush();os.fsync(stream.fileno())
    descriptor=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)


def _image(path,expected):
    require(type(expected)is str and host.SHA.fullmatch(expected),'CAMPAIGN_PROFILE_IMAGE_PIN_REQUIRED')
    raw=host._raw(path);value=json.loads(raw)
    require(hashlib.sha256(raw).hexdigest()==expected,'CAMPAIGN_PROFILE_IMAGE_RECORD_CHANGED')
    sources=probe.source_files()
    require(type(value)is dict and value.get('schema_version')==probe.SCHEMA+'-image-v1'
            and value.get('base_image')==probe.BASE_IMAGE and value.get('sources')==sources
            and value.get('executor_digest')==spec.digest(sources)
            and value.get('engine_digest')==spec.file_sha(spec.ROOT/'ml/ltx_lab/campaign_engine.py')
            and value.get('cpu_import_ready')is True and type(value.get('gpu_calls'))is int
            and value['gpu_calls']==0
            and type(value.get('image_digest'))is str
            and re.fullmatch(r'sha256:[0-9a-f]{64}',value['image_digest'])
            and type(value.get('dockerfile_sha256'))is str
            and host.SHA.fullmatch(value['dockerfile_sha256']),'CAMPAIGN_PROFILE_IMAGE_SOURCE')
    recipe={key:value[key]for key in ['schema_version','base_image','sources','dockerfile_sha256']}
    require(value.get('recipe_digest')==spec.digest(recipe),'CAMPAIGN_PROFILE_IMAGE_RECIPE')
    return value


def create_profile(output,*,deployment_root,dataset_root,import_id,dataset_digest,weights,ffmpeg,
                   image_record,expected_image_record_sha256,device,gpu_uuid,max_steps=2,
                   max_wall_seconds=600,max_output_bytes=DEFAULT_OUTPUT_BYTES,
                   max_snapshot_bytes=DEFAULT_SNAPSHOT_BYTES,max_pipeline_wall_seconds=None):
    """Create one fresh namespace. A partial original is retained, never reused.

    Keys are generated locally. No credentials, dataset records, model weights
    or existing deployment files are copied into the profile namespace.
    """
    probe.device_custody({'device':device,'gpu_uuid':gpu_uuid})
    if max_pipeline_wall_seconds is None:max_pipeline_wall_seconds=max_wall_seconds
    require(type(import_id)is str and host.SHA.fullmatch(import_id)
            and type(dataset_digest)is str and host.SHA.fullmatch(dataset_digest),
            'CAMPAIGN_PROFILE_DATASET_PIN')
    for key,value,low,high in [('steps',max_steps,1,2000),('wall',max_wall_seconds,60,7200),
            ('output',max_output_bytes,1024**2,256*1024**3),
            ('snapshot',max_snapshot_bytes,1024**2,256*1024**3)]:
        require(type(value)is int and low<=value<=high,'CAMPAIGN_PROFILE_CAP_'+key.upper())
    require(type(max_pipeline_wall_seconds)is int and max_wall_seconds<=max_pipeline_wall_seconds<=18000,
            'CAMPAIGN_PROFILE_CAP_PIPELINE_WALL')
    root=_path(deployment_root,directory=True);dataset=_path(dataset_root,directory=True)
    model=_path(weights,directory=True);binary=_path(ffmpeg,directory=False)
    image_path=_path(image_record,directory=False)
    image=_image(image_path,expected_image_record_sha256)
    binary_size=binary.stat().st_size
    require(0<binary_size<=256*1024**2,'CAMPAIGN_PROFILE_FFMPEG_SIZE')
    output=Path(output)
    require(output.is_absolute()and output.resolve()==output
            and not output.exists()and not output.is_symlink()
            and output.parent.is_dir()and output.parent.resolve()==output.parent,
            'CAMPAIGN_PROFILE_FRESH_NAMESPACE_REQUIRED')
    # Existing project/data parents may be shared. Change only new directories.
    _directory(output)
    try:
        keys=output/'keys';operations=output/'operations'
        _directory(keys);_directory(operations)
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        private_key=Ed25519PrivateKey.generate()
        private=keys/'operator-private.pem';public=keys/'operator-public.key'
        _write(private,private_key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        _write(public,private_key.public_key().public_bytes(
            serialization.Encoding.Raw,serialization.PublicFormat.Raw))
        value={'schema_version':host.SCHEMA+'-profile','deployment_root':str(root),
            'operation_root':str(operations),'dataset_root':str(dataset),'import_id':import_id,
            'dataset_digest':dataset_digest,'weights':str(model),'ffmpeg':str(binary),
            'ffmpeg_sha256':spec.file_sha(binary),'ffmpeg_size_bytes':binary_size,
            'image_record':str(image_path),'image_record_sha256':expected_image_record_sha256,
            'source_sha256':probe.source_files(),'host_source_sha256':spec.file_sha(host.__file__),
            'telemetry_source_sha256':spec.file_sha(host.telemetry.__file__),
            'executor_digest':spec.source_digest(),
            'engine_digest':spec.file_sha(spec.ROOT/'ml/ltx_lab/campaign_engine.py'),
            'device':device,'gpu_uuid':gpu_uuid,'signing_private_key_file':str(private),
            'signing_public_key_file':str(public),'public_key_sha256':spec.file_sha(public),
            'max_steps':max_steps,'max_wall_seconds':max_wall_seconds,
            'max_pipeline_wall_seconds':max_pipeline_wall_seconds,
            'max_output_bytes':max_output_bytes,'max_snapshot_bytes':max_snapshot_bytes,
            'max_agent_calls':16}
        require(set(value)==host.PROFILE_FIELDS,'CAMPAIGN_PROFILE_SCHEMA_CHANGED')
        profile_path=output/'profile.json';probe.write(profile_path,value)
        loaded=host.load_profile(profile_path)
        require(loaded['image']==image,'CAMPAIGN_PROFILE_SOURCE_CHANGED_DURING_CREATION')
        receipt={'schema_version':SCHEMA,'profile_path':str(profile_path),
            'profile_sha256':host._sha(profile_path),'runtime_image_digest':image['image_digest'],
            'image_record_sha256':expected_image_record_sha256,
            'host_source_sha256':value['host_source_sha256'],'executor_digest':value['executor_digest'],
            'telemetry_source_sha256':value['telemetry_source_sha256'],
            'max_pipeline_wall_seconds':max_pipeline_wall_seconds,
            'resource_time_scopes':{'pipeline_wall_seconds':host.telemetry.PIPELINE_SCOPE,
                'training_gpu_seconds':host.telemetry.RESERVATION_SCOPE},
            'image_executor_digest':image['executor_digest'],'engine_digest':value['engine_digest'],
            'public_key_sha256':value['public_key_sha256'],'physical_device':device,
            'native_operations_executed':0,'gpu_calls':0,'docker_calls':0,
            'dataset_records_or_media_opened':False,'base_weights_verified_by_this_command':False,
            'deployment_settings_changed':False,'quality_qualified':False,'release_qualified':False}
        probe.write(output/'creation-receipt.json',receipt)
        return receipt
    except BaseException as error:
        # Preserve the original namespace/key material for operator inspection;
        # a later invocation must choose a new explicitly reviewed namespace.
        try:probe.write(output/'creation-failure.json',{'schema_version':SCHEMA+'-failure',
            'error_class':type(error).__name__,'partial_namespace_retained':True,
            'automatic_retry_allowed':False,'gpu_calls':0,'docker_calls':0})
        except(OSError,ValueError):pass
        raise


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    create=sub.add_parser('create',help='Create keys and a fresh private profile; never dispatch.')
    create.add_argument('--output',type=Path,required=True)
    for flag in ['deployment-root','dataset-root','weights','ffmpeg','image-record']:
        create.add_argument('--'+flag,type=Path,required=True)
    create.add_argument('--import-id',required=True)
    create.add_argument('--expected-manifest-digest',required=True)
    create.add_argument('--expected-image-record-sha256',required=True)
    create.add_argument('--device',type=int,choices=[0,4],required=True)
    create.add_argument('--gpu-uuid',required=True)
    create.add_argument('--max-steps',type=int,default=2)
    create.add_argument('--max-wall-seconds',type=int,default=600)
    create.add_argument('--max-pipeline-wall-seconds',type=int,
        help='Whole host operation cap; defaults to max-wall-seconds without increasing it.')
    create.add_argument('--max-output-bytes',type=int,default=DEFAULT_OUTPUT_BYTES)
    create.add_argument('--max-snapshot-bytes',type=int,default=DEFAULT_SNAPSHOT_BYTES)
    verify=sub.add_parser('verify',help='Verify existing immutable metadata; no dispatch.')
    verify.add_argument('--profile',type=Path,required=True)
    args=parser.parse_args(argv)
    if args.action=='verify':
        verifier=host.verification_host(args.profile);loaded=verifier.load_profile(args.profile)
        value={'profile_valid':True,'profile_sha256':loaded['raw_sha256'],
            'physical_device':loaded['value']['device'],'dispatch':False,'gpu_calls':0,'docker_calls':0,
            'historical_verification_only':verifier is not host}
    else:
        value=create_profile(args.output,deployment_root=args.deployment_root,dataset_root=args.dataset_root,
            import_id=args.import_id,dataset_digest=args.expected_manifest_digest,weights=args.weights,
            ffmpeg=args.ffmpeg,image_record=args.image_record,
            expected_image_record_sha256=args.expected_image_record_sha256,device=args.device,
            gpu_uuid=args.gpu_uuid,max_steps=args.max_steps,max_wall_seconds=args.max_wall_seconds,
            max_output_bytes=args.max_output_bytes,max_snapshot_bytes=args.max_snapshot_bytes,
            max_pipeline_wall_seconds=args.max_pipeline_wall_seconds)
    print(json.dumps(value,sort_keys=True))
    return value


if __name__=='__main__':main()
