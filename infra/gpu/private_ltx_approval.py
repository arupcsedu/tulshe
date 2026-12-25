"""Prepare a reproducible private adapter approval and one frozen browser pair.

This operator CLI writes only a new private approval/artifact directory. It
uses read-only database transactions, never sets application configuration,
registers a pair, admits jobs, contacts Docker or starts a model. Registration
and browser execution are separate explicit operations.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from services.workers.media.native import private_ltx_profile as native
from services.workers.media.native.private_ltx_adapter import header,binding_policy
from services.model_lab import production

SCHEMA='ltx-private-production-operator-approval-v1'
DATASET_ID='kubric5d-tiny-v1'


def require(value,code):
    if not value:raise ValueError(code)


def error_code(error):
    value=str(error)
    return value if re.fullmatch(r'(APPROVAL|PRODUCTION|PRIVATE_LTX|KUBRIC)_[A-Z0-9_]{1,90}',value)else'APPROVAL_PREPARATION_FAILED'


def directory(path,*,private=True):
    path=Path(path).absolute()
    require(path.resolve()==path and path.is_dir()
            and (not private or path.stat().st_uid==os.getuid()and not path.stat().st_mode&0o077),
            'APPROVAL_PRIVATE_DIRECTORY')
    return path


def runtime_metadata(client_file):
    """Reuse the frozen readiness implementation without altering our environment."""
    from services.workers.media.native.private_ltx_client import CONFIG_FIELDS
    client_file=Path(client_file).absolute();config=native.load(client_file)
    require(set(config)==CONFIG_FIELDS,'APPROVAL_RUNTIME_CLIENT_SCHEMA')
    launch=native.load(config['runtime_profile_file']);stage=native.load(config['stage_file'])
    env={**os.environ,native.CONFIG_ENV:str(client_file),'PYTHONPATH':str(ROOT),'PYTHONDONTWRITEBYTECODE':'1'}
    code='import json; from services.workers.media.native.private_ltx_client import readiness; print(json.dumps(readiness(),sort_keys=True))'
    result=subprocess.run([sys.executable,'-B','-c',code],cwd=ROOT,env=env,capture_output=True,timeout=60)
    require(result.returncode==0 and len(result.stdout)<=65536,'APPROVAL_RUNTIME_READINESS')
    ready=json.loads(result.stdout)
    require(ready.get('available')is True and ready.get('model_starts')==0 and ready.get('generation_calls')==0,
            'APPROVAL_RUNTIME_READINESS')
    require(ready['runtime_image_digest']==launch['runtime_image_digest']
            and ready['executor_digest']==launch['executor_digest']==ready['source_digest']
            and stage['runtime_image_digest']==launch['runtime_image_digest']
            and stage['executor_digest']==launch['executor_digest'],'APPROVAL_RUNTIME_PINS')
    # The staged create intent is the file-only authority for the readonly
    # registry mount; a CLI argument cannot redirect approval to an old store.
    journal_path=Path(config['runtime_profile_file']).parent/'stage.json'
    journal=native.load(journal_path)
    device=native.device(launch);cell=native.cell(device)
    body=journal['intents'][cell]['body'];record=journal['records'][cell]
    require(journal['phase']=='published'and journal['profile']==cell
            and record['id']==stage['container_id']and record['image']==launch['runtime_image_digest']
            and body['Image']==launch['runtime_image_digest'],'APPROVAL_STAGED_CELL')
    requests=body['HostConfig'].get('DeviceRequests')
    require(type(requests)is list and len(requests)==1 and requests[0].get('DeviceIDs')==[str(device)],
            'APPROVAL_STAGED_DEVICE')
    mounts=[mount for mount in body['HostConfig']['Mounts']if mount['Target']=='/registry']
    require(len(mounts)==1 and mounts[0]['Type']=='bind'and mounts[0]['ReadOnly']is True,
            'APPROVAL_STAGED_ADAPTER_MOUNT')
    return {'config':config,'launch':launch,'stage':stage,'readiness':ready,
        'adapter_store':str(Path(mounts[0]['Source']).absolute()),
        'dataset_root':str(Path(config['runtime_profile_file']).parents[2]/'datasets/kubric5d'),
        'input_hashes':{str(path):native.file_sha(path)for path in
            [client_file,Path(config['runtime_profile_file']),Path(config['stage_file']),journal_path]}}


@contextmanager
def read_connection():
    from services.api.db import transaction
    with transaction()as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        yield conn


def campaigns(conn,workspace_id,campaign_id,source_campaign_id,approved_pair_id):
    """No FOR UPDATE, advisory locks, registration or SQL mutations."""
    from services.api.db import digest
    current=conn.execute('''SELECT c.*,h.campaign_id AS current_campaign_id,h.epoch AS current_head_epoch,
      (SELECT max(n.revision)FROM model_lab_campaigns n WHERE n.workspace_id=c.workspace_id AND n.dataset_id=c.dataset_id)AS latest_revision
      FROM model_lab_campaigns c LEFT JOIN model_lab_curriculum_heads h ON h.workspace_id=c.workspace_id AND h.dataset_id=c.dataset_id
      WHERE c.id=%s AND c.workspace_id=%s''',(campaign_id,workspace_id)).fetchone()
    source=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s AND workspace_id=%s',
                        (source_campaign_id,workspace_id)).fetchone()
    require(current and source,'APPROVAL_CAMPAIGN_SCOPE')
    require(current['id']==current['current_campaign_id']and current['head_epoch']==current['current_head_epoch']
            and type(current['head_epoch'])is int and current['head_epoch']>0
            and current['revision']==current['latest_revision'],'APPROVAL_CAMPAIGN_SUPERSEDED')
    for row in [current,source]:
        require(row['workspace_id']==workspace_id and row['dataset_id']==DATASET_ID
                and type(row['policy'])is dict and digest(row['policy'])==row['config_sha256']
                and row['policy'].get('devices')==[0,4]
                and row['policy'].get('base_revision')==production.pins.UPSTREAM_REVISION,
                'APPROVAL_CAMPAIGN_POLICY')
    imports={}
    for row in [current,source]:
        if row['id']in imports:continue
        records=conn.execute("SELECT kind,slot,source,content,content_sha256 FROM model_lab_curriculum_receipts WHERE campaign_id=%s AND kind='dataset_import'",
                             (row['id'],)).fetchall()
        require(len(records)==1,'APPROVAL_IMPORT_RECEIPT')
        record=records[0];content=record['content']
        require(record['source']=='importer'and record['slot']=='import'and content.get('status')=='verified'
                and content.get('dataset_id')==DATASET_ID and record['content_sha256']==digest(content)
                and native.SHA.fullmatch(str(content.get('manifest_digest'))),'APPROVAL_IMPORT_RECEIPT')
        imports[row['id']]=content
    require(not conn.execute('SELECT 1 FROM model_lab_production_pairs WHERE workspace_id=%s AND approved_pair_id=%s',
                             (workspace_id,approved_pair_id)).fetchone(),'APPROVAL_PAIR_ALREADY_REGISTERED')
    return {'campaign_id':current['id'],'workspace_id':workspace_id,'head_epoch':current['head_epoch'],
        'campaign_config_sha256':current['config_sha256'],'source_campaign_id':source['id'],
        'source_campaign_config_sha256':source['config_sha256'],
        'dataset_digest':imports[current['id']]['manifest_digest'],
        'source_dataset_digest':imports[source['id']]['manifest_digest'],'imports':imports}


def _manifest_metadata(root,folder,value):
    """Reuse historical importer validation; never open corpus media or arrays."""
    from ml.ltx_lab import kubric
    unsigned={key:item for key,item in value.items()if key!='manifest_digest'}
    require(value.get('manifest_digest')==kubric.digest(unsigned)
            and value.get('schema_version')==kubric.SCHEMA and value.get('dataset_id')==DATASET_ID
            and value.get('import_id')==folder.name and value.get('status')=='validated'
            and value.get('release_qualified')is False and value.get('qualification',{}).get('test_sealed')is True
            and value.get('importer_digest')==kubric.importer_digest()
            and folder.name==kubric.digest({'schema':kubric.SCHEMA,'archive':kubric.ARCHIVE_SHA256,
                                           'importer_digest':value.get('importer_digest')}),
            'APPROVAL_IMPORT_METADATA_CHANGED')
    source=value.get('source',{})
    require(source.get('url')==kubric.BASE_URL+kubric.ARCHIVE and source.get('sha256')==kubric.ARCHIVE_SHA256
            and source.get('size_bytes')==kubric.ARCHIVE_SIZE and source.get('license')=='CC-BY-4.0'
            and source.get('repository_revision')==kubric.REPOSITORY_REVISION,
            'APPROVAL_IMPORT_SOURCE_CHANGED')
    documents=source.get('documents',{})
    expected_docs={'README.md':kubric.README_URL,'CC-BY-4.0.txt':kubric.LICENSE_URL}
    require(type(documents)is dict and set(documents)==set(expected_docs),'APPROVAL_IMPORT_DOCUMENTS')
    for name,url in expected_docs.items():
        doc=documents[name]
        require(doc.get('path')=='source/'+name and doc.get('url')==url
                and native.SHA.fullmatch(str(doc.get('sha256'))),'APPROVAL_IMPORT_DOCUMENTS')
        # Paths are fixed, rather than dereferenced from the import manifest.
        raw=native.private_read(root/'source'/name)
        require(hashlib.sha256(raw).hexdigest()==doc['sha256'],'APPROVAL_IMPORT_DOCUMENT_CHANGED')
    expected={'train':(70,1120),'validation':(15,240),'test':(15,240)}
    splits=value.get('splits',{})
    require(type(splits)is dict and set(splits)==set(expected),'APPROVAL_IMPORT_SPLITS')
    for split,(groups,records)in expected.items():
        entry=splits[split]
        require(entry.get('records_file')==f'imports/{folder.name}/{split}.jsonl'
                and type(entry.get('groups'))is int and entry['groups']==groups
                and type(entry.get('records'))is int and entry['records']==records
                and native.SHA.fullmatch(str(entry.get('sha256'))),'APPROVAL_IMPORT_SPLITS')
        # Hash metadata bytes only. In particular, do not parse/dereference the
        # sealed test records' video, pose or reference-image paths.
        raw=native.private_read(folder/(split+'.jsonl'),64*1024**2)
        require(hashlib.sha256(raw).hexdigest()==entry['sha256'],'APPROVAL_IMPORT_SPLIT_METADATA_CHANGED')
    return splits


def manifests(root,digests):
    """Metadata-only reuse of historical validation, not live-media qualification."""
    root=directory(root);parent=root/'imports'
    require(parent.is_dir()and parent.resolve()==parent,'APPROVAL_DATASET_ROOT')
    matches={};seen=0
    for folder in parent.iterdir():
        seen+=1;require(seen<=128,'APPROVAL_IMPORT_INVENTORY_LIMIT')
        if not native.SHA.fullmatch(folder.name):continue
        require(folder.is_dir()and folder.resolve()==folder,'APPROVAL_IMPORT_PATH')
        path=folder/'manifest.json';value=native.load(path)
        checksum=value.get('manifest_digest')
        if checksum not in digests:continue
        require(checksum not in matches,'APPROVAL_IMPORT_AMBIGUOUS')
        splits=_manifest_metadata(root,folder,value)
        matches[checksum]={'import_id':folder.name,'manifest_digest':checksum,'manifest_file':str(path),
            'manifest_sha256':native.file_sha(path),'splits':splits,
            'verification_scope':'immutable-import-metadata-source-documents-and-split-hashes-only',
            'historical_import_validation_reused':True,'live_media_requalified':False,
            'sealed_test_media_accessed':False,'raw_media_opened':0,'camera_arrays_opened':0,
            'reference_images_opened':0,'archive_opened':False}
    require(set(matches)==set(digests),'APPROVAL_IMPORT_NOT_FOUND')
    return matches


def training(path):
    path=directory(path);manifest=native.load(path/'adapter.json')
    inspected=production.inspect_adapter(path/'adapter_model.safetensors',manifest)
    rank,targets,_=binding_policy(manifest)
    expected={target.removesuffix('.weight')for target in targets}
    require(inspected['rank']==rank and inspected['tensor_count']==2*len(targets)
            and set(manifest['targets'])==expected,'APPROVAL_TRAINED_PROFILE')
    tensors,_,_=header(path/'adapter_model.safetensors')
    for name,item in tensors.items():
        if name=='__metadata__':continue
        require(item['shape']==([rank,4096]if name.endswith('.lora_A.weight')else[4096,rank]),'APPROVAL_TRAINED_FACTOR_SHAPE')
    return manifest


def prepare(args,*,reader=read_connection):
    from services.api import model_lab_production as authority
    from services.api.db import digest
    agent_scope=getattr(args,'agent_scope',None)
    require(agent_scope in{None,authority.PRIVATE_AGENT_SCOPE},'APPROVAL_AGENT_SCOPE')
    explicit_device=getattr(args,'explicit_runtime_device',None)
    require(explicit_device is None or type(explicit_device)is int and explicit_device in{0,4},'APPROVAL_EXPLICIT_RUNTIME_DEVICE')
    if explicit_device==4:
        require(agent_scope==authority.PRIVATE_AGENT_SCOPE,'APPROVAL_EXPLICIT_PREVIEW_SCOPE')
        require(getattr(args,'agent_capability_id',None)in{None,'text-qwen35-9b'},'APPROVAL_EXPLICIT_PREVIEW_AGENT_CAPABILITY')
    for value in [args.workspace_id,args.campaign_id,args.source_adapter_campaign_id,args.approved_pair_id]:
        require(type(value)is str and production.IDENT.fullmatch(value),'APPROVAL_IDENTIFIER')
    require(type(args.max_credits)is int and 630<=args.max_credits<=100000
            and type(args.max_execution_seconds)is int and 300<=args.max_execution_seconds<=7200
            and type(args.max_storage_bytes)is int and 128*1024**2<=args.max_storage_bytes<=2*1024**3,'APPROVAL_BUDGET')
    before_source=native.source_digest();before_authority=authority.source_digest()
    runtime=runtime_metadata(args.runtime_client_file);store=directory(args.adapter_store)
    if explicit_device is not None:
        selected=native.device(runtime['launch']);physical_uuid=runtime['launch'].get('physical_uuid')
        require(selected==explicit_device and type(physical_uuid)is str and native.UUID.fullmatch(physical_uuid)
                and type(runtime['readiness'].get('physical_device'))is int
                and runtime['readiness']['physical_device']==selected
                and runtime['readiness'].get('physical_uuid')==physical_uuid,'APPROVAL_EXPLICIT_RUNTIME_IDENTITY')
    require(str(store)==runtime['adapter_store'],'APPROVAL_STAGED_ADAPTER_STORE_CHANGED')
    weights=directory(args.weights,private=False);source=directory(args.source,private=False)
    prompt_raw=native.private_read(args.prompt_file,8000);prompt=prompt_raw.decode('utf-8')
    require(1<=len(prompt)<=2000 and prompt.strip()and '\0'not in prompt,'APPROVAL_PROMPT')
    license_path=Path(args.license_attestation).absolute();license_raw=native.private_read(license_path)
    license_record=json.loads(license_raw)
    require(license_record.get('purpose')=='noncommercial_research'and license_record.get('user_attested')is True
            and license_record.get('base_revision')==production.pins.UPSTREAM_REVISION
            and license_record.get('commercial_release_approved')is False,'APPROVAL_EXISTING_NONCOMMERCIAL_ATTESTATION')
    trained=training(args.training_dir)
    with reader()as conn:
        scope=campaigns(conn,args.workspace_id,args.campaign_id,args.source_adapter_campaign_id,args.approved_pair_id)
    require(scope['source_dataset_digest']==trained['dataset_digest'],'APPROVAL_TRAINING_DATASET_LINEAGE')
    verified=manifests(runtime['dataset_root'],{scope['dataset_digest'],scope['source_dataset_digest']})
    for imported in scope['imports'].values():
        local=verified[imported['manifest_digest']]
        counts={name:{key:entry[key]for key in ['groups','records','sha256']}for name,entry in local['splits'].items()}
        require(imported['splits']==counts,'APPROVAL_IMPORT_SPLITS_CHANGED')
    area=Path(args.area).absolute()
    require(area.resolve()==area and not area.exists()and area.parent.is_dir()
            and not area.parent.stat().st_mode&0o077,'APPROVAL_FRESH_PRIVATE_AREA')
    require(not any(area.is_relative_to(path)for path in [store,weights,source,Path(args.training_dir).absolute()]),
            'APPROVAL_OUTPUT_SCOPE')
    area.mkdir(mode=0o700)
    try:
        approval=production.approve_private_adapter(store,args.training_dir,args.intent_file,args.receipt_file,
            workspace_id=args.workspace_id,campaign_id=args.source_adapter_campaign_id,
            dataset_digest=scope['source_dataset_digest'],config_digest=trained['config_digest'],
            runtime_image_digest=runtime['readiness']['runtime_image_digest'])
        output=area/'pairs';output.mkdir(mode=0o700)
        host_profile={**runtime['launch']['story_profile'],'model_path':str(weights),'source_path':str(source)}
        if explicit_device is not None:
            host_profile.update(private_physical_device=explicit_device,private_gpu_uuid=runtime['launch']['physical_uuid'])
        pair=production.build_pair(store,trained['adapter_sha256'],workspace_id=args.workspace_id,
            campaign_id=args.campaign_id,source_adapter_campaign_id=args.source_adapter_campaign_id,
            profile=host_profile,prompt=prompt,parameters={'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42},
            output_root=output,command_schema_version=2,approved_pair_id=args.approved_pair_id,
            head_epoch=scope['head_epoch'],campaign_dataset_digest=scope['dataset_digest'])
        budgets={'max_credits':args.max_credits,'max_execution_seconds':args.max_execution_seconds,
                 'max_storage_bytes':args.max_storage_bytes}
        approved={'id':args.approved_pair_id,'label':'Private LTX 2.5 rank '+str(trained['recipe']['rank'])+' serving engineering pair',
            'workspace_id':args.workspace_id,'campaign_id':args.campaign_id,'head_epoch':scope['head_epoch'],
            'dataset_digest':scope['dataset_digest'],'source_adapter_campaign_id':args.source_adapter_campaign_id,
            'source_adapter_dataset_digest':scope['source_dataset_digest'],'adapter_sha256':trained['adapter_sha256'],
            'approval_digest':approval['digest'],'pair_digest':pair['digest'],'prompt':prompt,
            'prompt_digest':pair['prompt_digest'],'reference_asset_id':None,'reference_digest':None,
            'parameters':pair['parameters'],'settings':pair['settings'],'settings_digest':pair['settings_digest'],
            'budgets':budgets,'command_schema_version':2,'command_digests':pair['command_digests']}
        if agent_scope is not None:
            approved.update(agent_scope=agent_scope,
                agent_manifest_digest=digest(authority.lab.role_manifest(required=True,scope=agent_scope)))
        authority._pair_shape(approved)
        pins={key:runtime['readiness'][key]for key in authority.RUNTIME_FIELDS}
        if native.device(runtime['launch'])==0 or explicit_device is not None:
            pins.update(physical_device=native.device(runtime['launch']),gpu_uuid=runtime['launch']['physical_uuid'])
        document={'schema_version':authority.SCHEMA,'enabled':True,'adapter_store':str(store),
            'license_attestation':str(license_path),'runtime':pins,'approved_pairs':[approved],
            'authority_source_digest':before_authority}
        agent_capability=getattr(args,'agent_capability_id',None)
        if agent_capability is None and(native.device(runtime['launch'])==0 or explicit_device==4):agent_capability='text-qwen35-9b'
        if agent_capability is not None:
            require(agent_capability in{'text-qwen35-9b','text-qwen38-27b-64k-bf16'},'APPROVAL_AGENT_CAPABILITY')
            require(native.device(runtime['launch'])!=0 or agent_capability=='text-qwen35-9b',
                    'APPROVAL_GPU0_AGENT_CAPABILITY')
            require(explicit_device!=4 or agent_capability=='text-qwen35-9b','APPROVAL_EXPLICIT_PREVIEW_AGENT_CAPABILITY')
            document['agent_capability_id']=agent_capability
        # A fresh read-only snapshot detects revisions during the full snapshot
        # hash gate. Obsolete files never become an enabled application config.
        with reader()as conn:
            require(campaigns(conn,args.workspace_id,args.campaign_id,args.source_adapter_campaign_id,args.approved_pair_id)==scope,
                    'APPROVAL_CAMPAIGN_CHANGED_DURING_PREPARATION')
        require(runtime_metadata(args.runtime_client_file)==runtime,'APPROVAL_RUNTIME_CHANGED_DURING_PREPARATION')
        require(native.private_read(license_path)==license_raw and native.private_read(args.prompt_file,8000)==prompt_raw,
                'APPROVAL_INPUT_CHANGED_DURING_PREPARATION')
        require(native.source_digest()==before_source and authority.source_digest()==before_authority,
                'APPROVAL_SOURCE_CHANGED_DURING_PREPARATION')
        native.atomic(area/'authority.json',document,exclusive=True)
        pair_file=output/pair['pair_id']/'pair.json'
        record={'schema_version':SCHEMA,'workspace_id':args.workspace_id,'campaign_id':args.campaign_id,
            'head_epoch':scope['head_epoch'],'source_adapter_campaign_id':args.source_adapter_campaign_id,
            'approved_pair_id':args.approved_pair_id,'adapter_sha256':trained['adapter_sha256'],
            'approval_digest':approval['digest'],'pair_digest':pair['digest'],'runtime':pins,
            'authority_source_digest':before_authority,'operator_source_sha256':native.file_sha(Path(__file__)),
            'campaign_snapshot':scope,'verified_manifests':verified,'runtime_metadata_hashes':runtime['input_hashes'],
            'license_attestation_sha256':hashlib.sha256(license_raw).hexdigest(),
            'prompt_file_sha256':hashlib.sha256(prompt_raw).hexdigest(),
            'authority_sha256':native.file_sha(area/'authority.json'),'pair_sha256':native.file_sha(pair_file),
            'database_mutations':0,'jobs_admitted':0,'gpu_calls':0,'model_starts':0,
            'registration_performed':False,'application_environment_changed':False,
            'quality_qualified':False,'release_qualified':False}
        record.update(dataset_verification_scope='metadata-only-historical-import-validation-reuse',
                      sealed_test_media_accessed=False,live_media_requalified=False)
        if agent_scope is not None:
            record.update(agent_scope=agent_scope,agent_manifest_digest=approved['agent_manifest_digest'])
        native.atomic(area/'operator.json',record,exclusive=True)
        return {'schema_version':SCHEMA,'authority_file':str(area/'authority.json'),'pair_file':str(pair_file),
            'operator_record':str(area/'operator.json'),'approved_pair_id':args.approved_pair_id,
            'campaign_id':args.campaign_id,'head_epoch':scope['head_epoch'],'pair_digest':pair['digest'],
            'adapter_sha256':trained['adapter_sha256'],'runtime':pins,
            'registration_performed':False,'jobs_admitted':0,'gpu_calls':0,'model_starts':0}
    except BaseException as error:
        native.atomic(area/'failure.json',{'schema_version':SCHEMA,'status':'failed',
            'error_class':type(error).__name__,'error_code':error_code(error),
            'registration_performed':False,'jobs_admitted':0,'gpu_calls':0,'model_starts':0},exclusive=True)
        raise


def parser():
    result=argparse.ArgumentParser(description=__doc__)
    for name in ['runtime-client-file','adapter-store','training-dir','intent-file','receipt-file',
                 'license-attestation','weights','source','area','prompt-file']:
        result.add_argument('--'+name,type=Path,required=True)
    for name in ['workspace-id','campaign-id','source-adapter-campaign-id','approved-pair-id']:
        result.add_argument('--'+name,required=True)
    result.add_argument('--max-credits',type=int,default=630)
    result.add_argument('--max-execution-seconds',type=int,default=7200)
    result.add_argument('--max-storage-bytes',type=int,default=268435456)
    result.add_argument('--agent-capability-id',choices=['text-qwen35-9b','text-qwen38-27b-64k-bf16'])
    result.add_argument('--agent-scope',choices=['private-serving-v1'])
    result.add_argument('--explicit-runtime-device',type=int,choices=[0,4],
        help='Opt in to an exact staged device/UUID identity; GPU4 preview sources require private-serving-v1 and Qwen9B. Existing defaults are unchanged.')
    return result


def main():
    try:print(json.dumps(prepare(parser().parse_args()),sort_keys=True))
    except Exception as error:
        print(json.dumps({'status':'failed','error_class':type(error).__name__,
            'error_code':error_code(error)}))
        raise SystemExit(1)from None


if __name__=='__main__':main()
