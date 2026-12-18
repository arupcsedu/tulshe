"""Disposable PostgreSQL source-review tests; synthetic packet, no human verdicts."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import zipfile
import pytest
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned_boundary, owned, create, imported_fixture, import_request, listing
from . import crypto, db
from . import model_lab_curriculum as curriculum_api
from services.model_lab import review_packets


@pytest.fixture
def source(owned):
    env=owned;imported_fixture(env);campaign=create(env).json()['id'];assert import_request(env,campaign).status_code==200
    root=env['tmp']/'source-review-data';root.mkdir(mode=0o700);folder=root/review_packets.NAME;folder.mkdir(mode=0o700)
    env['monkeypatch'].setenv('TULSHE_KUBRIC_DATA_ROOT',str(root))
    selected=['scn'+str(index).zfill(5)+'-cam00'for index in range(12)]
    items=[{'sample_id':sample,'frames':frames,'reviewer_id':'','source_accessible':'','caption_supported':'',
        'camera_label_supported':'','timing_policy_understood':'','object_motion_confounded':'',
        'factual_corrections':'','notes':'','decision':None}for sample in selected for frames in [17,49]]
    form={'schema_version':'kubric-camera-caption-review-v1','reviewer_id':None,'reviewer_attestation':None,
          'reviewed_at':None,'dataset_manifest_digest':'b'*64,'items':items,'overall_decision':None}
    files={'review-blank.json':json.dumps(form).encode(),'NOTICE.md':b'Synthetic source attribution fixture',
        'Licenses/CC-BY-4.0.txt':b'Synthetic license fixture','source-provenance.json':b'{}'}
    inventory={name:{'sha256':hashlib.sha256(raw).hexdigest(),'size_bytes':len(raw)}for name,raw in files.items()}
    packet={'schema_version':'kubric-camera-caption-review-packet-v1','dataset_manifest_digest':'b'*64,
        'source_split':'validation_only','test_examples':0,'human_verdicts_supplied':0,'examples':12,'review_windows':24,
        'selected_sample_ids':selected,'files':inventory,
        'notices':{key+suffix:value for key,name in [('attribution','NOTICE.md'),('license','Licenses/CC-BY-4.0.txt'),('provenance','source-provenance.json')]
            for suffix,value in [('_path',name),('_sha256',inventory[name]['sha256'])]}}
    packet['packet_digest']=db.digest(packet)
    metadata=json.dumps(packet,sort_keys=True,separators=(',',':')).encode()
    (folder/'packet.json').write_bytes(metadata);(folder/'packet.json').chmod(0o600)
    archive=root/(review_packets.NAME+'.zip')
    with zipfile.ZipFile(archive,'w')as zipped:
        zipped.writestr('packet.json',metadata)
        for name,raw in files.items():zipped.writestr(name,raw)
    archive.chmod(0o600)
    with db.transaction()as conn:
        curriculum_api.pin_review_packet_for_campaign(conn,campaign,workspace_id='workspaceA',operator_id='operator',
            expected_packet_digest=packet['packet_digest'],expected_zip_sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
        row=curriculum_api._find(conn,campaign,'workspaceA');bound_archive=curriculum_api._packet_cache(row,row['bound_packet_sha'])
    completed=deepcopy(items)
    for item in completed:
        for key in ['source_accessible','caption_supported','camera_label_supported','timing_policy_understood']:item[key]='yes'
        item.update(object_motion_confounded='no',decision='approve',notes='Private source assessment fixture only.')
    body={'request_id':'source-review-one','packet_digest':packet['packet_digest'],
          'reviewer_attestation':'I personally reviewed these source windows. This is a synthetic test attestation.',
          'overall_decision':'approve','items':completed}
    return {'env':env,'campaign':campaign,'body':body,'root':root,'archive':archive,'bound_archive':bound_archive,
            'url':'/v1/model-lab/curriculum/campaigns/'+campaign+'/source-reviews'}


def submit(fixture,*,user='owner',body=None,key='source-review-one'):
    env=fixture['env']
    return env['client'].post(fixture['url'],headers={**env['headers'](user),'Idempotency-Key':key,'Content-Type':'application/json'},
        content=json.dumps(body if body is not None else fixture['body'],ensure_ascii=True))


def summary(fixture,user='owner'):
    env=fixture['env'];return env['client'].get(fixture['url'],headers=env['headers'](user))


def test_nonstaff_owner_submits_encrypted_source_review_without_qualifying_anything(source):
    response=submit(source);assert response.status_code==201,response.text
    public=response.json();assert public['counts']=={'total':1,'approve':1,'reject':0,'needs_correction':0}
    assert public['own_review']['request_id']=='source-review-one'and public['own_review']['packet_digest']==source['body']['packet_digest']
    assert public['automatic_qualification']is False and public['authorization']['can_submit']is False
    assert source['body']['reviewer_attestation']not in response.text and 'Private source assessment'not in response.text
    with db.transaction()as conn:
        row=conn.execute('SELECT * FROM model_lab_source_reviews').fetchone()
        assert row['reviewer_id']=='owner'and row['item_count']==24 and 'Private source assessment'not in str(row)
        assessment=crypto.open_json(row['assessment_ciphertext'],context='model-lab-source-review:'+row['id'])
        assert assessment['reviewer_id']=='owner'and all(item['reviewer_id']=='owner'for item in assessment['items'])
        assert assessment['reviewer_attestation']==source['body']['reviewer_attestation']
        assert conn.execute("SELECT count(*) n FROM model_lab_curriculum_receipts WHERE kind!='dataset_import'").fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
    stage=listing(source['env']).json()['stages'][0]
    assert all(t['status']=='pending'for t in stage['techniques'])and not stage['campaign']['release_qualified']


def test_operator_cannot_self_review_but_can_see_explanation(source):
    assert submit(source,user='operator').status_code==403
    public=summary(source,'operator').json()
    assert public['authorization']['can_submit']is False and public['authorization']['reason_code']=='independent_source_reviewer_required'
    assert public['counts']['total']==0 and public['own_review']is None


@pytest.mark.parametrize('role',['admin','editor'])
def test_independent_normal_admin_and_editor_can_submit_their_own_review(source,role):
    with db.transaction()as conn:conn.execute('INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,%s)',('workspaceA','other',role))
    assert submit(source,user='other').status_code==201


def test_expired_stepup_and_viewer_role_cannot_submit(source):
    with db.transaction()as conn:conn.execute("UPDATE session_stepups SET expires_at=now()WHERE token_hash IN(SELECT token_hash FROM sessions WHERE user_id='owner')")
    assert submit(source).status_code==403
    assert summary(source).json()['authorization']['reason_code']=='step_up_required'
    with db.transaction()as conn:conn.execute("INSERT INTO memberships(workspace_id,user_id,role)VALUES('workspaceA','other','viewer')")
    assert submit(source,user='other').status_code==403
    assert summary(source,'other').json()['authorization']['reason_code']=='permission_denied'


def test_get_and_post_are_authenticated_and_workspace_scoped(source):
    env=source['env'];assert env['client'].get(source['url']).status_code==401
    assert env['client'].post(source['url'],json=source['body']).status_code==401
    foreign=env['headers']('other','workspaceB')
    assert env['client'].get(source['url'],headers=foreign).status_code==404
    assert env['client'].post(source['url'],headers={**foreign,'Idempotency-Key':'foreign'},json=source['body']).status_code==404


def test_summary_never_exposes_another_reviewers_identity_request_or_notes(source):
    assert submit(source).status_code==201
    with db.transaction()as conn:conn.execute("INSERT INTO memberships(workspace_id,user_id,role)VALUES('workspaceA','other','editor')")
    response=summary(source,'other');public=response.json()
    assert public['counts']['total']==1 and public['own_review']is None and public['authorization']['can_submit']is True
    assert 'source-review-one'not in response.text and 'reviewer_id'not in response.text
    assert 'Private source assessment'not in response.text


def test_exact_replay_and_lost_ack_recovery_are_idempotent(source):
    first=submit(source);second=submit(source)
    assert first.status_code==second.status_code==201 and first.json()['own_review']==second.json()['own_review']
    recovered=summary(source).json()['own_review'];assert recovered['request_id']=='source-review-one'
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM model_lab_source_reviews').fetchone()['n']==1
        assert conn.execute("SELECT count(*) n FROM audit WHERE action='model_lab.source_review_recorded'").fetchone()['n']==1
    changed=deepcopy(source['body']);changed['items'][0]['notes']='Different private source assessment.'
    assert submit(source,body=changed).status_code==409
    changed=deepcopy(source['body']);changed['request_id']='another-review'
    assert submit(source,body=changed,key='another-review').status_code==409


def test_concurrent_submissions_make_one_immutable_source_review(source):
    with ThreadPoolExecutor(max_workers=4)as pool:responses=list(pool.map(lambda _:submit(source),range(4)))
    assert all(r.status_code==201 for r in responses)and len({r.json()['own_review']['id']for r in responses})==1
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM model_lab_source_reviews').fetchone()['n']==1


@pytest.mark.parametrize('mutation,status',[
    (lambda body:body.update(packet_digest='0'*64),409),
    (lambda body:body['items'][0].update(sample_id='scn99999-cam00'),409),
    (lambda body:body['items'].pop(),422),
    (lambda body:body['items'][0].update(frames=True),422),
    (lambda body:body['items'][0].update(frames=25),422),
    (lambda body:body['items'][0].update(reviewer_id='operator'),422),
    (lambda body:body.update(reviewer_id='operator'),422),
    (lambda body:body.update(reviewer_attestation=True),422),
    (lambda body:body['items'][0].update(path='/etc/passwd'),422),
    (lambda body:body['items'][0].update(source_accessible='',notes=''),422),
    (lambda body:body['items'][0].update(notes='x'*4001),422),
    (lambda body:body['items'][0].update(notes='\ud800'),422),
    (lambda body:body['items'][0].update(decision='reject'),422),
])
def test_packet_membership_authorship_and_bounded_assessments_are_enforced(source,mutation,status):
    body=deepcopy(source['body']);mutation(body)
    response=submit(source,body=body)
    assert response.status_code==status,response.text
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM model_lab_source_reviews').fetchone()['n']==0


def test_duplicate_window_and_corrupt_packet_are_rejected(source):
    body=deepcopy(source['body']);body['items'][1]=deepcopy(body['items'][0])
    assert submit(source,body=body).status_code==422
    source['bound_archive'].write_bytes(b'Corrupt source-review ZIP')
    assert submit(source).status_code==404 and summary(source).status_code==404


def test_review_records_are_database_immutable(source):
    assert submit(source).status_code==201
    for query in ["UPDATE model_lab_source_reviews SET decision='reject'","DELETE FROM model_lab_source_reviews"]:
        with pytest.raises(Exception),db.transaction()as conn:conn.execute(query)
