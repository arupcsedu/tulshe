"""Offline checks for the audit's fail-closed read-only and custody boundary."""
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

SOURCE = Path(__file__).with_name('canonical_audit.py')
spec = importlib.util.spec_from_file_location('composer_canonical_audit', SOURCE)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


@pytest.fixture
def private(tmp_path):
    tmp_path.chmod(0o700)
    return tmp_path


def write(path, value):
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    return path


def test_frozen_json_cannot_be_replaced_or_mutated_between_reads(private):
    path = write(private / 'state.json', {'job_id': 'acknowledged'})
    evidence = audit.Evidence()
    assert evidence.json(path) == {'job_id': 'acknowledged'}
    write(path, {'job_id': 'different'})
    with pytest.raises(ValueError, match='frozen_evidence_changed'):
        evidence.recheck()


@pytest.mark.parametrize('contents', ['{"job_id":"one","job_id":"two"}', '{"credits":NaN}', '{"credits":Infinity}'])
def test_json_rejects_ambiguous_or_nonfinite_receipts(private, contents):
    path = private / 'state.json'; path.write_text(contents); path.chmod(0o600)
    with pytest.raises(ValueError):
        audit.Evidence().json(path)


def test_evidence_cannot_escape_through_symlinks_or_hardlinks(private):
    original = write(private / 'original.json', {'ok': True})
    alias = private / 'alias.json'; alias.symlink_to(original)
    with pytest.raises(ValueError, match='canonical_absolute_path_required'):
        audit.Evidence().json(alias)
    alias.unlink(); os.link(original, alias)
    with pytest.raises(ValueError, match='owned_bounded_regular_file_required'):
        audit.Evidence().json(original)


@pytest.mark.parametrize('query', ['UPDATE jobs SET state=\'completed\'', 'DELETE FROM journals',
                                  'SELECT 1; DELETE FROM jobs', 'SELECT * FROM jobs FOR UPDATE',
                                  'WITH x AS (DELETE FROM jobs RETURNING *) SELECT * FROM x'])
def test_sql_wrapper_rejects_mutating_or_ambiguous_queries_before_driver(query):
    called = []
    db = audit.ReadOnly(SimpleNamespace(execute=lambda *args: called.append(args)))
    with pytest.raises(ValueError, match='read_only_select_required'):
        db.all(query)
    assert called == []


def test_sql_wrapper_binds_parameters_and_never_interpolates_identities():
    calls = []
    def execute(query, values):
        calls.append((query, values)); return SimpleNamespace(fetchall=lambda: [{'count': 1}])
    db = audit.ReadOnly(SimpleNamespace(execute=execute))
    assert db.one('SELECT count(*) count FROM jobs WHERE id=%s', ("job_'",)) == {'count': 1}
    assert calls == [('SELECT count(*) count FROM jobs WHERE id=%s', ("job_'",))]


def test_database_default_is_parsed_without_executing_configuration(private):
    folder = private / 'services/api'; folder.mkdir(parents=True)
    (folder / 'config.py').write_text("raise RuntimeError('must never run')\nDATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://example')\n")
    assert audit.database_route(private, {}, audit.Evidence()) == 'postgresql://example'
    assert audit.database_route(private, {'DATABASE_URL': 'private-local-dsn'}, audit.Evidence()) == 'private-local-dsn'


def test_ledger_requires_one_balanced_reserve_and_one_balanced_settlement():
    job = {'id': 'job_case', 'workspace_id': 'workspace_alpha', 'max_credits': 150, 'charged_credits': 150}
    journals = [{'id': name, 'kind': name, 'operation_id': name + ':job_case', 'workspace_id': 'workspace_alpha'}
                for name in ('reserve', 'settle')]
    postings = {'reserve': [{'lot_id': 'lot', 'account': 'available', 'credits': -150},
                             {'lot_id': 'lot', 'account': 'held', 'credits': 150}],
                'settle': [{'lot_id': 'lot', 'account': 'held', 'credits': -150},
                            {'lot_id': 'lot', 'account': 'spent', 'credits': 150}]}
    class DB:
        def all(self, query, values):
            return journals if 'FROM journals' in query else postings[values[0]]
        def one(self, query, values): return {'total': 150}
    assert audit.ledger_audit(DB(), job)['held_posting_sum'] == 0
    postings['settle'][1]['credits'] = 149
    with pytest.raises(ValueError, match='unbalanced_job_journal'):
        audit.ledger_audit(DB(), job)


