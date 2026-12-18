"""Disposable PostgreSQL API authority/idempotency tests; no model or GPU."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import os
import zipfile
import pytest
from psycopg.conninfo import conninfo_to_dict
from .test_operations import environment
from . import db, model_lab_api, model_lab_curriculum as curriculum_api


@pytest.fixture(autouse=True)
def owned_boundary():
    supplied = os.getenv('DATABASE_URL')
    if not supplied: pytest.skip('Run through explicit disposable owned_postgres custody.')
    value = conninfo_to_dict(supplied)
    assert value.get('host') == '127.0.0.1' and value.get('port') not in {None, '', '5432', '55432'}
    assert value.get('user') == value.get('dbname') == 'cpu_qa'


@pytest.fixture
def owned(environment):
    environment['client'].app.include_router(model_lab_api.router)
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','operator','editor')")
    return environment


def create(env, key='campaign-one', dataset='kubric5d-tiny-v1', **extra):
    return env['client'].post('/v1/model-lab/curriculum/campaigns',
        headers={**env['headers']('operator'), 'Idempotency-Key': key},
        json={'request_id': key, 'dataset_id': dataset, **extra})


def listing(env, user='operator', workspace='workspaceA'):
    return env['client'].get('/v1/model-lab/curriculum', headers=env['headers'](user, workspace))


def test_member_can_read_but_only_current_strong_authenticated_staff_can_setup(owned):
    response = listing(owned, 'owner')
    assert response.status_code == 200 and response.json()['authorization']['can_setup'] is False
    assert response.json()['schema_version'] == 'ltx-model-lab-curriculum-v1'
    denied = owned['client'].post('/v1/model-lab/curriculum/campaigns', headers={**owned['headers'](), 'Idempotency-Key': 'denied'}, json={'request_id': 'denied', 'dataset_id': 'kubric5d-tiny-v1'})
    assert denied.status_code == 403
    assert create(owned).status_code == 201
    with db.transaction() as conn: conn.execute("UPDATE session_stepups SET expires_at=now() WHERE token_hash IN(SELECT token_hash FROM sessions WHERE user_id='operator')")
    assert create(owned).status_code == 403


def test_later_stages_locked_and_no_setup_schedules_jobs(owned):
    response = listing(owned).json(); assert [s['locked'] for s in response['stages']] == [False, True, True, True]
    assert response['policy']['devices'] == [0, 4]
    assert all(t['status'] == 'pending' for s in response['stages'] for t in s['techniques'])
    for dataset in ['multiface-subset-v1', 'dl3dv-selected-v1', 'finevideo-subset-v1']:
        assert create(owned, key=dataset, dataset=dataset).status_code == 409
    response = create(owned); assert response.status_code == 201 and response.json()['state'] == 'planned'
    with db.transaction() as conn:
        for table in ['jobs', 'model_lab_experiments', 'model_lab_native_actions']:
            assert conn.execute('SELECT count(*) AS n FROM '+table).fetchone()['n'] == 0


def test_setup_exact_replay_and_conflicting_request(owned):
    first = create(owned); second = create(owned)
    assert first.status_code == second.status_code == 201 and first.json()['id'] == second.json()['id']
    assert create(owned, dataset='multiface-subset-v1').status_code == 409
    assert create(owned, key='another-request').status_code == 409
    state = listing(owned).json()['stages'][0]['campaign']
    assert state['request_id'] == 'campaign-one' and state['config_sha256'] == first.json()['config_sha256']


def test_concurrent_setup_produces_one_immutable_campaign(owned):
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: create(owned), range(4)))
    assert all(r.status_code == 201 for r in responses)
    assert len({r.json()['id'] for r in responses}) == 1
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) AS n FROM model_lab_campaigns').fetchone()['n'] == 1


@pytest.mark.parametrize('extra', [{'state': 'closed'}, {'path': '/etc/passwd'}, {'release_qualified': True}, {'devices': [1, 2]}, {'dataset_id': ['not-a-string']}])
def test_caller_cannot_supply_status_path_authority_or_unknown_fields(owned, extra):
    body = {'request_id': 'bad', 'dataset_id': 'kubric5d-tiny-v1', **extra}
    response = owned['client'].post('/v1/model-lab/curriculum/campaigns', headers={**owned['headers']('operator'), 'Idempotency-Key': 'bad'}, json=body)
    assert response.status_code == 422


def test_workspace_listing_does_not_expose_foreign_campaign(owned):
    first = create(owned).json()
    assert listing(owned, 'other', 'workspaceB').json()['stages'][0]['campaign'] is None
    response = owned['client'].post('/v1/model-lab/curriculum/campaigns/'+first['id']+'/imports', headers={**owned['headers']('other', 'workspaceB'), 'Idempotency-Key': 'import'}, json={'request_id': 'import', 'import_id': 'a'*64})
    assert response.status_code in {403, 404}


def test_database_refuses_campaign_and_receipt_rewrite(owned):
    ident = create(owned).json()['id']
    for mutation in ["UPDATE model_lab_campaigns SET policy='{}' WHERE id=%s", "DELETE FROM model_lab_campaigns WHERE id=%s"]:
        with pytest.raises(Exception), db.transaction() as conn: conn.execute(mutation, (ident,))
    with db.transaction() as conn:
        conn.execute("INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256) VALUES('fixture',%s,'dataset_import','import','importer','{}',%s)", (ident, 'a'*64))
    with pytest.raises(Exception), db.transaction() as conn: conn.execute("UPDATE model_lab_curriculum_receipts SET content='{}' WHERE id='fixture'")


def test_import_route_never_accepts_caller_manifest_or_path(owned):
    ident = create(owned).json()['id']
    for extra in [{'manifest': {'status': 'validated'}}, {'root': '/tmp'}, {'status': 'verified'}]:
        response = owned['client'].post('/v1/model-lab/curriculum/campaigns/'+ident+'/imports', headers={**owned['headers']('operator'), 'Idempotency-Key': 'import'}, json={'request_id': 'import', 'import_id': 'a'*64, **extra})
        assert response.status_code == 422


def test_completion_and_release_routes_do_not_exist(owned):
    ident = create(owned).json()['id']
    for action in ['complete', 'close', 'release', 'receipts', 'techniques']:
        response = owned['client'].post('/v1/model-lab/curriculum/campaigns/'+ident+'/'+action, headers=owned['headers']('operator'), json={'status': 'verified'})
        assert response.status_code == 404


def imported_fixture(env):
    """Synthetic importer stub exercises control-plane validation, not media."""
    from ml.ltx_lab import kubric
    manifest = {'schema_version': 'tulshe-kubric5d-import-v1', 'dataset_id': 'kubric5d-tiny-v1',
        'import_id': 'a'*64, 'manifest_digest': 'b'*64, 'status': 'validated',
        'source': {'license': 'CC-BY-4.0', 'sha256': 'c'*64},
        'splits': {name: {'groups': groups, 'records': groups*16, 'sha256': 'd'*64, 'records_file': '/private/sealed/path'}
                   for name, groups in [('train',70), ('validation',15), ('test',15)]},
        'validation': {'all_media_decoded': True, 'all_camera_arrays_valid': True,
                       'group_disjoint': True, 'exact_media_duplicates_across_splits': 0}}
    calls = []
    def verify(root, ident):
        calls.append((root, ident)); return deepcopy(manifest)
    env['monkeypatch'].setattr(kubric, 'verify_import', verify)
    return manifest, calls


def import_request(env, ident, key='import-one', import_id='a'*64):
    return env['client'].post('/v1/model-lab/curriculum/campaigns/'+ident+'/imports',
        headers={**env['headers']('operator'), 'Idempotency-Key': key},
        json={'request_id': key, 'import_id': import_id})


def test_server_verified_import_is_bound_idempotent_and_private(owned):
    _, calls = imported_fixture(owned); ident = create(owned).json()['id']
    response = import_request(owned, ident)
    assert response.status_code == 200, response.text
    public = response.json()
    assert public['state'] == 'data_ready' and public['dataset_manifest_digest'] == 'b'*64
    assert public['dataset_counts']['train']['groups'] == 70
    assert '/private/sealed/path' not in response.text and not public['matrix_complete']
    assert [p['id'] for p in public['prerequisites'] if p['status']=='completed'] == ['dataset_import']
    assert import_request(owned, ident).status_code == 200 and len(calls) == 1
    assert import_request(owned, ident, import_id='f'*64).status_code == 409
    assert listing(owned).json()['stages'][1]['locked'] is True


def test_unverified_or_replaced_import_does_not_change_campaign(owned):
    from ml.ltx_lab import kubric
    manifest, _ = imported_fixture(owned); ident = create(owned).json()['id']
    manifest['validation']['group_disjoint'] = False
    owned['monkeypatch'].setattr(kubric, 'verify_import', lambda *args: deepcopy(manifest))
    assert import_request(owned, ident).status_code == 409
    assert listing(owned).json()['stages'][0]['campaign']['state'] == 'planned'
    assert import_request(owned, ident, import_id='f'*64).status_code == 409


def profile_fixture(env):
    intent = {'schema_version': 'tulshe-ltx-campaign-probe-intent-v1',
        'dataset_digest': 'b'*64, 'config_digest': 'c'*64, 'image_digest': 'sha256:'+'d'*64,
        'executor_digest': 'e'*64, 'engine_digest': 'f'*64,
        'base_revision': '49b093a39c19169a8a81721dcc541e07e945232f',
        'device': 4, 'gpu_uuid': 'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee', 'native_action_id': 'fixture-no-native-work'}
    intent_path = env['tmp']/'profile-intent.json'; raw = json.dumps(intent,sort_keys=True,separators=(',',':')).encode()
    intent_path.write_bytes(raw); intent_path.chmod(0o600)
    proof = {**intent, 'schema_version': 'tulshe-ltx-campaign-probe-receipt-v1', 'status': 'completed',
        'intent_sha256': hashlib.sha256(raw).hexdigest(),
        'qualification': {'updates': 2, 'trainable_parameters': 100, 'adapter_sha256': 'a'*64,
            'adapter_delta_l2': .01, 'grad_norms': [.01,.02], 'all_finite': True},
        'measurements': {'elapsed_seconds': 1.0, 'peak_vram_bytes': 1024},
        'custody': {'mutex_held_through_cuda_drain': True, 'drain_confirmed': True, 'prior_profile_restored': True}}
    return intent_path, env['tmp']/'profile-receipt.json', proof


def register_profile(env, ident, intent, path, proof):
    path.write_text(json.dumps(proof)); path.chmod(0o600)
    with db.transaction() as conn:
        return curriculum_api.register_native_profile_from_files(conn,ident,intent,path,workspace_id='workspaceA',operator_id='operator')


def test_trusted_native_profile_metadata_never_completes_matrix_or_admits_training(owned):
    from fastapi import HTTPException
    imported_fixture(owned); ident = create(owned).json()['id']; assert import_request(owned,ident).status_code == 200
    intent, path, proof = profile_fixture(owned)
    public = register_profile(owned,ident,intent,path,proof)
    assert public['state'] == 'data_ready' and not public['matrix_complete'] and not public['release_qualified']
    assert next(p for p in public['prerequisites'] if p['id']=='resource_profile')['status'] == 'completed'
    assert register_profile(owned,ident,intent,path,proof)['id'] == ident
    assert listing(owned).json()['policy']['native_training_admitted'] is False
    with pytest.raises(HTTPException) as rejected, db.transaction() as conn:
        curriculum_api.require_training_ready(conn,ident,workspace_id='workspaceA',comparison_id='S00',
            dataset_digest='b'*64,matrix_digest='c'*64,recipe_digest='d'*64)
    assert rejected.value.status_code == 409 and rejected.value.detail['code'] == 'model_lab_campaign_unqualified'


@pytest.mark.parametrize('mutation', [
    lambda proof: proof.update(device=0),
    lambda proof: proof.update(dataset_digest='f'*64),
    lambda proof: proof.update(intent_sha256='f'*64),
    lambda proof: proof['qualification'].update(adapter_delta_l2=0),
    lambda proof: proof['qualification'].update(grad_norms=[0,.01]),
    lambda proof: proof['custody'].update(drain_confirmed=False),
    lambda proof: proof['custody'].update(prior_profile_restored=False),
    lambda proof: proof['measurements'].update(peak_vram_bytes=100*1024**3),
])
def test_incomplete_unrelated_or_undrained_native_profile_rejected(owned,mutation):
    from fastapi import HTTPException
    imported_fixture(owned); ident = create(owned).json()['id']; import_request(owned,ident)
    intent, path, proof = profile_fixture(owned); mutation(proof)
    with pytest.raises(HTTPException): register_profile(owned,ident,intent,path,proof)
    assert next(p for p in listing(owned).json()['stages'][0]['prerequisites'] if p['id']=='resource_profile')['status'] == 'pending'


def test_native_profile_private_file_rules(owned):
    intent, path, proof = profile_fixture(owned)
    assert curriculum_api._private_record(intent)[0]['device'] == 4
    intent.chmod(0o644)
    with pytest.raises(ValueError): curriculum_api._private_record(intent)
    intent.chmod(0o600); path.symlink_to(intent)
    with pytest.raises(ValueError): curriculum_api._private_record(path)


def review_packet_fixture(env, *, dataset_digest='b'*64, pin=True):
    """Synthetic source-review ZIP; it contains no human approval or test media."""
    from services.model_lab import review_packets
    root = env['tmp']/'dataset-review'; root.mkdir(mode=0o700)
    env['monkeypatch'].setenv('TULSHE_KUBRIC_DATA_ROOT',str(root))
    folder = root/review_packets.NAME; folder.mkdir(mode=0o700)
    raw = b'Synthetic validation-source review fixture; no human verdict.'
    payloads = {'README.txt':raw,'NOTICE.md':b'Synthetic attribution fixture.',
        'Licenses/CC-BY-4.0.txt':b'Synthetic license fixture.','source-provenance.json':b'{}'}
    files = {name:{'size_bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()} for name,content in payloads.items()}
    notices = {}
    for key,name in [('attribution','NOTICE.md'),('license','Licenses/CC-BY-4.0.txt'),('provenance','source-provenance.json')]:
        notices.update({key+'_path':name,key+'_sha256':files[name]['sha256']})
    packet = {'schema_version':'kubric-camera-caption-review-packet-v1',
        'dataset_manifest_digest':dataset_digest,'source_split':'validation_only',
        'test_examples':0,'human_verdicts_supplied':0,'examples':1,'review_windows':2,
        'files':files,'notices':notices}
    packet['packet_digest'] = db.digest(packet)
    metadata = json.dumps(packet,sort_keys=True,separators=(',',':')).encode()
    (folder/'packet.json').write_bytes(metadata); (folder/'packet.json').chmod(0o600)
    archive = root/(review_packets.NAME+'.zip')
    with zipfile.ZipFile(archive,'w') as zipped:
        zipped.writestr('packet.json',metadata)
        for name,content in payloads.items(): zipped.writestr(name,content)
    archive.chmod(0o600)
    if pin and dataset_digest=='b'*64:
        with db.transaction()as conn:
            current=conn.execute("SELECT campaign_id FROM model_lab_curriculum_heads WHERE workspace_id='workspaceA'AND dataset_id='kubric5d-tiny-v1'").fetchone()
            curriculum_api.pin_review_packet_for_campaign(conn,current['campaign_id'],workspace_id='workspaceA',operator_id='operator',
                expected_packet_digest=packet['packet_digest'],expected_zip_sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
    return root,archive


def test_review_packet_requires_authentication_and_verified_import(owned):
    ident = create(owned).json()['id']; url = '/v1/model-lab/curriculum/campaigns/'+ident+'/review-packet'
    assert owned['client'].get(url).status_code == 401
    assert owned['client'].get(url,headers=owned['headers']('operator')).status_code == 404
    assert listing(owned).json()['stages'][0]['campaign']['review_packet'] is None


def test_verified_source_packet_is_private_scoped_download_without_approval(owned):
    imported_fixture(owned); ident = create(owned).json()['id']; import_request(owned,ident)
    _,archive = review_packet_fixture(owned)
    url = '/v1/model-lab/curriculum/campaigns/'+ident+'/review-packet'
    response = owned['client'].get(url,headers=owned['headers']('owner'))
    assert response.status_code == 200 and response.content == archive.read_bytes()
    assert response.headers['content-type'] == 'application/zip'
    assert response.headers['cache-control'] == 'private, no-store'
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['content-disposition'].startswith('attachment; filename="review-packet-camera-v3.zip"')
    assert response.headers['etag'] == '"'+hashlib.sha256(response.content).hexdigest()+'"'
    public = listing(owned).json()['stages'][0]['campaign']; summary = public['review_packet']
    assert summary['url'] == url and summary['sha256'] == hashlib.sha256(response.content).hexdigest()
    assert summary['human_reviews'] == 0 and not public['release_qualified'] and not public['matrix_complete']
    assert owned['client'].get(url,headers=owned['headers']('other','workspaceB')).status_code == 404
    assert listing(owned,'other','workspaceB').json()['stages'][0]['campaign'] is None


@pytest.mark.parametrize('mutation',['corrupt_zip','wrong_dataset','changed_metadata','symlink_zip'])
def test_corrupt_unmatched_or_symlinked_source_packet_is_unavailable(owned,mutation):
    imported_fixture(owned); ident = create(owned).json()['id']; import_request(owned,ident)
    root,archive = review_packet_fixture(owned,dataset_digest='f'*64 if mutation=='wrong_dataset' else 'b'*64)
    if mutation!='wrong_dataset':
        with db.transaction()as conn:
            row=curriculum_api._find(conn,ident,'workspaceA');archive=curriculum_api._packet_cache(row,row['bound_packet_sha'])
    if mutation=='corrupt_zip': archive.write_bytes(b'Invalid synthetic ZIP')
    if mutation=='changed_metadata': archive.write_bytes(b'Corrupt pinned packet metadata')
    if mutation=='symlink_zip':
        target=owned['tmp']/'outside.zip'; target.write_bytes(archive.read_bytes()); target.chmod(0o600)
        archive.unlink(); archive.symlink_to(target)
    response = owned['client'].get('/v1/model-lab/curriculum/campaigns/'+ident+'/review-packet',headers=owned['headers']('operator'))
    assert response.status_code == 404
    assert listing(owned).json()['stages'][0]['campaign']['review_packet'] is None


def failed_camera_report_fixture(env, *, mutate=None):
    """Synthetic negative diagnostic receipt with current evaluator/policy pins."""
    from pathlib import Path
    from ml.ltx_lab import kubric_evaluation as scorer, spec
    report = {'schema_version':scorer.METHOD,'method_id':scorer.METHOD,
        'dataset_manifest_digest':'b'*64,'evaluator_source_sha256':spec.file_sha(Path(scorer.__file__)),
        'policy':deepcopy(scorer.POLICY),'policy_digest':scorer.digest(scorer.POLICY),
        'partial_run':False,'source_split':'validation_only','test_records_used':0,'physical_gpu_use':[],
        'qualification':{'qualified':False},
        'assessment':{'assessment':{kind:{'n_scene_groups':8,'coverage':.6,'pose_success':.4,'type_direction_accuracy':.35}
            for kind in ['known_intrinsics','assumed_intrinsics']}}}
    if mutate: mutate(report)
    report['report_digest'] = scorer.digest(report)
    path = env['tmp']/'failed-camera-diagnostic.json'
    path.write_bytes(scorer.packed(report)); path.chmod(0o600)
    return path


def register_diagnostic(env, campaign_id, path, *, operator='operator', workspace='workspaceA'):
    with db.transaction() as conn:
        return curriculum_api.register_camera_diagnostic_from_file(conn,campaign_id,path,
            workspace_id=workspace,operator_id=operator)


def test_registered_negative_camera_diagnostic_blocks_stage_without_completing_techniques(owned):
    imported_fixture(owned); ident = create(owned).json()['id']; import_request(owned,ident)
    path = failed_camera_report_fixture(owned)
    result = register_diagnostic(owned,ident,path)
    assert result['state'] == 'blocked' and not result['closed'] and not result['release_qualified']
    assert all(t['status']=='pending' and t['completed_comparisons']==0 for t in result['techniques'])
    prerequisite = next(p for p in result['prerequisites'] if p['id']=='metric_qualification')
    assert prerequisite['status']=='blocked' and 'failed qualification' in prerequisite['reason']
    public = listing(owned).json()
    assert public['stages'][1]['locked'] is True and public['stages'][0]['status']=='blocked'
    assert not public['policy']['native_training_admitted']
    assert register_diagnostic(owned,ident,path)['id']==ident
    with db.transaction() as conn:
        receipts = conn.execute("SELECT content FROM model_lab_curriculum_receipts WHERE campaign_id=%s AND kind='metric_qualification'",(ident,)).fetchall()
        assert len(receipts)==1 and receipts[0]['content']['qualified'] is False
        assert conn.execute("SELECT count(*) n FROM audit WHERE resource_id=%s AND action='model_lab.camera_diagnostic_failed'",(ident,)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0


@pytest.mark.parametrize('mutation',[
    lambda report: report.update(dataset_manifest_digest='f'*64),
    lambda report: report.update(evaluator_source_sha256='f'*64),
    lambda report: report['qualification'].update(qualified=True),
    lambda report: report.update(partial_run=True),
    lambda report: report.update(source_split='test'),
    lambda report: report.update(test_records_used=1),
    lambda report: report.update(physical_gpu_use=[4]),
    lambda report: report.update(policy_digest='f'*64),
    lambda report: report['assessment']['assessment']['known_intrinsics'].update(n_scene_groups=1),
])
def test_wrong_dataset_source_unfinished_or_test_based_diagnostic_is_rejected(owned,mutation):
    from fastapi import HTTPException
    imported_fixture(owned); ident = create(owned).json()['id']; import_request(owned,ident)
    path = failed_camera_report_fixture(owned,mutate=mutation)
    with pytest.raises(HTTPException) as rejected:
        register_diagnostic(owned,ident,path)
    assert rejected.value.status_code==409 and rejected.value.detail['code']=='model_lab_diagnostic_unverified'
    state = listing(owned).json()['stages'][0]['campaign']
    assert state['state']=='data_ready' and all(t['status']=='pending' for t in state['techniques'])
    assert next(p for p in state['prerequisites'] if p['id']=='metric_qualification')['status']=='pending'
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM model_lab_curriculum_receipts WHERE campaign_id=%s AND kind='metric_qualification'",(ident,)).fetchone()['n']==0


def test_failed_diagnostic_needs_import_and_current_scoped_staff_operator(owned):
    from fastapi import HTTPException
    ident = create(owned).json()['id']; path = failed_camera_report_fixture(owned)
    with pytest.raises(HTTPException) as missing: register_diagnostic(owned,ident,path)
    assert missing.value.detail['code']=='model_lab_import_required'
    imported_fixture(owned); import_request(owned,ident)
    with pytest.raises(HTTPException) as denied: register_diagnostic(owned,ident,path,operator='owner')
    assert denied.value.status_code==403
    with pytest.raises(HTTPException) as foreign: register_diagnostic(owned,ident,path,workspace='workspaceB')
    assert foreign.value.status_code==404
