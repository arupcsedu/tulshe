"""Pure selected-device contracts; no GPU, DB or provider calls."""
import pytest
from . import model_lab_production as production

RUNTIME={'runtime_image_digest':'sha256:'+'a'*64,'executor_digest':'b'*64,'source_digest':'c'*64}
UUID='GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f'

def test_legacy_and_explicit_selected_device():
 assert production.runtime_device(RUNTIME)==4
 for device in (0,4):assert production.runtime_device({**RUNTIME,'physical_device':device,'gpu_uuid':UUID})==device

@pytest.mark.parametrize('extra',[{'physical_device':False,'gpu_uuid':UUID},{'physical_device':1,'gpu_uuid':UUID},{'physical_device':0},{'gpu_uuid':UUID},{'physical_device':0,'gpu_uuid':'wrong'},{'physical_device':0,'gpu_uuid':UUID,'extra':True}])
def test_partial_or_relabelled_runtime_rejected(extra):
 with pytest.raises(ValueError):production.runtime_device({**RUNTIME,**extra})


def test_private_agent_capability_is_frozen_and_pilot_default_preserved():
 from . import model_lab as lab
 legacy={'operation':'production_evaluation','config':{}}
 assert lab.agent_capability(legacy)=='text-qwen38-27b-64k-bf16'
 private={'operation':'production_evaluation','config':{'agent_capability_id':'text-qwen35-9b'}}
 assert lab.agent_route_valid(private,{'capability_id':'text-qwen35-9b','route':'native-vllm-text','mode':'text'})
 assert not lab.agent_route_valid(private,{'capability_id':'text-qwen38-27b-64k-bf16','route':'native-sglang-text-64k-bf16','mode':'text'})
 assert not lab.agent_route_valid(private,{'capability_id':'text-qwen35-9b','route':'fixture-vllm','mode':'text'})
 with pytest.raises(ValueError):lab.agent_capability({'operation':'lora','config':{'agent_capability_id':'text-qwen35-9b'}})