def test_cli_requires_explicit_readonly_action_and_acknowledged_cases_before_any_sql(private, monkeypatch):
    with pytest.raises(SystemExit) as missing:
        audit.main([])
    assert missing.value.code == 2
    root = private / 'main'; run = root / '.data/composer-reference-main-canary/20261217T040605Z-ef99d4'
    run.mkdir(parents=True, mode=0o700)
    path = write(run / 'state.json', {'schema_version': 'composer-reference-main-canary-v1',
                                    'mode': 'image-run', 'account': 'alice', 'stamp': run.name,
                                    'generation_intent': True, 'job_id': 'job_unfinished'})
    called = []
    monkeypatch.setattr(audit.subprocess, 'run', lambda *a, **k: called.append(a))
    monkeypatch.setattr(audit.subprocess, 'check_output', lambda *a, **k: called.append(a))
    output = root / '.data/audit'
    assert audit.main(['--run-read-only-audit', '--project-root', str(root), '--image-state', str(path),
                       '--video-state', str(path), '--output', str(output)]) == 1
    report = json.loads((output / 'report.json').read_text())
    assert report['failure'] == 'completed_acknowledged_original_canary_required'
    assert report['main_sql_read_only'] is True and report['native_generation_calls'] == 0
    assert called == []
    assert not output.stat().st_mode & 0o077


@pytest.mark.parametrize('requests', [[], [{'Driver':'nvidia','Count':-1,'DeviceIDs':[],'Capabilities':[['gpu']]}],
    [{'Driver':'nvidia','Count':0,'DeviceIDs':['0','4'],'Capabilities':[['gpu']]}],
    [{'Driver':'nvidia','Count':0,'DeviceIDs':['1'],'Capabilities':[['gpu']]}]])
def test_gpu_boundary_rejects_all_device_or_wrong_physical_assignments(requests):
    with pytest.raises(ValueError, match='exact_physical_gpu_request_required'):
        audit.device_request({'HostConfig':{'DeviceRequests':requests}}, 0)


def test_gpu_boundary_accepts_only_the_exact_single_physical_a100():
    for device in (0, 4):
        audit.device_request({'HostConfig':{'DeviceRequests':[{'Driver':'nvidia','Count':0,
            'DeviceIDs':[str(device)],'Capabilities':[['gpu']]}]}}, device)


def resume_fixture(private):
    root = private / 'main'
    case = root / '.data/composer-reference-main-canary/20261217T040933Z-a52527'
    case.mkdir(parents=True, mode=0o700)
    original = {'mode':'video-run', 'stamp':case.name, 'account':'alice', 'blocked_request':'video plan binding differs',
        'chat_id':'chat_original', 'project_id':'project_original', 'asset_id':'asset_original', 'copy_id':'asset_copy',
        'fixture_sha256':'a'*64, 'fixture_size':1000, 'generation_retries':0,
        'expected_release':'ltx25-formats-49b093a3-v2', 'expected_image':'sha256:'+'b'*64,
        'expected_checkpoint':'c'*64, 'expected_adapter':'d'*64, 'mutation_intent_at':'2026-12-17T04:09:00+00:00',
        'max_total_credits':345, 'max_video_credits':225, 'max_planning_credits':120,
        'browser_mutations':{name:1 for name in ['login','chat','upload','part-url','part-put','complete','copy','turn','plan']},
        'receipts':{'turn':{'turn':{'id':'turn_original','job_id':None}}}}
    snapshot = case / 'observations/20261217T041300Z-abcdef/original-state-before-unsubmitted-resume.json'
    snapshot.parent.mkdir(parents=True, mode=0o700); write(snapshot, original)
    attestation = {'schema_version':'composer-reference-unsubmitted-attestation-v1',
        'state_sha256':audit.sha(snapshot.read_bytes()), 'workspace_id':'workspace_alpha', 'user_id':'user_alice',
        'chat_id':'chat_original', 'project_id':'project_original', 'turn_id':'turn_original',
        'turn_idempotency_key':'original-key', 'source_asset_id':'asset_original','copy_asset_id':'asset_copy',
        'source_sha256':'a'*64,'plan_count':0,'job_count':0,'quote_count':0,'observed_at':'2026-12-17T04:12:00+00:00'}
    attestation_path = write(case / 'unsubmitted-attestation.json', attestation)
    state = {**original, 'unsubmitted_resume_intent':True, 'unsubmitted_resume_at':'2026-12-17T04:13:00+00:00',
        'original_turn_replayed':True,'resume_attestation_sha256':audit.sha(attestation_path.read_bytes()),
        'resume_browser_mutations':{name:1 for name in ['login','open','turn','plan','approval','quote','job']}}
    return case / 'state.json', state, snapshot, attestation_path


