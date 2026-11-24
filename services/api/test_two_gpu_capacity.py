"""Real PostgreSQL lease races across logical pools sharing two physical GPUs.

Inputs are already-accepted synthetic envelopes. This suite never loads a model,
opens a GPU, calls a native runtime, or changes the live deployment database.
"""
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from copy import deepcopy
import threading
from unittest.mock import patch

from fastapi import HTTPException
import pytest

from . import capacity,jobs,worker
from .db import transaction,uid,jsonb
from .test_capacity import actor,pool,account,quote,admit,finish
from services.workers.gpu_policy import physical_device


@pytest.fixture(autouse=True)
def two_gpu_default(monkeypatch):
    monkeypatch.delenv('TULSHE_GPU_PROFILE',raising=False)


def gpu_job(route,mode='text',*,owner=None,pool_id=None,conditioning=None):
    owner=owner or account('team')
    old=quote(owner)
    q={**old,'id':uid('physical_quote'),'capability_id':uid('physical_cap'),
       'mode':mode,'model_id':'synthetic-'+route,'route':route,
       'environment_profile':'gpu-staging','parameters':{},
       'limits':{'max_input_tokens':8000,'max_output_tokens':64,
                 'max_model_input_tokens':4000,'max_model_output_tokens':512}}
    if pool_id:q['resource_pool_id']=pool_id
    if conditioning:
        q.update(conditioning={'target':conditioning},limits={'max_execution_seconds':600})
    with transaction() as conn:
        conn.execute('INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,%s,%s,%s,%s,%s)',
                     (q['id'],owner['workspace_id'],owner['user']['user_id'],owner['project_id'],jsonb(q),q['expires_at']))
    with patch.object(jobs,'validate_quote',lambda *_args,**_kwargs:q),patch('services.api.conditioning.validate_accepted',lambda *_args:None):
        return admit(owner,q)


def test_cross_pool_claim_race_leases_only_one_job_on_gpu_zero(pool):
    jobs_=[gpu_job('native-vllm-text'),gpu_job('wikipedia-qwen38-research','research_brief'),
           gpu_job('native-diffusers-image','image')]
    barrier=threading.Barrier(3)
    def compete(job):
        barrier.wait();return worker.claim(job_id=job['id'])
    with ThreadPoolExecutor(max_workers=3) as threads:claims=list(threads.map(compete,jobs_))
    claimed=[row for row in claims if row]
    assert len(claimed)==1 and claimed[0]['id']==jobs_[0]['id']
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM outbox WHERE done=false AND lease_until>now()').fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0
    assert all(worker.claim(job_id=row['id']) is None for row in jobs_[1:])


def test_two_physical_groups_claim_independently_and_cpu_is_unaffected(pool):
    text=gpu_job('native-vllm-text');speech=gpu_job('native-qwen3-tts','speech')
    assert worker.claim(job_id=text['id'])['id']==text['id']
    assert worker.claim(job_id=speech['id'])['id']==speech['id']
    assert worker.claim(job_id=gpu_job('native-diffusers-image','image')['id']) is None
    assert worker.claim(job_id=gpu_job('native-acestep-music','song')['id']) is None
    cpu=admit(account('team'))
    assert worker.claim(job_id=cpu['id'])['id']==cpu['id']
    with transaction() as conn:
        active=conn.execute('SELECT j.payload FROM outbox o JOIN jobs j ON j.id=o.job_id WHERE o.done=false AND o.lease_until>now()').fetchall()
        assert sorted(physical_device(row['payload']) for row in active if physical_device(row['payload']) is not None)==[0,4]


def test_old_conditioned_pool_does_not_place_media_on_flux_device(pool):
    conditioned=gpu_job('native-conditioned-video','video',pool_id='gpu-image',conditioning='kandinsky6-master-audio')
    speech=gpu_job('native-qwen3-tts','speech');text=gpu_job('native-vllm-text')
    claimed=worker.claim(job_id=conditioned['id'])
    assert claimed['payload']['resource_pool_id']=='gpu-image'
    assert physical_device(claimed['payload'])==4
    assert worker.claim(job_id=speech['id']) is None
    assert worker.claim(job_id=text['id'])['id']==text['id']
    finish(claimed)
    assert worker.claim(job_id=speech['id'])['id']==speech['id']


