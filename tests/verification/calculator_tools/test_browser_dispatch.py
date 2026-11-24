"""Actual admission between fixture remap and relay cannot escape its CPU queue."""
import asyncio
from contextlib import closing
import json
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict,make_conninfo
import pytest


def test_admission_after_remap_waits_for_its_owned_queue_and_old_unfiltered_relay_fails(monkeypatch,tmp_path,record_property):
    base=os.environ.get('TULSHE_VERIFY_DATABASE_URL')
    if not base or not os.environ.get('TULSHE_VERIFY_TEMPORAL_ADDRESS'):
        pytest.skip('Explicit owned PostgreSQL and Temporal verification services required')
    settings=conninfo_to_dict(base)
    assert settings.get('host') in {'127.0.0.1','localhost'} and settings.get('port')!='55432'
    from services.api import config,crypto,db
    from services.api.seed import seed
    from services.api.main import app
    from services.worker_control import temporal_worker
    from .browser import relay_fixture_once,temporal_address
    schema='qa_calculator_dispatch_'+uuid4().hex
    with psycopg.connect(base,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(base,options='-csearch_path='+schema))
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path/'data');monkeypatch.setattr(config,'PROFILE','cpu-dev')
    for name in ['TEXT','SGLANG_TEXT','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:
        monkeypatch.setenv('TULSHE_'+name+'_ENABLED','0')
    for key,value in {'TULSHE_CALCULATOR_ENABLED':'0','TULSHE_CALCULATOR_FIXTURE_ENABLED':'1',
        'TULSHE_FIXED_JSON_FIXTURE_ENABLED':'0','TULSHE_SAFETY_MODE':'development',
        'TULSHE_WRITER_FENCE_REQUIRED':'0','TULSHE_OBJECT_ENCRYPTION':'0','TULSHE_DECODE_MODE':'disabled',
        'CUDA_VISIBLE_DEVICES':'','NVIDIA_VISIBLE_DEVICES':'void','TULSHE_GPU_PROFILE':'two-a100'}.items():monkeypatch.setenv(key,value)
    keys=tmp_path/'keys.json';crypto.create_keyring(keys);monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(keys))
    evidence={'scope':'Actual PG/API admission and actual SDK workflow queue history only; no worker/inference or fabricated refund.'}
    try:
        seed()
        with closing(TestClient(app)) as api:
            login=api.post('/v1/auth/dev-session',json={'user_id':'user_alice'});assert login.status_code==200
            api.headers.update({'Authorization':'Bearer '+login.json()['token'],'X-Workspace-ID':'workspace_alpha'})
            project=api.post('/v1/projects',json={'name':'Isolated browser dispatch regression'}).json()['id']
            def admit():
                quote=api.post('/v1/quotes',json={'project_id':project,'capability_id':'text-standard',
                    'input':{'prompt':'Pure synthetic calculator admission; never execute inference.'},'parameters':{'tool_preset':'calculator-v1'}})
                assert quote.status_code==201,quote.text
                job=api.post('/v1/jobs',json={'quote_id':quote.json()['id']},headers={'Idempotency-Key':uuid4().hex})
                assert job.status_code==202,job.text
                return job.json()['id']
            async def exercise():
                from google.protobuf.duration_pb2 import Duration
                from temporalio.client import Client
                from temporalio.api.enums.v1 import EventType
                from temporalio.api.workflowservice.v1 import RegisterNamespaceRequest,DescribeNamespaceRequest
                # CI also runs a default-namespace interactive worker. The
                # former unfiltered relay is deliberately exercised below, so
                # unique queues alone cannot isolate its negative control.
                namespace='qa-calculator-dispatch-'+uuid4().hex
                control=await Client.connect(temporal_address())
                await control.workflow_service.register_namespace(RegisterNamespaceRequest(
                    namespace=namespace,workflow_execution_retention_period=Duration(seconds=86400)))
                description=await control.workflow_service.describe_namespace(DescribeNamespaceRequest(namespace=namespace))
                assert description.namespace_info.name==namespace
                client=await Client.connect(temporal_address(),namespace=namespace);owned=[]
                assert client.namespace==namespace and client.namespace!='default'
                evidence['temporal_namespace']=namespace
                evidence['namespace_registration_verified']=True
                queue='qa-calculator-browser-'+uuid4().hex[:24]
                async def history_queue(ident):
                    history=await client.get_workflow_handle('tulshe-'+ident).fetch_history()
                    assert not any(event.event_type==EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED for event in history.events)
                    return next(event.workflow_execution_started_event_attributes.task_queue.name for event in history.events
                        if event.event_type==EventType.EVENT_TYPE_WORKFLOW_EXECUTION_STARTED)
                try:
                    admitted=[]
                    async def arrive():admitted.append(admit())
                    # No row exists at remap time. A real API admission commits
                    # between remap and relay and must await the next remap.
                    assert await relay_fixture_once(client,queue,after_remap=arrive) is None
                    first=admitted[0]
                    with db.transaction() as conn:
                        row=conn.execute('SELECT workflow_id,task_queue,attempts FROM outbox WHERE job_id=%s',(first,)).fetchone()
                    assert row=={'workflow_id':None,'task_queue':'interactive','attempts':0}
                    owned.append(first)
                    assert await relay_fixture_once(client,queue)==first
                    actual=await history_queue(first);assert actual=='tulshe-'+queue
                    evidence['fixed_workflow']={'job_id':first,'workflow_id':'tulshe-'+first,
                        'namespace':namespace,'task_queue':actual,'waited_until_next_remap':True}

                    # Negative control executes the former unrestricted relay
                    # across the same real admission boundary. Its SDK history
                    # violates the owned-queue contract. Both workflows remain
                    # in the private namespace, where no worker can consume it.
                    with db.transaction() as conn:
                        conn.execute('UPDATE outbox SET task_queue=%s WHERE workflow_id IS NULL AND done=false',(queue,))
                    second=admit();owned.append(second)
                    assert await temporal_worker.relay_once(client)
                    old=await history_queue(second);assert old=='tulshe-interactive'
                    with pytest.raises(AssertionError):assert old=='tulshe-'+queue
                    evidence['old_unfiltered_workflow']={'job_id':second,'workflow_id':'tulshe-'+second,
                        'namespace':namespace,'task_queue':old,'owned_queue_contract_rejected':True}
                finally:
                    assert client.namespace==namespace and namespace.startswith('qa-calculator-dispatch-')
                    for ident in owned:
                        handle=client.get_workflow_handle('tulshe-'+ident)
                        if (await handle.describe()).close_time is None:
                            await handle.terminate(reason='Exact owned synthetic dispatch regression disposal; no inference ran')
                        assert (await handle.describe()).close_time is not None
                    evidence['exact_owned_workflows_closed']=True
            asyncio.run(exercise())
            with db.transaction() as conn:
                assert conn.execute('SELECT count(*) AS n FROM inference_attempts').fetchone()['n']==0
                assert conn.execute("SELECT count(*) AS n FROM journals WHERE operation_id LIKE 'settle:%'").fetchone()['n']==0
                assert conn.execute('SELECT sum(held) AS n FROM credit_lots').fetchone()['n']==40
            evidence.update(inference_attempts=0,settlements=0,held_before_disposable_schema_removal=40)
    finally:
        with psycopg.connect(base,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
        evidence['disposable_schema_removed']=True
        (tmp_path/'dispatch-evidence.json').write_text(json.dumps(evidence,indent=2)+'\n')
        for key,value in evidence.items():record_property(key,json.dumps(value,sort_keys=True))
