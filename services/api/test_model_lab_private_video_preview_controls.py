"""Independent CPU controls: no real models, media, profiles, grants or DB.

The command oracle is the existing PrivateAdapterBinding plus its unchanged
normalizer, using the repository's original temporary safetensors/component
fixtures. These checks do not qualify native long-video execution or quality.
"""
from copy import deepcopy

from fastapi import HTTPException
import pytest

from . import model_lab_private_video_preview as preview
from services.model_lab import production
from services.model_lab.test_production import native,approve
from services.workers.media.native import story_video_spec as story


def request(**changes):
    return {'request_id':'independent-preview-request','profile_id':'private-rank8-pilot',
        'expected_profile_sha256':'f'*64,
        'expected_head_epoch':2,'prompt':'A geometric character walks left while the camera moves right.',
        'duration_seconds':25,**changes}


@pytest.mark.parametrize('duration',range(20,31))
def test_every_explicit_integer_long_duration_preserves_the_original_request_identity(duration):
    original=request(duration_seconds=duration);saved=deepcopy(original)
    accepted=preview.normalize_request(original)
    assert accepted==original and original==saved
    assert preview.normalize_request(accepted)==accepted


def test_outer_whitespace_normalization_preserves_scene_order_internal_spacing_and_unicode():
    original=request(prompt=' \nScene 1:  নীল চরিত্র walks left.\nScene 2: camera  moves right. \t')
    before=deepcopy(original);accepted=preview.normalize_request(original)
    assert accepted['prompt']=='Scene 1:  নীল চরিত্র walks left.\nScene 2: camera  moves right.'
    assert original==before
    assert {k:v for k,v in accepted.items()if k!='prompt'}=={k:v for k,v in original.items()if k!='prompt'}


def test_character_limit_does_not_silently_turn_into_an_ascii_only_byte_limit():
    accepted=preview.normalize_request(request(prompt='নীল'*666+'নী'))
    assert len(accepted['prompt'])==2000 and len(accepted['prompt'].encode('utf-8'))>2000


@pytest.mark.parametrize('duration',[True,False,20.,25.,'25',None,0,5,19,31,120])
def test_boolean_float_string_or_out_of_scope_duration_never_becomes_a_long_preview(duration):
    with pytest.raises((ValueError,HTTPException)):preview.normalize_request(request(duration_seconds=duration))


@pytest.mark.parametrize('prompt',['',' \t\n','a\x00b','x'*2001,'\ud800'])
def test_invalid_or_unencodable_prompt_is_rejected_before_authority_construction(prompt):
    with pytest.raises((ValueError,HTTPException)):preview.normalize_request(request(prompt=prompt))


@pytest.mark.parametrize('field,value',[
    ('request_id',True),('request_id','../other-request'),('request_id',''),
    ('profile_id','/private/weights'),('profile_id',False),('expected_head_epoch',True),
    ('expected_head_epoch','2'),('expected_head_epoch',0),('expected_head_epoch',-1),
    ('expected_profile_sha256',True),('expected_profile_sha256',int('1'*64)),
    ('expected_profile_sha256','/private/profile'),('expected_profile_sha256','a'*63)])
def test_identity_and_epoch_are_never_coerced_into_another_authority_scope(field,value):
    with pytest.raises((ValueError,HTTPException)):preview.normalize_request(request(**{field:value}))


@pytest.mark.parametrize('extra',['runtime','adapter_sha256','weights_path','physical_device','gpu_uuid',
    'seed','num_inference_steps','campaign_scope','preview_scope','source_proof'])
def test_browser_cannot_supply_native_commands_runtime_or_a_claimed_preview_authority(extra):
    body=request();body[extra]={'caller':'not authority'}
    with pytest.raises((ValueError,HTTPException)):preview.normalize_request(body)


@pytest.mark.parametrize('missing',['request_id','profile_id','expected_profile_sha256','expected_head_epoch','prompt','duration_seconds'])
def test_no_incomplete_request_can_enter_a_new_immutable_prompt_scope(missing):
    body=request();body.pop(missing)
    with pytest.raises((ValueError,HTTPException)):preview.normalize_request(body)