def test_expired_lease_recovery_fences_previous_owner_and_shared_pool(pool):
    text=gpu_job('native-vllm-text');image=gpu_job('native-diffusers-image','image')
    original=worker.claim(job_id=text['id'])
    with transaction() as conn:
        conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(text['id'],))
    recovered=worker.claim(job_id=text['id'])
    assert recovered['_lease_token']!=original['_lease_token']
    with transaction() as conn:assert worker._owns(conn,original) is False
    assert worker.claim(job_id=image['id']) is None
    finish(recovered)
    assert worker.claim(job_id=image['id'])['id']==image['id']


def test_expired_ineligible_logical_head_does_not_occupy_the_device(pool):
    text=gpu_job('native-vllm-text');old=worker.claim(job_id=text['id'])
    research=gpu_job('wikipedia-qwen38-research','research_brief')
    with transaction() as conn:
        conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(text['id'],))
        conn.execute("UPDATE resource_pools SET max_running_tokens=0 WHERE id='gpu-text'")
    assert worker.claim(job_id=research['id'])['id']==research['id']
    with transaction() as conn:assert worker._owns(conn,old) is False


def test_distinct_virtual_clock_offsets_cannot_starve_older_physical_head(pool):
    with transaction() as conn:
        conn.execute("UPDATE resource_pools SET virtual_time=1000000000 WHERE id='gpu-text'")
    text=gpu_job('native-vllm-text');research=gpu_job('wikipedia-qwen38-research','research_brief')
    with transaction() as conn:
        rows=conn.execute('SELECT job_id,virtual_finish FROM outbox ORDER BY created_at').fetchall()
        assert rows[0]['virtual_finish']>rows[1]['virtual_finish']
    assert worker.claim(job_id=research['id']) is None
    first=worker.claim(job_id=text['id']);assert first['id']==text['id']
    finish(first)
    assert worker.claim(job_id=research['id'])['id']==research['id']


def test_each_pool_retains_its_weighted_head_before_cross_pool_age_order(pool):
    first_text=gpu_job('native-vllm-text')
    research=gpu_job('wikipedia-qwen38-research','research_brief')
    weighted_text=gpu_job('native-vllm-text')
    with transaction() as conn:
        for job,value in [(first_text,10000),(research,50000),(weighted_text,1)]:
            conn.execute('UPDATE outbox SET virtual_finish=%s WHERE job_id=%s',(value,job['id']))
    assert worker.claim(job_id=first_text['id']) is None
    assert worker.claim(job_id=weighted_text['id']) is None
    first=worker.claim(job_id=research['id']);assert first['id']==research['id']
    finish(first)
    second=worker.claim(job_id=weighted_text['id']);assert second['id']==weighted_text['id']
    finish(second)
    assert worker.claim(job_id=first_text['id'])['id']==first_text['id']


def test_legacy_rows_without_capacity_are_backfilled_and_block_cross_pool_claim(pool):
    text=gpu_job('native-vllm-text');image=gpu_job('native-diffusers-image','image')
    with transaction() as conn:conn.execute('DELETE FROM job_capacity WHERE job_id=%s',(text['id'],))
    assert worker.claim(job_id=text['id'])['id']==text['id']
    assert worker.claim(job_id=image['id']) is None
    with transaction() as conn:
        assert conn.execute('SELECT pool_id FROM job_capacity WHERE job_id=%s',(text['id'],)).fetchone()['pool_id']=='gpu-text'


def test_existing_reservations_project_only_placement_while_legacy_backfill_keeps_limits(pool):
    stored=gpu_job('native-vllm-text');legacy=gpu_job('native-diffusers-image','image')
    with transaction() as conn:
        conn.execute('DELETE FROM job_capacity WHERE job_id=%s',(legacy['id'],))
        rows={row['id']:row for row in capacity.live_reservations(conn)}
        assert set(rows[stored['id']]['payload'])=={'route','environment_profile','resource_pool_id'}
        assert rows[stored['id']]['payload']['route']=='native-vllm-text'
        assert 'input' not in rows[stored['id']]['payload']
        assert rows[legacy['id']]['payload']['input']['prompt']=='Public synthetic capacity fixture.'
        assert rows[legacy['id']]['pool_id']=='gpu-image'


