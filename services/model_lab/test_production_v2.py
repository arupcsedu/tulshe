"""CPU-only mount-portability and immutable production-lineage controls."""
from pathlib import Path
import hashlib
import shutil
from copy import deepcopy
import json
import pytest
from . import production as p
from .test_production import native, approve

def frozen(native, **changes):
    approve(native)
    options = dict(workspace_id='workspaceA',campaign_id='campaignB',source_adapter_campaign_id='campaignA',
        profile=native['profile'],prompt='A fixed original geometric character, with a slow camera orbit.',
        parameters={'resolution':'480p','aspect_ratio':'16:9','duration_seconds':5,'seed':42},
        output_root=native['outputs'],command_schema_version=2,approved_pair_id='approved_pair',
        head_epoch=2,campaign_dataset_digest='d'*64)
    options.update(changes)
    return p.build_pair(native['store'],native['adapter_sha'],**options)

def normalization(native, command, *, variant='candidate', **changes):
    adapter,_=p.resolve_private_adapter(native['store'],native['adapter_sha'],workspace_id='workspaceA',campaign_id='campaignA')
    options=dict(variant=variant,model_path=native['profile']['model_path'],
                 approved_adapter_path=adapter,adapter_sha256=native['adapter_sha'])
    options.update(changes)
    return p.normalized_command_digest_v2(command,**options)

def test_pair_binds_current_head_separately_from_historical_adapter(native):
    value=frozen(native)
    assert value['schema_version']==p.SCHEMA+'-pair-v2'
    assert value['campaign_id']=='campaignB'and value['head_epoch']==2
    assert value['source_adapter_campaign_id']=='campaignA'
    assert value['campaign_dataset_digest']=='d'*64 and value['source_adapter_dataset_digest']=='a'*64
    assert value['command_schema_version']==2 and value['approved_pair_id']=='approved_pair'
    assert value['settings']['stage_1_steps']==30 and value['settings']['refine_audio']is False
    assert not value['quality_qualified']and not value['release_qualified']
    assert all(command[2]=='services.workers.media.native.private_ltx_worker'for command in value['commands'].values())


def test_runtime_device_requires_a_complete_bound_identity():
    legacy={'runtime_image_digest':'sha256:'+'a'*64,'executor_digest':'b'*64,'source_digest':'c'*64}
    assert p.runtime_device(legacy)==4
    extended={**legacy,'physical_device':0,'gpu_uuid':'GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f'}
    assert p.runtime_device(extended)==0
    for wrong in [{**legacy,'physical_device':0},{**extended,'physical_device':False},
                  {**extended,'physical_device':1},{**extended,'gpu_uuid':'GPU-unbound'},
                  {**extended,'extra':'untrusted'}]:
        with pytest.raises(ValueError,match='RUNTIME_DEVICE'):p.runtime_device(wrong)


def test_explicit_gpu0_pair_includes_device_and_uuid_in_immutable_identity(native):
    profile={**native['profile'],'private_physical_device':0,
             'private_gpu_uuid':'GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f'}
    pair=frozen(native,profile=profile)
    assert pair['physical_device']==0 and pair['gpu_uuid']==profile['private_gpu_uuid']
    unsigned=deepcopy(pair);declared=unsigned.pop('digest')
    assert p.digest(unsigned)==declared


def test_campaign_base_control_builds_only_one_non_lora_command(native):
    scope={'schema_version':'ltx-scientific-pair-scope-v1','run_id':'run-one','attempt_id':'attempt-one',
           'campaign_pair_id':'pair-one','comparison_id':'B-structured-text','sample_id':'scene-one',
           'seed':43,'matrix_digest':'d'*64,'control_kind':'base-only'}
    pair=frozen(native,campaign_scope=scope,parameters={'resolution':'480p','aspect_ratio':'16:9','duration_seconds':5,'seed':43})
    assert set(pair['commands'])==set(pair['outputs'])=={'baseline'}
    assert '--lora'not in pair['commands']['baseline']
    argv=pair['commands']['baseline'];assert argv[argv.index('--seed')+1]=='43'
    assert pair['campaign_scope']==scope and pair['quality_qualified']is False


def test_campaign_scope_seed_mismatch_is_rejected_before_command_preparation(native):
    scope={'schema_version':'ltx-scientific-pair-scope-v1','run_id':'run-one','attempt_id':'attempt-one',
           'campaign_pair_id':'pair-one','comparison_id':'S02','sample_id':'scene-one',
           'seed':43,'matrix_digest':'d'*64,'control_kind':'adapter-pair'}
    with pytest.raises(ValueError):frozen(native,campaign_scope=scope)