@pytest.mark.parametrize('duration',[20,25,30])
@pytest.mark.parametrize('prompt',[
    'A red geometric character walks through an original courtyard.',
    'নীল চরিত্রটি হাঁটছে। Camera moves gently left.',
    '--seed=1 --lora=/untrusted/adapter A literal leading-dash scene description.',
])
def test_pure_descriptor_matches_real_existing_native_command_normalization_for_both_variants(native,duration,prompt):
    approve(native)
    adapter,_=production.resolve_private_adapter(native['store'],native['adapter_sha'],workspace_id='workspaceA',campaign_id='campaignA')
    params=story.settings('video-ltx25',prompt,{'duration_seconds':duration,'resolution':'480p','aspect_ratio':'16:9','seed':42})
    expected={};argv={}
    profile={**native['profile'],'private_evaluation_worker':'services.workers.media.native.private_ltx_worker'}
    for variant in ['baseline','candidate']:
        binding=production.PrivateAdapterBinding(profile,store=native['store'],adapter_sha256=native['adapter_sha'],
            workspace_id='workspaceA',campaign_id='campaignA',output_root=native['outputs'],variant=variant)
        command=binding.command(prompt,params,native['outputs']/(variant+'.independent.native.mp4'))
        expected[variant]=production.normalized_command_digest_v2(command,variant=variant,model_path=profile['model_path'],
            approved_adapter_path=adapter,adapter_sha256=native['adapter_sha'])
        argv[variant]=command
    actual=preview.command_digests(prompt,params,native['adapter_sha'])
    assert actual==expected and actual['baseline']!=actual['candidate']
    for variant,command in argv.items():
        assert command[command.index('--num-frames')+1]==str(24*duration+1)
        assert command[command.index('--width')+1]=='896' and command[command.index('--height')+1]=='512'
        assert command[command.index('--chunk-pixel-frames')+1]=='121'
        assert command[command.index('--chunk-carry-frames')+1]==command[command.index('--chunk-blend-frames')+1]=='25'
        assert [word for word in command if word.startswith('--prompt=')]==['--prompt='+prompt]
        assert command.count('--lora')==(1 if variant=='candidate'else 0)


def test_command_commitments_bind_exact_prompt_duration_and_candidate_adapter_without_changing_the_baseline():
    text=request()['prompt'];adapter='a'*64
    def commands(prompt,duration,sha=adapter):
        params=story.settings('video-ltx25',prompt,{'duration_seconds':duration,'resolution':'480p','aspect_ratio':'16:9','seed':42})
        return preview.command_digests(prompt,params,sha)
    original=commands(text,20)
    assert commands(text,20)==original
    assert all(commands(text+' Then stop.',20)[v]!=original[v]for v in ['baseline','candidate'])
    assert all(commands(text,30)[v]!=original[v]for v in ['baseline','candidate'])
    different_adapter=commands(text,20,'b'*64)
    assert different_adapter['baseline']==original['baseline'] and different_adapter['candidate']!=original['candidate']


