import json
from pathlib import Path
from .test_publication_safety import actor,queued_fixture
from . import crypto,safety
from .db import transaction,jsonb
from infra.key_lifecycle import inventory


def test_key_inventory_includes_research_checkpoints_and_rotated_trace_spools(actor,monkeypatch,tmp_path):
    client,login,workspace=actor
    monkeypatch.setattr(safety,'scan',lambda *args,**kwargs:safety.Decision('allow','allowed','synthetic-key-v1','synthetic-scanner-v1',True))
    job=queued_fixture(client,login,workspace)
    before=inventory(log_root=tmp_path/'logs')['key_reference_counts']
    sealed=crypto.seal_json({'ok':True},context='synthetic-inventory');active=sealed['key_id']
    with transaction() as conn:conn.execute("INSERT INTO research_stages(job_id,stage_id,workspace_id,request_hash,pins,state,result_ciphertext) VALUES(%s,'plan',%s,%s,%s,'completed',%s)",(job['id'],workspace,'a'*64,jsonb({}),jsonb(sealed)))
    logs=tmp_path/'logs';logs.mkdir()
    for name in ('traces.enc','traces.enc.1'):(logs/name).write_text(json.dumps(sealed)+'\n')
    from . import config
    custody=config.DATA_ROOT/'registry-custody-drill';custody.mkdir(parents=True)
    source=tmp_path/'synthetic-custody.txt';source.write_text('Synthetic key custody only.')
    crypto.encrypt_file(source,custody/'archive.enc',context='synthetic-custody')
    after=inventory(log_root=logs)
    assert after['key_reference_counts'][active]==before.get(active,0)+4
    assert after['retained_encrypted_backups']==1
    assert after['invalid_encrypted_headers']==0
    (logs/'traces.enc.2').write_text('{truncated encrypted record')
    assert inventory(log_root=logs)['invalid_encrypted_headers']==1