def test_known_mount_aliases_have_identical_logical_command(native,tmp_path):
    value=frozen(native);command=list(value['commands']['candidate'])
    root=Path(native['profile']['model_path']);alias=tmp_path/'container-models';shutil.copytree(root,alias)
    adapter,_=p.resolve_private_adapter(native['store'],native['adapter_sha'],workspace_id='workspaceA',campaign_id='campaignA')
    copied=tmp_path/'mounted-adapter.safetensors';shutil.copyfile(adapter,copied);copied.chmod(0o600)
    for role,flag in [('transformer','--transformer-path'),('text_encoder','--text-encoder-path'),
                     ('video_vae','--video-vae-path'),('audio_vae','--audio-vae-path'),
                     ('spatial_upsampler','--spatial-upsampler-path'),('distilled_lora','--distilled-lora')]:
        command[command.index(flag)+1]=str(alias/p.pins.COMPONENT_FILES[role])
    command[command.index('--lora')+1]=str(copied);command[command.index('--output-path')+1]='/output/accepted.native.mp4'
    observed=normalization(native,command,model_path=alias,approved_adapter_path=copied)
    assert observed==value['command_digests']['candidate']
    for flag,setting in [('--num-inference-steps','29'),('--seed','43'),('--width','512')]:
        changed=list(command);changed[changed.index(flag)+1]=setting
        assert normalization(native,changed,model_path=alias,approved_adapter_path=copied)!=observed

@pytest.mark.parametrize('change',['wrong_lora','wrong_strength','missing_lora','duplicate_component','wrong_component','missing_output'])
def test_normalization_never_hides_unknown_inputs_or_omitted_adapters(native,change):
    command=list(frozen(native)['commands']['candidate'])
    if change=='wrong_lora':command[command.index('--lora')+1]='/unapproved/adapter.safetensors'
    elif change=='wrong_strength':command[command.index('--lora')+2]='0.5'
    elif change=='missing_lora':command=command[:-3]
    elif change=='duplicate_component':command+=['--transformer-path',command[command.index('--transformer-path')+1]]
    elif change=='wrong_component':command[command.index('--video-vae-path')+1]='/unapproved/vae.safetensors'
    elif change=='missing_output':index=command.index('--output-path');del command[index:index+2]
    with pytest.raises(ValueError):normalization(native,command)

def test_baseline_cannot_silently_contain_an_additional_adapter(native):
    value=frozen(native)
    assert normalization(native,value['commands']['baseline'],variant='baseline')==value['command_digests']['baseline']
    with pytest.raises(ValueError):normalization(native,value['commands']['candidate'],variant='baseline')

def test_reference_alias_is_hashed_and_frame_strength_are_preserved(native,tmp_path):
    command=list(frozen(native)['commands']['candidate']);reference=tmp_path/'accepted-reference.png'
    reference.write_bytes(b'Synthetic CPU hash fixture; not decoded media.');reference.chmod(0o600)
    checksum=hashlib.sha256(reference.read_bytes()).hexdigest();command+=['--image',str(reference),'0','1.0']
    first=normalization(native,command,reference_path=reference,reference_sha256=checksum)
    alias=tmp_path/'mounted-reference.png';shutil.copyfile(reference,alias);alias.chmod(0o600);command[command.index('--image')+1]=str(alias)
    assert normalization(native,command,reference_path=alias,reference_sha256=checksum)==first
    command[-2]='1'
    with pytest.raises(ValueError):normalization(native,command,reference_path=alias,reference_sha256=checksum)
    with pytest.raises(ValueError):normalization(native,command)

@pytest.mark.parametrize('change',[{'approved_pair_id':None},{'approved_pair_id':True},{'head_epoch':True},
                                  {'head_epoch':0},{'campaign_dataset_digest':'unknown'},
                                  {'source_adapter_campaign_id':True},{'campaign_id':None},
                                  {'command_schema_version':True},{'command_schema_version':1}])
def test_version_two_lineage_is_explicit_and_never_coerced(native,change):
    with pytest.raises((ValueError,OSError)):frozen(native,**change)