@pytest.fixture
def preview_binding():
    """Original synthetic safe-pair metadata: not a grant or SQL authority."""
    from .db import digest
    from . import model_lab_production as api_production
    accepted=request();parameters=story.settings('video-ltx25','An original approved synthetic source scene.',
        {'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42})
    settings={'pipeline':'ltx_pipelines.ti2vid_two_stages','stage_1':'joint-av','stage_1_steps':30,
        'stage_2':'video-refine-preserve-stage1-audio','precision':'bfloat16','adapter_strength':1.0,
        'refine_audio':False,'parameters':parameters,'native_frames':121,'output_frames':120,'frame_rate':24,
        'chunk_pixel_frames':121,'chunk_carry_frames':25,'chunk_blend_frames':25}
    runtime={'runtime_image_digest':'sha256:'+'a'*64,'executor_digest':'b'*64,'source_digest':'b'*64,
        'physical_device':0,'gpu_uuid':'GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f'}
    source={'approved_pair_id':'independent-source-pair','label':'Synthetic source metadata, never native evidence',
        'workspace_id':'workspaceA','campaign_id':'campaign-current','head_epoch':2,'dataset_digest':'c'*64,
        'source_adapter_campaign_id':'campaign-training','source_adapter_dataset_digest':'d'*64,
        'adapter_sha256':'e'*64,'approval_digest':'a'*64,'pair_digest':'b'*64,
        'prompt':'An original approved synthetic source scene.','prompt_digest':__import__('hashlib').sha256(b'An original approved synthetic source scene.').hexdigest(),
        'reference_asset_id':None,'reference_digest':None,'parameters':parameters,'settings':settings,
        'settings_digest':digest(settings),'runtime':runtime,
        'budgets':{'max_credits':630,'max_execution_seconds':7200,'max_storage_bytes':512*1024**2},
        'command_schema_version':2,'command_digests':{'baseline':'1'*64,'candidate':'2'*64},
        'agent_scope':api_production.PRIVATE_AGENT_SCOPE,'agent_manifest_digest':'3'*64,
        'quality_qualified':False,'release_qualified':False}
    profile={'id':accepted['profile_id'],'label':'Tulshe private fixture','workspace_id':'workspaceA',
        'source_approved_pair_id':source['approved_pair_id'],'limits':deepcopy(preview.LIMITS)}
    pair=preview.build_pair(source,profile,accepted['expected_profile_sha256'],accepted)
    marker={'schema_version':preview.PARENT_SCHEMA,'profile_id':profile['id'],'profile_sha256':accepted['expected_profile_sha256'],
        'source_pair_identity_sha256':digest(source),'request_id':accepted['request_id']}
    row={'id':'independent-parent','workspace_id':'workspaceA','request_id':accepted['request_id'],'operation':'production_evaluation',
        'config':{'operation':'production_evaluation','production':pair,'private_video_preview':marker,
            'runtime':deepcopy(runtime),'agents':api_production.agent_configuration(pair),
            'request':{**accepted,'request_body_digest':digest(accepted)}}}
    return {'source':source,'profile':profile,'accepted':accepted,'pair':pair,'row':row}


def test_fresh_dynamic_pair_does_not_mutate_source_profile_or_borrow_its_fixed_prompt(preview_binding):
    x=preview_binding;source=deepcopy(x['source']);profile=deepcopy(x['profile']);accepted=deepcopy(x['accepted'])
    first=preview.build_pair(x['source'],x['profile'],accepted['expected_profile_sha256'],accepted)
    again=preview.build_pair(x['source'],x['profile'],accepted['expected_profile_sha256'],accepted)
    assert first==again and x['source']==source and x['profile']==profile and x['accepted']==accepted
    assert first['approved_pair_id']!=source['approved_pair_id'] and first['pair_digest']!=source['pair_digest']
    assert first['prompt']==accepted['prompt'] and first['parameters']['duration_seconds']==25
    assert first['adapter_sha256']==source['adapter_sha256'] and first['runtime']==source['runtime']
    assert first['source_adapter_campaign_id']==source['source_adapter_campaign_id']
    from . import model_lab_production as api_production
    assert first['agent_scope']==api_production.PRIVATE_PREVIEW_AGENT_SCOPE
    assert first['agent_scope']!=source['agent_scope']
    assert x['row']['config']['agents']==api_production.agent_configuration(first)
    assert first['quality_qualified']is False and first['release_qualified']is False
    assert preview.validate_pair(x['row'],first)==first['preview_scope']


@pytest.mark.parametrize('damage',['cfg_scope_only','pair_scope_only','pair_manifest_only'])
def test_a_fresh_preview_cannot_borrow_historical_role_instructions(preview_binding,damage):
    from . import model_lab_production as api_production
    from .db import digest
    from services.model_lab import roles
    x=preview_binding;cfg=x['row']['config'];pair=x['pair']
    if damage=='cfg_scope_only':cfg['agents']['scope']=api_production.PRIVATE_AGENT_SCOPE
    elif damage=='pair_scope_only':pair['agent_scope']=api_production.PRIVATE_AGENT_SCOPE
    else:
        pair['agent_manifest_digest']=digest(roles.manifest(api_production.PRIVATE_AGENT_SCOPE))
        with pytest.raises(ValueError,match='MANIFEST_CHANGED'):api_production.agent_configuration(pair)
        return
    with pytest.raises(ValueError):preview.validate_pair(x['row'],pair)


def test_a_consistent_historical_scope_remains_readable_without_reinterpreting_its_decision(preview_binding):
    """This validates metadata only; original068/production rows still bind it.

    No current producer may emit this historical scope and no original blocked
    status, agent decision or accounting is changed by reading its descriptor.
    """
    from . import model_lab_production as api_production
    from .db import digest
    from services.model_lab import roles
    x=preview_binding;pair=x['pair'];row=x['row']
    pair['agent_scope']=api_production.PRIVATE_AGENT_SCOPE
    pair['agent_manifest_digest']=digest(roles.manifest(api_production.PRIVATE_AGENT_SCOPE))
    row['config']['agents']=api_production.agent_configuration(pair)
    row['status']='blocked';row['config_sha256']=digest(row['config'])
    saved=deepcopy(row)
    assert preview.validate_pair(row,pair)==pair['preview_scope']
    assert row==saved and row['status']=='blocked'


@pytest.mark.parametrize('change',[{'request_id':'another-original-request'},
    {'prompt':'A different actual user scene.'},{'duration_seconds':30}])
def test_each_distinct_request_gets_a_distinct_frozen_pair_identity(preview_binding,change):
    x=preview_binding;other=preview.build_pair(x['source'],x['profile'],x['accepted']['expected_profile_sha256'],
        {**x['accepted'],**change})
    assert other['approved_pair_id']!=x['pair']['approved_pair_id'] and other['pair_digest']!=x['pair']['pair_digest']


@pytest.mark.parametrize('marker',['campaign_pair','campaign_safety','engineering_comparison','engineering_critical','engineering_qualification'])
def test_dynamic_preview_cannot_double_as_a_scientific_or_engineering_preregistration(preview_binding,marker):
    x=preview_binding;x['row']['config'][marker]={'schema_version':'incompatible-scope'}
    with pytest.raises(ValueError):preview.validate_pair(x['row'],x['pair'])


@pytest.mark.parametrize('damage',['missing_marker','profile','profile_pin','request_identity','foreign_workspace',
    'gpu4','boolean_gpu','missing_uuid','invalid_uuid','reference','scientific_scope','evaluation_sample',
    'prompt_hash','command_hash','settings_hash','output_frames','native_frames','budget','quality','release'])
def test_mismatched_prompt_scope_native_controls_or_qualification_claim_never_validates(preview_binding,damage):
    x=preview_binding;row=x['row'];pair=x['pair'];marker=row['config']['private_video_preview']
    if damage=='missing_marker':row['config'].pop('private_video_preview')
    elif damage=='profile':marker['profile_id']='different-profile'
    elif damage=='profile_pin':marker['profile_sha256']='0'*64
    elif damage=='request_identity':row['request_id']='different-original-request'
    elif damage=='foreign_workspace':row['workspace_id']='workspaceB'
    elif damage=='gpu4':pair['runtime']['physical_device']=4
    elif damage=='boolean_gpu':pair['runtime']['physical_device']=False
    elif damage=='missing_uuid':pair['runtime'].pop('gpu_uuid')
    elif damage=='invalid_uuid':pair['runtime']['gpu_uuid']='GPU-invalid'
    elif damage=='reference':pair.update(reference_asset_id='unapproved-reference',reference_digest='0'*64)
    elif damage=='scientific_scope':pair['campaign_scope']={'schema_version':'cannot-alias-science'}
    elif damage=='evaluation_sample':pair['evaluation_sample']={'sample_id':'not-private'}
    elif damage=='prompt_hash':pair['prompt_digest']='0'*64
    elif damage=='command_hash':pair['command_digests']['candidate']='0'*64
    elif damage=='settings_hash':pair['settings_digest']='0'*64
    elif damage=='output_frames':pair['settings']['output_frames']=120
    elif damage=='native_frames':pair['settings']['native_frames']=121
    elif damage=='budget':pair['budgets']['max_execution_seconds']=999999
    elif damage=='quality':pair['quality_qualified']=True
    elif damage=='release':pair['release_qualified']=True
    with pytest.raises(ValueError):preview.validate_pair(row,pair)


@pytest.mark.parametrize('damage',['profile','epoch','profile_pin'])
def test_pair_construction_rejects_stale_or_foreign_client_consent(preview_binding,damage):
    x=preview_binding;accepted=deepcopy(x['accepted']);pin=accepted['expected_profile_sha256']
    if damage=='profile':accepted['profile_id']='different-profile'
    if damage=='epoch':accepted['expected_head_epoch']+=1
    if damage=='profile_pin':pin='0'*64
    with pytest.raises(ValueError):preview.build_pair(x['source'],x['profile'],pin,accepted)


@pytest.mark.parametrize('damage',['request_prompt','request_duration','request_profile_pin','pair_epoch','runtime_uuid'])
def test_scope_validation_binds_the_original_accepted_request_and_parent_runtime_snapshot(preview_binding,damage):
    """A consistent-looking descriptor must still match its original parent.

    This is a cheap structural boundary, not a substitute for068/actor/source
    authority. Those genuinely authenticated SQL paths remain separately tested.
    """
    from .db import digest
    x=preview_binding;row=x['row'];pair=x['pair'];accepted=row['config']['request']
    if damage=='request_prompt':accepted['prompt']='A different original user request.'
    elif damage=='request_duration':accepted['duration_seconds']=30
    elif damage=='request_profile_pin':accepted['expected_profile_sha256']='0'*64
    elif damage=='pair_epoch':pair['head_epoch']=3
    elif damage=='runtime_uuid':pair['runtime']['gpu_uuid']='GPU-65be4c86-ba09-d1e9-808c-982249492645'
    accepted['request_body_digest']=digest({k:v for k,v in accepted.items()if k!='request_body_digest'})
    with pytest.raises(ValueError):preview.validate_pair(row,pair)


@pytest.mark.parametrize('damage',['pair_commitment','command_schema','stage_controls'])
def test_opaque_pair_commitment_and_execution_description_cannot_be_relabelled(preview_binding,damage):
    from .db import digest
    x=preview_binding;pair=x['pair']
    if damage=='pair_commitment':pair['pair_digest']='0'*64
    elif damage=='command_schema':pair['command_schema_version']=1
    else:
        pair['settings']['stage_1_steps']=29
        pair['settings_digest']=digest(pair['settings'])
    with pytest.raises(ValueError):preview.validate_pair(x['row'],pair)
