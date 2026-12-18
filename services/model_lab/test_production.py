"""CPU control-plane tests with synthetic tensor/receipt fixtures; no generation.

Fixture native/browser receipts below are not actual CUDA/browser evidence.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import struct

import pytest

from ml.ltx_lab import campaign
from services.workers.media.native import conditioned_ltx_profile as pins
from services.workers.media.native import story_ltx_binding as binding
from services.workers.media.native import story_video_runtime
from . import production as p


def write(path, value):
    path.write_bytes(p.packed(value)); path.chmod(0o600)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tensor_fixture(path):
    target = 'transformer_blocks.0.attn1.to_q'
    header = {f'diffusion_model.{target}.lora_{letter}.weight':
              {'dtype': 'F32', 'shape': shape, 'data_offsets': offsets}
              for letter,shape,offsets in [('A',[4,2],[0,32]),('B',[2,4],[32,64])]}
    raw_header = p.packed(header); raw_header += b' ' * (-len(raw_header) % 8)
    path.write_bytes(struct.pack('<Q',len(raw_header)) + raw_header + struct.pack('<16f', *[.1]*16))
    path.chmod(0o600)
    return target, hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def native(tmp_path, monkeypatch):
    training = tmp_path/'training'; training.mkdir(mode=0o700)
    target, adapter_sha = tensor_fixture(training/'adapter_model.safetensors')
    recipe = campaign.recipe()
    adapter = {'schema_version': 'ltx-kubric-adapter-v1', 'base': pins.snapshot_manifest(),
        'dataset_digest': 'a'*64, 'config_digest': 'b'*64, 'records_digest': 'c'*64,
        'recipe_digest': p.digest(recipe), 'adapter_sha256': adapter_sha, 'recipe': recipe,
        'targets': [target], 'format': 'upstream-Comfy-diffusion_model-lora_A-B-weight',
        'alpha': 4, 'adapter_scale': 1., 'quality_qualified': False, 'public_release_approved': False}
    manifest_sha = write(training/'adapter.json', adapter)
    result = {'schema_version': 'ltx-kubric-training-result-v1', 'state': 'completed',
        'dataset_id': campaign.DATASET_ID, 'dataset_digest': 'a'*64, 'config_digest': 'b'*64,
        'records_digest': 'c'*64, 'recipe_digest': adapter['recipe_digest'], 'adapter_sha256': adapter_sha,
        'physical_device': 4, 'physical_uuid': 'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
        'training': {'updates': 2, 'optimizer_steps': 2, 'grad_norms': [.01,.02], 'adapter_delta_l2': .05},
        'artifacts': [{'role': role, 'path': name, 'sha256': sha, 'size_bytes': (training/name).stat().st_size}
            for role,name,sha in [('adapter','adapter_model.safetensors',adapter_sha),('adapter-manifest','adapter.json',manifest_sha)]]}
    result_sha = write(training/'result.json',result)
    intent = {'schema_version': 'tulshe-ltx-campaign-probe-intent-v1', 'native_action_id': 'fixture-no-cuda',
        'dataset_digest': 'a'*64, 'config_digest': 'b'*64, 'image_digest': 'sha256:'+'d'*64,
        'executor_digest': 'e'*64, 'engine_digest': 'f'*64, 'base_revision': pins.UPSTREAM_REVISION,
        'device': 4, 'gpu_uuid': result['physical_uuid']}
    intent_sha = write(tmp_path/'intent.json',intent)
    receipt = {**intent, 'schema_version': 'tulshe-ltx-campaign-probe-receipt-v1', 'status': 'completed',
        'intent_sha256': intent_sha, 'result_sha256': result_sha,
        'qualification': {'adapter_sha256': adapter_sha, 'updates': 2, 'all_finite': True,
                          'grad_norms': [.01,.02], 'adapter_delta_l2': .05},
        'custody': {'mutex_held_through_cuda_drain': True, 'drain_confirmed': True, 'prior_profile_restored': True}}
    write(tmp_path/'receipt.json',receipt)
    models = tmp_path/'models'; source = tmp_path/'source'; source.mkdir(mode=0o700)
    for relative in pins.COMPONENT_FILES.values():
        path = models/relative; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(b'CPU fixture, not base weights')
    profile = {'capability_id':'video-ltx25','model_path':str(models),'source_path':str(source),
        'checkpoint_digest':pins.CHECKPOINT_DIGEST,'component_files':deepcopy(pins.COMPONENT_FILES),
        'max_execution_seconds':10800,'runtime_image_digest':'sha256:'+'9'*64}
    # This test uses fake base files and never executes the generated command.
    verified = []; monkeypatch.setattr(story_video_runtime,'verify_snapshot',lambda profile: verified.append(profile))
    outputs = tmp_path/'outputs'; outputs.mkdir(mode=0o700)
    return {'store':tmp_path/'store','training':training,'intent':tmp_path/'intent.json','receipt':tmp_path/'receipt.json',
        'adapter_sha':adapter_sha,'adapter':adapter,'result':result,'receipt_value':receipt,
        'profile':profile,'outputs':outputs,'verified':verified}


def approve(native):
    return p.approve_private_adapter(native['store'],native['training'],native['intent'],native['receipt'],
        workspace_id='workspaceA',campaign_id='campaignA',dataset_digest='a'*64,config_digest='b'*64,
        runtime_image_digest=native['profile']['runtime_image_digest'])


def pair(native, **changes):
    approve(native)
    arguments = {'workspace_id':'workspaceA','campaign_id':'campaignA','profile':native['profile'],
        'prompt':'A fixed synthetic object; the camera moves left.',
        'parameters':{'resolution':'480p','aspect_ratio':'16:9','duration_seconds':2,'seed':42},'output_root':native['outputs']}
    arguments.update(changes)
    return p.build_pair(native['store'],native['adapter_sha'],**arguments)


def test_private_registration_copies_real_bytes_but_never_qualifies_quality(native):
    record = approve(native)
    path, resolved = p.resolve_private_adapter(native['store'],native['adapter_sha'],workspace_id='workspaceA',campaign_id='campaignA')
    assert path.read_bytes() == (native['training']/'adapter_model.safetensors').read_bytes()
    assert resolved == record and record['private_evaluation_only'] is True
    assert not record['native_serving_qualified'] and not record['quality_qualified'] and not record['public_release_approved']
    assert approve(native) == record


@pytest.mark.parametrize('workspace,campaign_id',[('workspaceB','campaignA'),('workspaceA','campaignB'),('../workspaceA','campaignA')])
def test_resolution_cannot_cross_workspace_campaign_or_path(native,workspace,campaign_id):
    approve(native)
    with pytest.raises((ValueError,OSError)):
        p.resolve_private_adapter(native['store'],native['adapter_sha'],workspace_id=workspace,campaign_id=campaign_id)


def test_modified_and_symlinked_adapter_rejected_before_command(native):
    approve(native); path,_ = p.resolve_private_adapter(native['store'],native['adapter_sha'],workspace_id='workspaceA',campaign_id='campaignA')
    path.write_bytes(path.read_bytes()[:-4]+b'BAD!')
    with pytest.raises(ValueError,match='CHANGED'): pair(native)
    path.unlink(); path.symlink_to(native['training']/'adapter_model.safetensors')
    with pytest.raises(ValueError,match='PRIVATE_FILE'): p.resolve_private_adapter(native['store'],native['adapter_sha'],workspace_id='workspaceA',campaign_id='campaignA')


@pytest.mark.parametrize('mutation',[
    lambda receipt: receipt.update(result_sha256='0'*64),
    lambda receipt: receipt.update(config_digest='0'*64),
    lambda receipt: receipt.update(device=0),
    lambda receipt: receipt['qualification'].update(adapter_sha256='0'*64),
    lambda receipt: receipt['custody'].update(drain_confirmed=False),
    lambda receipt: receipt['custody'].update(prior_profile_restored=False),
])
def test_unrelated_or_undrained_native_receipts_cannot_approve(native,mutation):
    receipt = deepcopy(native['receipt_value']); mutation(receipt); write(native['receipt'],receipt)
    with pytest.raises(ValueError): approve(native)
    assert not native['store'].exists()


@pytest.mark.parametrize('change',[{'alpha':8},{'adapter_scale':True},{'format':'pickle'},{'recipe':{'rank':8}}])
def test_adapter_format_rank_and_scale_are_checked_without_loading_code(native,change):
    manifest = {**native['adapter'],**change}
    with pytest.raises(ValueError): p.inspect_adapter(native['training']/'adapter_model.safetensors',manifest)


def test_pair_commands_match_production_and_differ_only_by_additional_adapter(native):
    value = pair(native,prompt='--lora /this/is/literal/prompt-data')
    a,b = value['commands']['baseline'],value['commands']['candidate']
    assert '--prompt=--lora /this/is/literal/prompt-data' in a
    assert a[:4] == ['/opt/ltx/bin/python','-m','services.workers.media.native.story_ltx_worker','ti2vid']
    assert '--lora' not in a and b.count('--lora') == 1
    candidate_without_adapter = b[:-3]
    assert p.normalized_command_digest(a) == p.normalized_command_digest(candidate_without_adapter)
    assert b[-1] == '1.0' and '--distilled-lora' in a and '--refine-audio' not in a
    assert a[a.index('--num-inference-steps')+1] == '30' and a[a.index('--num-frames')+1] == '49'
    assert value['settings']['native_frames'] == 49 and value['settings']['output_frames'] == 48
    assert value['settings']['geometry']['native_width'] == 896 and value['settings']['geometry']['width'] == 854
    assert value['settings']['refine_audio'] is False and len(native['verified']) == 1
    assert not value['native_execution_verified'] and not value['browser_verified'] and not value['quality_qualified']


def test_reference_hash_and_user_parameter_scope_enforced(native,tmp_path):
    from PIL import Image
    reference = tmp_path/'reference.png'; Image.new('RGB',(64,64),'blue').save(reference); reference.chmod(0o600)
    with pytest.raises(ValueError,match='REFERENCE_CHANGED'): pair(native,reference_path=reference,reference_sha256='0'*64)
    value = pair(native,reference_path=reference,reference_sha256=hashlib.sha256(reference.read_bytes()).hexdigest())
    assert '--image' in value['commands']['baseline'] and '--image' in value['commands']['candidate']
    with pytest.raises(Exception): pair(native,parameters={'resolution':'480p','aspect_ratio':'16:9','duration_seconds':2,'adapter_path':'/unapproved'})


def test_existing_outputs_are_not_overwritten_and_runtime_change_blocks(native):
    value = pair(native); output = Path(value['outputs']['baseline']); output.write_bytes(b'existing completed request'); output.chmod(0o600)
    with pytest.raises(ValueError,match='EXISTING_OUTPUT'): pair(native)
    output.unlink(); changed = {**native['profile'],'runtime_image_digest':'sha256:'+'8'*64}
    with pytest.raises(ValueError,match='RUNTIME_CHANGED'): pair(native,profile=changed)


def test_standalone_private_generation_rechecks_base_before_native_dispatch(native,monkeypatch):
    approve(native)
    candidate = p.PrivateAdapterBinding(native['profile'],store=native['store'],adapter_sha256=native['adapter_sha'],
        workspace_id='workspaceA',campaign_id='campaignA',output_root=native['outputs'])
    def deny(profile): raise ValueError('base/source snapshot no longer matches')
    monkeypatch.setattr(story_video_runtime,'verify_snapshot',deny)
    monkeypatch.setattr(binding.NativeLTXStoryBinding,'generate',lambda *a,**k:pytest.fail('Unverified base reached native dispatch'))
    with pytest.raises(ValueError,match='snapshot'):
        candidate.generate('Synthetic prompt',{'duration_seconds':2},native['outputs']/'candidate.mp4')


def test_changed_binding_source_invalidates_private_approval(native,monkeypatch):
    approve(native); monkeypatch.setattr(p,'source_digest',lambda:'0'*64)
    with pytest.raises(ValueError,match='APPROVAL_CHANGED'):
        p.resolve_private_adapter(native['store'],native['adapter_sha'],workspace_id='workspaceA',campaign_id='campaignA')


def completed_fixtures(native):
    """Simulated canonical/browser records exercise bindings, not real evidence."""
    value = pair(native); folder = Path(value['outputs']['baseline']).parent; proofs = {}; canonical = {}
    for variant in ['baseline','candidate']:
        output = folder/(variant+'.mp4'); output.write_bytes(b'CPU fixture, not an MP4.'*100); output.chmod(0o600)
        output_sha = hashlib.sha256(output.read_bytes()).hexdigest()
        body = {'request_id':variant+'-request','pair_digest':value['digest'],'variant':variant}
        capture_sha = write(folder/(variant+'.browser.json'),{'method':'POST','url_path':value['canonical_browser_endpoint'],'body':body})
        proof = {'schema_version':p.SCHEMA+'-execution','state':'completed','browser_request_id':body['request_id'],
            'browser_capture_sha256':capture_sha,'request_body_digest':p.digest(body),'canonical_job_id':variant+'-job',
            'pair_digest':value['digest'],'variant':variant,'settings_digest':value['settings_digest'],
            'prompt_digest':value['prompt_digest'],'reference_digest':value['reference_digest'],
            'adapter_sha256':value['adapter_sha256'] if variant=='candidate' else None,
            'runtime_image_digest':value['runtime_image_digest'],'binding_source_digest':value['binding_source_digest'],
            'native_execution_verified':True,'native_process_drained':True,'argv':value['commands'][variant],
            'output_sha256':output_sha,'output_size_bytes':output.stat().st_size}
        path = folder/(variant+'.proof.json'); write(path,proof); proofs[variant] = path
        canonical[variant+'-job'] = {**proof,'id':variant+'-job','workspace_id':'workspaceA','internal_purpose':'model_lab_production','request_id':body['request_id']}
    def decoder(path,*args,**kwargs):
        return {'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'codec':'h264+aac','frame_count':48,'decode_sandbox':{'full_decode':True}}
    return value,folder,proofs,canonical,decoder


def test_fixture_completed_pair_never_qualifies_quality_or_release(native):
    value,folder,proofs,canonical,decoder = completed_fixtures(native)
    result = p.validate_completed_pair(folder/'pair.json',proofs,canonical_job_lookup=lambda workspace,job:canonical[job],output_validator=decoder)
    assert len(result['outputs']) == 2 and not result['quality_qualified'] and not result['release_qualified']


@pytest.mark.parametrize('mutation',['missing_job','wrong_workspace','changed_settings','no_decode','changed_mp4','wrong_browser','changed_command'])
def test_incomplete_mismatched_or_tampered_pair_rejected(native,mutation):
    value,folder,proofs,canonical,decoder = completed_fixtures(native)
    proof = json.loads(proofs['candidate'].read_bytes())
    if mutation=='missing_job': canonical['candidate-job'] = None
    if mutation=='wrong_workspace': canonical['candidate-job']['workspace_id'] = 'workspaceB'
    if mutation=='changed_settings': proof['settings_digest'] = '0'*64
    if mutation=='no_decode': decoder = lambda *a,**k:{'decode_sandbox':{'full_decode':False}}
    if mutation=='changed_mp4': (folder/'candidate.mp4').write_bytes(b'changed'*300)
    if mutation=='wrong_browser': (folder/'candidate.browser.json').write_text('{}')
    if mutation=='changed_command': proof['argv'][proof['argv'].index('--num-inference-steps')+1] = '8'
    write(proofs['candidate'],proof)
    with pytest.raises(ValueError):
        p.validate_completed_pair(folder/'pair.json',proofs,canonical_job_lookup=lambda workspace,job:canonical[job],output_validator=decoder)