def test_misconfigured_gpu_policy_rejects_before_credit_hold(pool,monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE','unrestricted-gpus')
    with pytest.raises(HTTPException) as denied:gpu_job('native-vllm-text')
    assert denied.value.status_code==503 and denied.value.detail['code']=='capacity_unavailable'
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0


def test_only_explicit_legacy_profile_retains_three_independent_old_devices(pool,monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE','legacy-four-a100')
    jobs_=[gpu_job('native-vllm-text'),gpu_job('native-diffusers-image','image'),
           gpu_job('wikipedia-qwen38-research','research_brief')]
    claimed=[worker.claim(job_id=job['id']) for job in jobs_]
    assert all(claimed)
    assert [physical_device(row['payload']) for row in claimed]==[0,1,2]


def test_switch_marker_blocks_new_gpu_admission_before_wallet_or_outbox(pool):
    marker=capacity.maintenance_path(0);marker.parent.mkdir(parents=True,exist_ok=True)
    marker.write_text('{"owner":"synthetic-controller"}')
    with pytest.raises(HTTPException) as denied:gpu_job('native-vllm-text')
    assert denied.value.status_code==503 and denied.value.detail['code']=='capacity_unavailable'
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM outbox').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
    assert marker.read_text()=='{"owner":"synthetic-controller"}'
    other=gpu_job('native-qwen3-tts','speech')
    assert worker.claim(job_id=other['id'])['id']==other['id']


def test_switch_marker_fences_existing_claims_but_not_cpu_or_the_other_a100(pool):
    text=gpu_job('native-vllm-text');image=gpu_job('native-diffusers-image','image')
    speech=gpu_job('native-qwen3-tts','speech');cpu=admit(account('team'))
    marker=capacity.maintenance_path(0);marker.parent.mkdir(parents=True,exist_ok=True)
    marker.write_text('{"owner":"synthetic-controller"}')
    assert worker.claim(job_id=text['id']) is None
    assert worker.claim(job_id=image['id']) is None
    assert worker.claim(job_id=speech['id'])['id']==speech['id']
    assert worker.claim(job_id=cpu['id'])['id']==cpu['id']
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0
        assert conn.execute('SELECT attempts FROM outbox WHERE job_id=%s',(text['id'],)).fetchone()['attempts']==0
    marker.unlink()  # Only this synthetic fixture owns the marker.
    assert worker.claim(job_id=text['id'])['id']==text['id']


def test_broken_or_foreign_switch_marker_is_never_ignored_or_removed(pool,tmp_path):
    marker=capacity.maintenance_path(0);marker.parent.mkdir(parents=True,exist_ok=True)
    marker.symlink_to(tmp_path/'missing-owner-record')
    assert marker.exists() is False and marker.is_symlink()
    with pytest.raises(HTTPException) as denied:gpu_job('native-diffusers-image','image')
    assert denied.value.status_code==503 and marker.is_symlink()


def test_switch_marker_path_rejects_unallowlisted_devices(pool):
    from services.workers.gpu_policy import GPUProfileError
    for device in (1,2,3,True,'0'):
        with pytest.raises(GPUProfileError):capacity.maintenance_path(device)


def test_marker_publication_and_admission_serialize_on_the_same_pg_lock(pool):
    requested=threading.Event();original_check=capacity.check
    marker=capacity.maintenance_path(0);marker.parent.mkdir(parents=True,exist_ok=True)
    def announcing_check(conn,q):
        if q['route']=='native-vllm-text':requested.set()
        return original_check(conn,q)
    with patch.object(capacity,'check',announcing_check),ThreadPoolExecutor(max_workers=1) as threads:
        with transaction() as conn:
            capacity.lock(conn)
            marker.write_text('{"owner":"synthetic-controller"}')
            pending=threads.submit(gpu_job,'native-vllm-text')
            assert requested.wait(5)
            with pytest.raises(FutureTimeout):pending.result(timeout=.1)
        with pytest.raises(HTTPException) as denied:pending.result(timeout=10)
    assert denied.value.status_code==503
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0


def test_unreadable_maintenance_state_never_grants_gpu_admission(pool):
    class Unreadable:
        def lstat(self):raise PermissionError('Synthetic unreadable controller state')
    with patch.object(capacity,'maintenance_path',lambda _:Unreadable()):
        assert capacity.in_maintenance(0) is True
        with pytest.raises(HTTPException) as denied:gpu_job('native-vllm-text')
    assert denied.value.status_code==503


@pytest.mark.parametrize('name',['controller.poison','gpu1.lock.poison'])
def test_any_colocated_runtime_fault_rejects_new_holds_and_preserves_fence(pool,name):
    directory=capacity.config.DATA_ROOT/'two-a100/devices/0';directory.mkdir(parents=True)
    poison=directory/name;poison.write_text('synthetic retained fault evidence')
    with pytest.raises(HTTPException) as denied:gpu_job('native-vllm-text')
    assert denied.value.status_code==503 and poison.read_text()=='synthetic retained fault evidence'
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
    speech=gpu_job('native-qwen3-tts','speech')
    assert worker.claim(job_id=speech['id'])['id']==speech['id']


def test_physical_fault_blocks_previous_gpu_claim_but_not_cpu_or_other_device(pool):
    text=gpu_job('native-vllm-text');speech=gpu_job('native-qwen3-tts','speech')
    cpu=admit(account('team'))
    directory=capacity.config.DATA_ROOT/'two-a100/devices/0';directory.mkdir(parents=True)
    (directory/'controller.poison').write_text('retained')
    assert worker.claim(job_id=text['id']) is None
    assert worker.claim(job_id=speech['id'])['id']==speech['id']
    assert worker.claim(job_id=cpu['id'])['id']==cpu['id']


def test_unreadable_or_symlinked_physical_fence_directory_fails_closed(pool,tmp_path):
    directory=capacity.config.DATA_ROOT/'two-a100/devices/0';directory.parent.mkdir(parents=True)
    directory.symlink_to(tmp_path/'missing-fence-directory')
    assert capacity.device_unavailable(0) is True
    directory.unlink();directory.mkdir()
    def unreadable(_path):raise PermissionError('Synthetic fence directory unavailable')
    with patch.object(capacity.os,'scandir',unreadable):assert capacity.device_unavailable(0) is True


def catalog_fixture():
    common={'name':'Synthetic deployment fixture','label':'Synthetic deployment fixture','release_id':'fixture-v1',
            'model_id':'synthetic-model','mode':'text','readiness':'dev_ready','available':True,'qualified':False,
            'limits':{},'parameters':{},'external':False,'paid_only':False}
    return {'capabilities':[
        {**common,'id':'text-standard','route':'fixture-vllm','environment_profile':'cpu-dev'},
        {**common,'id':'text-qwen35-9b','route':'native-vllm-text','environment_profile':'gpu-staging'},
        {**common,'id':'speech-qwen3-06b','mode':'speech','route':'native-qwen3-tts','environment_profile':'gpu-staging'},
    ]}


@pytest.mark.parametrize('kind',['maintenance','fault'])
def test_catalog_and_auto_preview_never_advertise_a_maintained_or_faulted_device(pool,monkeypatch,kind):
    from . import operations
    monkeypatch.setattr(capacity.config,'PROFILE','cpu-dev')
    if kind=='maintenance':
        path=capacity.maintenance_path(0);path.parent.mkdir(parents=True);path.write_text('synthetic owner')
    else:
        directory=capacity.config.DATA_ROOT/'two-a100/devices/0';directory.mkdir(parents=True)
        (directory/'gpu1.lock.poison').write_text('synthetic fault from colocated image runtime')
    feed=catalog_fixture();original=deepcopy(feed)
    with transaction() as conn:filtered=operations.filter_capabilities(conn,feed)
    caps={cap['id']:cap for cap in filtered['capabilities']}
    assert caps['text-qwen35-9b']['available'] is False
    assert caps['text-qwen35-9b']['unavailable_code']=='route_unavailable'
    assert caps['text-standard']['available'] is True and caps['speech-qwen3-06b']['available'] is True
    text_options=[item for item in filtered['routing']['auto_routes'] if item['task_type']=='text']
    assert text_options and all(item['capability_id']=='text-standard' for item in text_options)
    assert feed==original


def test_catalog_bad_gpu_profile_disables_only_gpu_routes(pool,monkeypatch):
    from . import operations
    monkeypatch.setattr(capacity.config,'PROFILE','cpu-dev');monkeypatch.setenv('TULSHE_GPU_PROFILE','invalid-profile')
    with transaction() as conn:filtered=operations.filter_capabilities(conn,catalog_fixture())
    assert [cap['available'] for cap in filtered['capabilities']]==[True,False,False]


def test_unrelated_catalog_errors_are_not_hidden_as_gpu_unavailability(pool):
    from . import operations
    def broken(_device):raise RuntimeError('Synthetic unrelated internal failure')
    with patch.object(capacity,'device_unavailable',broken),transaction() as conn:
        with pytest.raises(RuntimeError,match='unrelated'):operations.filter_capabilities(conn,catalog_fixture())
