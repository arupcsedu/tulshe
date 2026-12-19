"""Pure placement controls; no GPU, database or model calls."""
from copy import deepcopy
import pytest
from .gpu_policy import physical_device,GPUProfileError


def private_zero():
    context={'experiment_id':'lab-private','config_sha256':'a'*64,'campaign_id':'campaign-one',
             'head_epoch':1,'pair_digest':'b'*64,'variant':'candidate','native_action_id':'native-one',
             'native_attempt_id':'attempt-one','parent_lease_token':'lease-one','parent_worker_id':'worker-one',
             'physical_device':0}
    return {'route':'native-story-video','resource_pool_id':'gpu-image','internal_purpose':'model_lab_production',
            'model_lab_production_context':context}


def test_explicit_private_parent_can_target_zero_while_public_and_legacy_stay_four():
    assert physical_device(private_zero())==0
    assert physical_device({'route':'native-story-video','resource_pool_id':'gpu-media'})==4
    assert physical_device({'route':'native-story-video','resource_pool_id':'gpu-media','internal_purpose':'model_lab_production'})==4


@pytest.mark.parametrize('mutation',['public','missing-context','missing-device','bool-device','other-device','bad-epoch',
                                    'missing-action','bad-pair','unknown-key','wrong-pool','bad-variant'])
def test_zero_is_not_a_public_device_override_or_partial_context(mutation):
    value=private_zero();context=value['model_lab_production_context']
    if mutation=='public':value.pop('internal_purpose')
    elif mutation=='missing-context':value.pop('model_lab_production_context')
    elif mutation=='missing-device':context.pop('physical_device')
    elif mutation=='bool-device':context['physical_device']=False
    elif mutation=='other-device':context['physical_device']=4
    elif mutation=='bad-epoch':context['head_epoch']=True
    elif mutation=='missing-action':context.pop('native_action_id')
    elif mutation=='bad-pair':context['pair_digest']='not-a-digest'
    elif mutation=='unknown-key':context['override']=True
    elif mutation=='wrong-pool':value['resource_pool_id']='gpu-media'
    else:context['variant']='other'
    with pytest.raises(GPUProfileError):physical_device(value)


def test_context_and_payload_are_not_changed_by_placement():
    value=private_zero();before=deepcopy(value)
    assert physical_device(value)==0 and value==before