def test_resumed_browser_boundary_preserves_the_blocked_local_plan_and_counts_one_upstream_continuation(private):
    path, state, _, _ = resume_fixture(private)
    assert audit.browser_boundary(state, 'video-run') is True
    assert audit.retained_resume(path, state, audit.Evidence())['plan_count'] == 0
    state['resume_browser_mutations']['plan'] = 2
    with pytest.raises(ValueError, match='original_mutations_repeated'):
        audit.browser_boundary(state, 'video-run')


@pytest.mark.parametrize('patch', [{'resume_blocked_request':'another failure'}, {'original_turn_replayed':False},
                                   {'blocked_request':'different original failure'}])
def test_resume_flag_cannot_bypass_unrelated_browser_failures(private, patch):
    _, state, _, _ = resume_fixture(private);state.update(patch)
    with pytest.raises(ValueError, match='original_client_abort_continuation_boundary_changed'):
        audit.browser_boundary(state, 'video-run')


def test_resume_proof_rejects_a_changed_original_asset_or_modified_attestation(private):
    path, state, _, attest_path = resume_fixture(private)
    state['copy_id'] = 'other_copy'
    with pytest.raises(ValueError, match='original_unsubmitted_intent_changed'):
        audit.retained_resume(path, state, audit.Evidence())
    state['copy_id'] = 'asset_copy';value=json.loads(attest_path.read_text());value['job_count']=1;write(attest_path,value)
    with pytest.raises(ValueError, match='resume_attestation_changed'):
        audit.retained_resume(path, state, audit.Evidence())


def test_resume_requires_historical_zero_admissions_and_same_single_canonical_turn(private):
    path, state, _, _ = resume_fixture(private)
    job = {'id':'job_only', 'workspace_id':'workspace_alpha','user_id':'user_alice','project_id':'project_original'}
    class DB:
        historical = 0
        def one(self, query, values):
            return {'count':self.historical if 'created_at<=' in query else 1}
        def all(self, query, values):
            return [{'id':'turn_original','job_id':'job_only','idempotency_key':'original-key','ordinal':1,
                     'created_at':audit.datetime.fromisoformat('2026-12-17T04:10:00+00:00')}]
    db = DB()
    result = audit.resume_audit(db,state,job,audit.Evidence(),path)
    assert result['historical_zero_admissions_verified'] and result['canonical_video_job_count']==1
    db.historical = 1
    with pytest.raises(ValueError, match='historical_zero_admission_sql_proof_failed'):
        audit.resume_audit(db,state,job,audit.Evidence(),path)


