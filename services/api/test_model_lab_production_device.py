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
