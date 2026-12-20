"""Local original JSON and inert dispatcher seams; no approvals/native/DB."""
from contextlib import contextmanager
import hashlib
import json
from types import SimpleNamespace

import pytest

from tools import ltx_grounded_campaign as cli
from services.api import db,model_lab_grounded_qualification as physical,model_lab_perceived_qualification as perceived
from services.api import model_lab_campaign_evidence as evidence
from services.api import model_lab_perceived_plans as plans


@pytest.mark.parametrize('selector',[None,'perceived_camera_v1','unknown'])
@pytest.mark.parametrize('operation',['preregister','record-plan'])
def test_preregistration_selector_is_explicit_and_unknown_never_opens_database(tmp_path,monkeypatch,selector,operation):
    tmp_path.chmod(0o700)
    value={'campaign_id':'synthetic-campaign','workspace_id':'synthetic-workspace','operator_id':'synthetic-operator',
        'head_epoch':1,'payload':{'synthetic':'not actual native/profile permission'}}
    if selector is not None:value['method_protocol']=selector
    source=tmp_path/'original.json';raw=json.dumps(value).encode();source.write_bytes(raw);source.chmod(0o600)
    output=tmp_path/'output.json';calls=[]
    @contextmanager
    def transaction():
        calls.append('database-seam')
        yield SimpleNamespace(execute=lambda *_:SimpleNamespace(fetchone=lambda:None))
    monkeypatch.setattr(db,'transaction',transaction)
    monkeypatch.setattr(physical.core,'_operator_campaign',lambda *_:{'head_epoch':1})
    monkeypatch.setattr(evidence,'_authority',lambda:({},'a'*64))
    def stub(name):
        def run(*_):calls.append(name);return {'synthetic_dispatch':name,'qualified':False}
        return run
    monkeypatch.setattr(physical,'preregister',stub('physical'))
    monkeypatch.setattr(perceived,'preregister',stub('perceived'))
    monkeypatch.setattr(plans,'record',stub('plan-custody'))
    arguments=[operation,'--input',str(source),'--expected-sha256',hashlib.sha256(raw).hexdigest(),'--output',str(output)]
    if selector=='unknown' or operation=='record-plan'and selector is None:
        with pytest.raises(ValueError,match='EXPLICIT_'):cli.main(arguments)
        assert not calls and not output.exists()
    else:
        cli.main(arguments)
        assert calls==['database-seam','plan-custody'if operation=='record-plan'else'perceived'if selector else'physical']
        assert json.loads(output.read_bytes())['qualified']is False
        assert not output.stat().st_mode&0o077