def campaign_fixture(private, monkeypatch):
    old_path, old, _, _ = resume_fixture(private)
    old['plan_id'] = 'vplan_blocked'
    request={'prompt':'A synthetic sculpture turns slowly.','capability_id':'video-ltx25','parameters':{'duration_seconds':30},'master_offset_ms':0}
    old['receipts']['plan_request']=request
    proposal={'grounding_sha256':'f'*64,'compiled_prompt':'A synthetic sculpture turns slowly.'}
    proposal['proposal_sha256']=audit.digest(proposal)
    old['resume_browser_mutations'] = {name:1 for name in ['login','open','turn','plan']}
    write(old_path, old)
    terminal={'id':'vplan_blocked','state':'blocked','budget':{'model_calls_used':5,'charged_credits':100,'reserved_credits':0},
              'draft_sha256':audit.digest(request),'expires_at':'2026-12-17T04:40:00+00:00','proposal':proposal,'critic':{'verdict':'block'}}
    write(old_path.parent/'terminal-blocked-plan.json',terminal)
    root=old_path.parents[3]
    protocol=root/'services/api/video_planning_protocol.py';protocol.parent.mkdir(parents=True);protocol.write_text('# corrected committed compiler\n')
    protocol.chmod(0o644);source_sha=audit.sha(protocol.read_bytes())
    state={'intent_variant':'after-compiler-fix-v1','prompt_revision':'continuous-shot-timing-beats-v2',
           'campaign_credit_cap':495,'campaign_previous_charged_credits':120,'campaign_maximum_total':465,'max_total_credits':345,
           'prior_blocked_case_state':str(old_path),'prior_blocked_plan_id':'vplan_blocked','account':'alice',
           'chat_id':'chat_new','project_id':'project_new','asset_id':'asset_new','copy_id':'copy_new','job_id':'job_new',
           'compiler_fix_commit':'e'*40,'compiler_source_sha256':source_sha,'mutation_intent_at':'2026-12-17T04:31:00+00:00'}
    attestation={'schema_version':'composer-reference-compiler-fix-attestation-v1','observed_at':'2026-12-17T04:30:00+00:00',
        'original_state_sha256':audit.sha(old_path.read_bytes()),'original_plan_id':'vplan_blocked','original_chat_id':'chat_original',
        'original_project_id':'project_original','user_id':'user_alice','workspace_id':'workspace_alpha','original_plan_state':'blocked',
        'original_planning_calls':5,'original_planning_charged_credits':100,'original_planning_reserved_credits':0,
        'original_video_quote_count':0,'original_video_job_count':0,'completed_image_job_id':'job_image','completed_image_state':'completed',
        'completed_image_charged_credits':20,'completed_image_held_credits':0,'compiler_fix_commit':'e'*40,
        'compiler_source_sha256':source_sha,'deployed_compiler_source_sha256':source_sha,'failure_code':'compiler-introduced-camera-cut',
        'campaign_credit_cap':495}
    attestation_path=write(old_path.parent/'compiler-fix-attestation.json',attestation)
    state.update(compiler_fix_attestation_path=str(attestation_path),compiler_fix_attestation_sha256=audit.sha(attestation_path.read_bytes()))
    state_path=old_path.parent.parent/'20261217T043100Z-abcdef/state.json'
    monkeypatch.setattr(audit.subprocess,'check_output',lambda *a,**k:protocol.read_bytes())
    monkeypatch.setattr(audit.subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=0))
    monkeypatch.setattr(audit,'ledger_audit',lambda *a,**k:None)
    monkeypatch.setattr(audit,'lease_audit',lambda *a,**k:None)
    class DB:
        native_count=0
        blocked_state='blocked'
        def one(self, query, values):
            if 'SELECT * FROM video_prompt_plans' in query:
                return {'id':'vplan_blocked','workspace_id':'workspace_alpha','user_id':'user_alice','project_id':'project_original',
                        'state':self.blocked_state,'quote_id':None,'request_hash':audit.digest(request),
                        'expires_at':audit.datetime.fromisoformat(terminal['expires_at']),
                        'updated_at':audit.datetime.fromisoformat('2026-12-17T04:29:00+00:00'),
                        'payload':{'proposal':proposal,'critic':terminal['critic']}}
            if 'created_at<=' in query or 'FROM audit' in query:return {'count':0}
            if 'capability_id' in query:return {'count':self.native_count}
            return {'count':1}
        def all(self, query, values):
            return [{'id':'stage_'+str(index),'workspace_id':'workspace_alpha','project_id':'project_original','state':'completed',
                     'charge_state':'settled','max_credits':20,'charged_credits':20,'released_credits':0,
                     'updated_at':audit.datetime.fromisoformat('2026-12-17T04:29:00+00:00')}for index in range(5)]
    return DB(),root,state_path,state


def test_campaign_counts_all_failed_planner_costs_and_never_relabels_the_old_plan(private,monkeypatch):
    db,root,path,state=campaign_fixture(private,monkeypatch)
    result=audit.compiler_campaign_audit(db,root,path,state,{'job_id':'job_image'},{'charged_credits':20},
             {'charged_credits':225,'planner_charged_credits':60},audit.Evidence())
    assert result['campaign_actual_charged_credits']==405
    assert result['original_failed_plan_state']=='blocked' and result['original_plan_approved_or_reactivated']is False
    assert result['original_planner_charged_credits']==100 and result['original_native_video_jobs']==0


@pytest.mark.parametrize('failure', ['native_admission','reactivated_plan','overspend'])
def test_campaign_fails_closed_on_old_native_work_reactivation_or_extra_spending(private,monkeypatch,failure):
    db,root,path,state=campaign_fixture(private,monkeypatch)
    new={'charged_credits':225,'planner_charged_credits':60}
    if failure=='native_admission':db.native_count=1;message='original_blocked_plan_created_native_video'
    elif failure=='reactivated_plan':db.blocked_state='approved';message='original_blocked_plan_was_approved_or_reactivated'
    else:new['planner_charged_credits']=121;message='campaign_actual_charge_cap_exceeded'
    with pytest.raises(ValueError,match=message):
        audit.compiler_campaign_audit(db,root,path,state,{'job_id':'job_image'},{'charged_credits':20},new,audit.Evidence())