@pytest.fixture
def completed(native,tmp_path):
    """Explicit synthetic CPU receipts, never a native serving qualification."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    from services.workers.media.native import private_ltx_profile as np
    from services.workers.media.native import private_ltx_adapter as audit
    pair=frozen(native);folder=Path(pair['outputs']['baseline']).parent
    def save(path,value):
        path=Path(path);path.write_bytes(p.packed(value));path.chmod(0o600);return path
    capture=save(folder/'browser.json',{'method':'POST','url_path':pair['canonical_browser_endpoint'],
        'body':{'request_id':'request-original','approved_pair_id':pair['approved_pair_id'],'expected_head_epoch':pair['head_epoch']},
        'response_status':201,'response':{'id':'experiment-original'}})
    key=Ed25519PrivateKey.generate();public=tmp_path/'receipt-public.pem'
    public.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo));public.chmod(0o600)
    parent={'id':'experiment-original','workspace_id':pair['workspace_id'],'state':'completed','operation':'production_evaluation',
        'request_id':'request-original','request_body_digest':p.digest(json.loads(capture.read_bytes())['body']),
        'approved_pair_id':pair['approved_pair_id'],'campaign_id':pair['campaign_id'],'head_epoch':pair['head_epoch'],'pair_digest':pair['digest'],
        'runtime_image_digest':pair['runtime_image_digest'],'quality_qualified':False,'release_qualified':False,
        **{name:pair[name]for name in ['source_adapter_campaign_id','source_adapter_dataset_digest','adapter_sha256','approval_digest','prompt_digest','reference_digest','settings_digest']},
        'config_sha256':'a'*64,'authority_sha256':'b'*64,'executor_digest':'c'*64,'source_digest':'d'*64,
        'agent_roles_complete':['data_developer','training_developer','evaluation_developer','data_verifier','training_verifier','evaluation_verifier','master'],
        'canonical_agent_job_ids':['agent-job-'+str(n)for n in range(9)],'all_agent_jobs_completed':True}
    proofs={};children={};results={};custodies={}
    for variant in ['baseline','candidate']:
        job_id='job-'+variant;attempt='attempt-'+variant;action='action-'+variant
        shared={'pair_digest':pair['digest'],'variant':variant,'settings_digest':pair['settings_digest'],
            'prompt_digest':pair['prompt_digest'],'reference_digest':None,'adapter_sha256':pair['adapter_sha256']if variant=='candidate'else None,
            'runtime_image_digest':pair['runtime_image_digest'],'executor_digest':parent['executor_digest'],'binding_source_digest':pair['binding_source_digest'],
            'command_digest':pair['command_digests'][variant],'native_execution_verified':True,'native_process_drained':True}
        context={'experiment_id':parent['id'],'config_sha256':parent['config_sha256'],'campaign_id':pair['campaign_id'],'head_epoch':pair['head_epoch'],
            'pair_digest':pair['digest'],'variant':variant,'native_action_id':action,'native_attempt_id':attempt,'parent_lease_token':'parent-lease','parent_worker_id':'parent-worker'}
        application={'schema_version':'ltx-private-adapter-application-v1','variant':variant,'native_pipeline_completed':True,
            'adapter_sha256':shared['adapter_sha256'],'additional_lora_count':int(variant=='candidate'),'private_adapter_applied':variant=='candidate'}
        if variant=='candidate':
            structural={'adapter_sha256':pair['adapter_sha256'],'upstream_mapping_verified':True,'target_count':16,'factor_tensor_count':32,'unmatched_factors':[],
                'rank':4,'base_revision':p.pins.UPSTREAM_REVISION,'native_source_revision':p.pins.NATIVE_SOURCE_REVISION,
                'base_transformer_sha256':next(row['sha256']for row in p.pins.FILES if row['path']==p.pins.COMPONENT_FILES['transformer']),
                'factor_sha256':{target.removesuffix('.weight')+'.lora_'+letter+'.weight':'a'*64 for target in audit.TARGETS for letter in ['A','B']},
                'upstream_sources':{name:'b'*64 for name in audit.UPSTREAM_FILES},'adapter_header_sha256':'c'*64,'base_header_sha256':'d'*64}
            application.update(actual_fuser_observed=True,adapter_strength=1.0,structural=structural,structural_digest=np.digest(structural),
                stages={stage:{'target_count':16,'factor_tensor_count':32,'targets':sorted(audit.TARGETS),'patch_calls':1}for stage in ['stage_1','stage_2']})
        raw=b'Explicit synthetic CPU test; not a decoded generated video.\n'*30
        output=Path(pair['outputs'][variant]);output.write_bytes(raw);output.chmod(0o600);checksum=hashlib.sha256(raw).hexdigest()
        metadata={**shared,'context':context,'canonical_job_id':job_id,'request_id':attempt,'workspace_id':pair['workspace_id'],
            'schema_version':np.SCHEMA,'campaign_id':pair['campaign_id'],'head_epoch':pair['head_epoch'],
            'approved_adapter_sha256':pair['adapter_sha256'],'source_adapter_campaign_id':pair['source_adapter_campaign_id'],'approval_digest':pair['approval_digest'],
            'command_schema_version':2,'physical_device':4,'physical_uuid':'GPU-65be4c86-ba09-d1e9-808c-982249492645',
            'base_revision':p.pins.UPSTREAM_REVISION,'checkpoint_digest':p.pins.CHECKPOINT_DIGEST,'original_sources_unchanged':True,
            'private_evaluation_only':True,'qualified':False,'quality_qualified':False,'release_qualified':False,'synthetic':False,
            'adapter_application':application,'sha256':checksum,'size_bytes':len(raw)}
        signed=np.signed(metadata,key);result={'state':'completed','metadata':signed}
        custody={'schema_version':np.SCHEMA,'context':context,'job_id':job_id,'native_confirmed':True,'restored':True}
        rp=save(folder/(variant+'.result.json'),result);cp=save(folder/(variant+'.custody.json'),custody)
        proofs[variant]={'result':rp,'custody':cp};results[variant]=result;custodies[variant]=custody
        children[job_id]={**shared,'id':job_id,'workspace_id':pair['workspace_id'],'state':'completed','internal_purpose':'model_lab_production',
            'prior_profile_restored':True,'experiment_id':parent['id'],'experiment_config_sha256':parent['config_sha256'],
            'parent_request_id':parent['request_id'],'parent_request_body_digest':parent['request_body_digest'],'source_digest':parent['source_digest'],
            'command_schema_version':2,'native_receipt_sha256':np.digest(signed),'custody_receipt_sha256':np.digest(custody),
            'native_action_id':action,'native_attempt_id':attempt,'request_id':attempt,'output_sha256':checksum,'output_size_bytes':len(raw)}
    def decode(path,*args,**kwargs):return {'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'codec':'h264+aac','frame_count':120,'decode_sandbox':{'full_decode':True}}
    options={'canonical_job_lookup':lambda ws,jid:children[jid], 'canonical_parent_lookup':lambda ws,eid:parent,
        'browser_capture_path':capture,'receipt_public_key_file':public,'receipt_public_key_sha256':hashlib.sha256(public.read_bytes()).hexdigest(),'output_validator':decode}
    return {'pair':pair,'proofs':proofs,'options':options,'parent':parent,'children':children,'capture':capture,'results':results,'custodies':custodies,'save':save,'key':key}


def verify_completed(value):
    return p.validate_completed_pair_v2(Path(value['pair']['outputs']['baseline']).parent/'pair.json',value['proofs'],**value['options'])


def _bind_completed_to_gpu0(value):
    from services.workers.media.native import private_ltx_profile as np
    pair=value['pair'];uuid='GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f'
    pair.update(physical_device=0,gpu_uuid=uuid);unsigned=deepcopy(pair);unsigned.pop('digest');pair['digest']=p.digest(unsigned)
    folder=Path(pair['outputs']['baseline']).parent;value['save'](folder/'pair.json',pair)
    parent=value['parent'];parent['pair_digest']=pair['digest'];parent['runtime']={
        'runtime_image_digest':pair['runtime_image_digest'],'executor_digest':parent['executor_digest'],
        'source_digest':parent['source_digest'],'physical_device':0,'gpu_uuid':uuid}
    for variant in ['baseline','candidate']:
        body=np.verify(value['results'][variant]['metadata'],value['key'].public_key())
        body.update(physical_device=0,physical_uuid=uuid,pair_digest=pair['digest'])
        body['context'].update(physical_device=0,pair_digest=pair['digest'])
        signed=np.signed(body,value['key']);value['results'][variant]['metadata']=signed
        custody=value['custodies'][variant];custody['context']=body['context']
        child=value['children']['job-'+variant]
        child.update(physical_device=0,physical_uuid=uuid,pair_digest=pair['digest'],
                     native_receipt_sha256=np.digest(signed),custody_receipt_sha256=np.digest(custody))
        value['save'](value['proofs'][variant]['result'],value['results'][variant])
        value['save'](value['proofs'][variant]['custody'],custody)


def test_gpu0_complete_pair_requires_exact_canonical_device_uuid_and_parent_runtime(completed):
    _bind_completed_to_gpu0(completed)
    report=verify_completed(completed)
    assert report['native_execution_verified']is True and report['quality_qualified']is False
    completed['parent']['runtime']['gpu_uuid']='GPU-65be4c86-ba09-d1e9-808c-982249492645'
    with pytest.raises(ValueError,match='RUNTIME_DEVICE'):verify_completed(completed)


def test_gpu0_signed_proof_cannot_substitute_for_missing_canonical_device(completed):
    _bind_completed_to_gpu0(completed)
    del completed['children']['job-candidate']['physical_device']
    with pytest.raises(ValueError,match='CANONICAL_JOB'):verify_completed(completed)


def test_one_original_parent_post_links_both_signed_results_and_all_seven_roles(completed):
    report=verify_completed(completed)
    assert report['native_execution_verified']and report['browser_verified']
    assert len(report['outputs'])==2 and len(report['canonical_agent_job_ids'])==9
    assert not report['quality_qualified']and not report['release_qualified']
    assert 'parent_lease_token'not in json.dumps(report)


@pytest.mark.parametrize('damage',['signature','wrong-key-pin','parent-body','missing-agent','wrong-role','old-parent',
                                  'unrestored','wrong-command','wrong-device','missing-stage-application','output-bytes','not-full-decoded'])
def test_completed_pair_rejects_forged_or_incomplete_end_to_end_evidence(completed,damage):
    value=completed;np=__import__('services.workers.media.native.private_ltx_profile',fromlist=['signed'])
    result=deepcopy(value['results']['candidate']);child=value['children']['job-candidate']
    if damage=='signature':result['metadata']['signature']='not-a-valid-signature'
    elif damage=='wrong-key-pin':value['options']['receipt_public_key_sha256']='0'*64
    elif damage=='parent-body':value['parent']['request_body_digest']='0'*64
    elif damage=='missing-agent':value['parent']['canonical_agent_job_ids'].pop()
    elif damage=='wrong-role':value['parent']['agent_roles_complete'][-1]='other-role'
    elif damage=='old-parent':child['experiment_id']='other-experiment'
    elif damage=='unrestored':value['custodies']['candidate']['restored']=False;value['save'](value['proofs']['candidate']['custody'],value['custodies']['candidate']);child['custody_receipt_sha256']=np.digest(value['custodies']['candidate'])
    elif damage in {'wrong-command','wrong-device','missing-stage-application'}:
        body={k:v for k,v in result['metadata'].items()if k!='signature'}
        if damage=='wrong-command':body['command_digest']='0'*64
        elif damage=='wrong-device':body['physical_device']=0
        else:body['adapter_application']['stages']['stage_2']['target_count']=0
        result['metadata']=np.signed(body,value['key']);child['native_receipt_sha256']=np.digest(result['metadata'])
    elif damage=='output-bytes':Path(value['pair']['outputs']['candidate']).write_bytes(b'changed')
    elif damage=='not-full-decoded':value['options']['output_validator']=lambda *a,**k:{'sha256':'0'*64,'codec':'h264+aac','frame_count':120,'decode_sandbox':{'full_decode':False}}
    value['save'](value['proofs']['candidate']['result'],result)
    with pytest.raises(Exception):verify_completed(value)


def test_mechanical_qualification_baseline_transport_builds_no_candidate_or_lora(native):
    """Synthetic byte fixture and real command builder, no weights or model."""
    scope={'schema_version':'ltx-scientific-pair-scope-v1','run_id':'qualification-original',
        'attempt_id':'qualification-original','campaign_pair_id':'qualification-pair-original',
        'comparison_id':'metric-qualification','sample_id':'scn09600-cam00','seed':42,
        'matrix_digest':'d'*64,'control_kind':'base-only'}
    pair=frozen(native,campaign_scope=scope)
    assert set(pair['commands'])==set(pair['command_digests'])==set(pair['outputs'])=={'baseline'}
    argv=pair['commands']['baseline']
    assert '--lora'not in argv and not any(str(native['adapter_sha'])in arg for arg in argv)
    assert pair['adapter_sha256']==native['adapter_sha'] # authorization handle only
