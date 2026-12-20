"""Typed local reports can exceed default bounds without changing other readers."""
import hashlib
import json
import pytest
from .model_lab_curriculum import _private_record


def test_explicit_report_limit_preserves_default_and_hashes_complete_bytes(tmp_path):
    path=tmp_path/'large-report.json'
    payload={'synthetic_padding':'x'*(5*1024**2)}
    raw=json.dumps(payload).encode();path.write_bytes(raw);path.chmod(0o600)
    with pytest.raises(ValueError,match='PRIVATE_PROOF_FILE'):_private_record(path)
    assert _private_record(path,maximum=8*1024**2)==(payload,hashlib.sha256(raw).hexdigest())
    path.chmod(0o644)
    with pytest.raises(ValueError,match='PRIVATE_PROOF_FILE'):_private_record(path,maximum=8*1024**2)


@pytest.mark.parametrize('limit',[True,0,-1,64*1024**2+1,float('inf')])
def test_invalid_or_unbounded_reader_limit_is_refused_before_open(tmp_path,limit):
    with pytest.raises(ValueError,match='PRIVATE_PROOF_LIMIT'):_private_record(tmp_path/'absent',maximum=limit)