def erased_failure():
    request={'prompt':'Original synthetic test scene','capability_id':'video-ltx25','parameters':{'duration_seconds':30},'master_offset_ms':0}
    proposal={'grounding_sha256':'a'*64,'compiled_prompt':'Original synthetic test scene'}
    proposal['proposal_sha256']=audit.digest(proposal)
    expires=audit.datetime.fromisoformat('2026-12-17T04:50:00+00:00')
    observed=audit.datetime.fromisoformat('2026-12-17T04:25:00+00:00')
    terminal={'draft_sha256':audit.digest(request),'expires_at':expires.isoformat(),'proposal':proposal,'critic':{'verdict':'block'}}
    plan={'state':'expired','quote_id':None,'request_hash':audit.digest(request),'expires_at':expires,
          'updated_at':audit.datetime.fromisoformat('2026-12-17T04:51:00+00:00'),
          'payload':{'content_removed':True,'proposal':None,'critic':None,'request':{'prompt':'[Expired video draft]'},
                     'retained_hashes':{k:proposal[k]for k in('proposal_sha256','grounding_sha256')}}}
    return plan,terminal,request,observed


def test_legitimate_failed_plan_expiry_uses_hashes_without_extending_or_restoring_content(monkeypatch):
    plan,terminal,request,observed=erased_failure()
    class Clock(audit.datetime):
        @classmethod
        def now(cls, tz=None):return cls.fromisoformat('2026-12-17T05:00:00+00:00')
    monkeypatch.setattr(audit,'datetime',Clock)
    result=audit.blocked_plan_retention(plan,terminal,request,observed)
    assert result['content_removed'] is True and result['ordinary_retention_respected'] is True
    assert plan['payload']['proposal'] is None and plan['payload']['request']['prompt']=='[Expired video draft]'


@pytest.mark.parametrize('fault', ['changed_request','changed_retained_hash','early_erasure','approved','unredacted'])
def test_retention_tolerance_does_not_accept_tampering_early_erasure_or_reactivation(monkeypatch,fault):
    plan,terminal,request,observed=erased_failure()
    class Clock(audit.datetime):
        @classmethod
        def now(cls, tz=None):return cls.fromisoformat('2026-12-17T05:00:00+00:00')
    monkeypatch.setattr(audit,'datetime',Clock)
    if fault=='changed_request':plan['request_hash']='f'*64
    elif fault=='changed_retained_hash':plan['payload']['retained_hashes']['proposal_sha256']='f'*64
    elif fault=='early_erasure':plan['updated_at']=observed
    elif fault=='approved':plan['state']='approved'
    else:plan['payload']['request']['prompt']='Unredacted original scene'
    with pytest.raises(ValueError):audit.blocked_plan_retention(plan,terminal,request,observed)


def admission_fixture():
    proposal={'grounding_sha256':'a'*64,'compiled_prompt':'The sculpture turns slowly.'}
    proposal['proposal_sha256']=audit.digest(proposal)
    expiry=audit.datetime.fromisoformat('2026-12-17T05:00:00+00:00')
    authorization={'approved_at':'2026-12-17T04:33:00+00:00','expires_at':expiry.isoformat(),
       'approval_id':'approval_original','approved_prompt':proposal['compiled_prompt'],
       'proposal_sha256':proposal['proposal_sha256'],'grounding_sha256':proposal['grounding_sha256']}
    plan={'expires_at':expiry,'payload':{'proposal':proposal,**{k:authorization[k]for k in('approved_at','approval_id','approved_prompt')}}}
    job={'created_at':audit.datetime.fromisoformat('2026-12-17T04:34:01+00:00')}
    quote={'video_planning':authorization}
    quote_row={'created_at':audit.datetime.fromisoformat('2026-12-17T04:34:00+00:00')}
    return plan,job,quote,quote_row


def test_readable_accepted_plan_need_not_extend_the_original_approval_window():
    # The original deadline is in the past when the auditor runs; admission
    # timestamps and immutable approval seals remain the authority.
    plan,job,quote,quote_row=admission_fixture()
    audit.accepted_approval_deadline(plan,job,quote,quote_row)
    assert plan['expires_at']==audit.datetime.fromisoformat(quote['video_planning']['expires_at'])


@pytest.mark.parametrize('fault', ['late_admission','extended_deadline','quote_before_approval','changed_prompt'])
def test_accepted_job_retention_cannot_reauthorize_late_or_changed_requests(fault):
    plan,job,quote,quote_row=admission_fixture()
    if fault=='late_admission':job['created_at']=plan['expires_at']
    elif fault=='extended_deadline':plan['expires_at']=audit.datetime.fromisoformat('2026-12-17T06:00:00+00:00')
    elif fault=='quote_before_approval':quote_row['created_at']=audit.datetime.fromisoformat('2026-12-17T04:30:00+00:00')
    else:plan['payload']['approved_prompt']='An unapproved different prompt.'
    with pytest.raises(ValueError,match='original_approval_deadline_or_seals_changed'):
        audit.accepted_approval_deadline(plan,job,quote,quote_row)
