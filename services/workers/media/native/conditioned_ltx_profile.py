"""One reviewed LTX2.5 BF16 audio-driven profile, separate from old adapters.

These are immutable public file identities, not a readiness or quality claim.
The operator must stage and hash the complete snapshot before enabling a cell.
"""
from copy import deepcopy
import hashlib
import json
import re

TARGET='ltx25-audio'
CAPABILITY_ID='video-ltx25-audio'
PROFILE_ID='ltx25-audio-v1'
MODEL_ID='Lightricks/LTX-2.5'
UPSTREAM_REVISION='49b093a39c19169a8a81721dcc541e07e945232f'
NATIVE_SOURCE_REVISION='f0f2f8607189c78a72420b2b63cb1975b5eca179'
RELEASE_ID='ltx25-a2v-49b093a3-native-v1'
PORT=18119
PHYSICAL_DEVICE=4
RESOURCE_POOL_ID='gpu-image'
PRICE_CREDITS=225
MAX_EXECUTION_SECONDS=3000
WIDTH=768
HEIGHT=512
FRAME_COUNT=121
FRAME_RATE=24
INFERENCE_STEPS=30
COMPONENT_FILES={
    'transformer':'diffusion_models/ltx-2.5-22b-dev-transformer-bf16.safetensors',
    'text_encoder':'text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors',
    'video_vae':'vae/ltx-2.5-video-vae-bf16.safetensors',
    'audio_vae':'vae/ltx-2.5-audio-vae-bf16.safetensors',
    'spatial_upsampler':'latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors',
    'distilled_lora':'loras/ltx-2.5-22b-distilled-lora-450-bf16.safetensors',
}
_FILE_PINS={
    'transformer':(42018190584,'792a2bad501ca03262c0bc2ce7a2949e85b142ce18e30894aad5bc849c8e7584'),
    'text_encoder':(26263858182,'ef7243612fdae7a75cb4d5cee9433e81380675fb6c213bd98ae74a9cd16561d1'),
    'video_vae':(1472223346,'847e14ca7f3355debca0cea4eaa24ac0fbcdf0061da054ac89ca638a869ddba3'),
    'audio_vae':(364866540,'c52733d37f6a7fb7949c3dc0fb468c6cb2169e4d836983a73babb9f0d54837a5'),
    'spatial_upsampler':(995778752,'eb5a71fe4068ee87ccdb1c3aa635e547ca76bd2d30ae20ae889f2c325c0677e8'),
    'distilled_lora':(8899889568,'86370bbf79a9eb4edaa158907e2b48a5188fe4c5dc8ce30c7eb8f2f131a9bbf5'),
}
FILES=sorted([{'path':path,'sha256':_FILE_PINS[key][1],'size_bytes':_FILE_PINS[key][0]}
              for key,path in COMPONENT_FILES.items()],key=lambda row:row['path'])
CHECKPOINT_DIGEST=hashlib.sha256(json.dumps(FILES,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def profile():
    return {'id':CAPABILITY_ID,'release_id':RELEASE_ID,'checkpoint_digest':CHECKPOINT_DIGEST,
            'port':PORT,'master_audio':'required','price_credits':PRICE_CREDITS}

def snapshot_manifest():
    return {'model_id':MODEL_ID,'upstream_revision':UPSTREAM_REVISION,
            'checkpoint_digest':CHECKPOINT_DIGEST,'files':deepcopy(FILES)}

def health_fields():
    return {'ready':True,'target':TARGET,'capability_id':CAPABILITY_ID,'model_id':MODEL_ID,
            'upstream_revision':UPSTREAM_REVISION,'release_id':RELEASE_ID,
            'checkpoint_digest':CHECKPOINT_DIGEST,'qualified':False,'synthetic':False,
            'environment_profile':'gpu-staging','resource_pool_id':RESOURCE_POOL_ID,
            'physical_device':PHYSICAL_DEVICE,'max_execution_seconds':MAX_EXECUTION_SECONDS,
            'native_source_revision':NATIVE_SOURCE_REVISION,'width':WIDTH,'height':HEIGHT,
            'frame_count':FRAME_COUNT,'frame_rate':FRAME_RATE}

def health_matches(value,pins=None):
    """Require actual exact native health; booleans cannot stand in for numbers."""
    if type(value)is not dict:return False
    expected=health_fields()
    if pins is not None:
        if type(pins)is not dict or set(pins)-{'model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest','upstream_revision'}:return False
        if any(key in expected and expected[key]!=item for key,item in pins.items()):return False
        expected.update(pins)
    if not all(type(value.get(key))is type(item)and value[key]==item for key,item in expected.items()):return False
    return (isinstance(value.get('adapter_digest'),str)and re.fullmatch('[0-9a-f]{64}',value['adapter_digest'])is not None
            and isinstance(value.get('runtime_image_digest'),str)and re.fullmatch('sha256:[0-9a-f]{64}',value['runtime_image_digest'])is not None)
