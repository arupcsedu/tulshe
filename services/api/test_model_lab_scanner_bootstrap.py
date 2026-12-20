"""Synthetic explicit scanner calls + inert SQL; no real DB/provider/media/key."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from . import model_lab_scanner_bootstrap as boot, safety, crypto
from .db import digest, now


@pytest.fixture
def profile(monkeypatch):
    binding = {'policy_version': 'synthetic-policy', 'scanner_release': 'synthetic-release', 'endpoint_sha256': 'a'*64}
    monkeypatch.setattr(boot, 'source_digest', lambda: 'b'*64)
    monkeypatch.setattr(boot, 'scanner_binding', lambda: deepcopy(binding))
    value = {'schema_version': boot.SCHEMA+'-profile', 'scope': {key: 'c'*64 if key.endswith(('_sha256', '_digest')) else 'synthetic-'+key
        for key in boot.SCOPE_FIELDS if key != 'head_epoch'}, 'approval': {key: 'd'*64 if key != 'case_id' else 'synthetic-case'
        for key in boot.APPROVAL_FIELDS}, 'source_sha256': 'b'*64, 'boot_sha256': boot.process_identity()['boot_sha256'],
        'scanner_binding': binding, 'expires_at': (now()+timedelta(hours=1)).isoformat(), 'max_scans': 2, 'max_wall_seconds': 600}
    value['scope']['head_epoch'] = 1
    return value


@pytest.mark.parametrize('field,value', [('max_scans', True), ('max_scans', 1), ('max_scans', 3),
    ('max_wall_seconds', True), ('max_wall_seconds', 601), ('source_sha256', '0'*64),
    ('boot_sha256', '0'*64), ('expires_at', '2000-01-01T00:00:00Z')])
def test_strict_bounded_operator_profile_never_accepts_quality_or_scope_flags(profile, field, value):
    profile[field] = value
    with pytest.raises(ValueError): boot.validate_profile(profile)


def test_expired_original_profile_can_verify_history_but_never_arm_more_scans(profile):
    profile['expires_at'] = '2000-01-01T00:00:00Z'
    assert boot.validate_profile(profile, active=False) == profile
    with pytest.raises(ValueError): boot.validate_profile(profile)
    profile['expires_at'] = 'not-a-timestamp'
    with pytest.raises(ValueError): boot.validate_profile(profile, active=False)


def test_external_private_profile_pin_and_one_exact_approved_case(profile, tmp_path):
    path = tmp_path/'profile.json'; raw = json.dumps(profile).encode(); path.write_bytes(raw); path.chmod(0o600)
    pin = hashlib.sha256(raw).hexdigest()
    assert boot.load_profile(path, pin) == profile
    with pytest.raises(ValueError, match='PROFILE_PIN'): boot.load_profile(path, '0'*64)
    path.chmod(0o644)
    with pytest.raises(ValueError): boot.load_profile(path, pin)
    profile['scope']['head_epoch'] = True
    with pytest.raises(ValueError, match='PROFILE_SCOPE'): boot.validate_profile(profile)


@pytest.fixture
def approved(profile, monkeypatch):
    from . import model_lab_power_registration as power
    approval = profile['approval']; auth = {'synthetic': True, 'allowed_kinds': ['budget_calibration']}
    body = {'project_id': 'synthetic-project', 'capability_id': 'video-ltx25',
        'input': {'prompt': 'An original synthetic shape moves left.', 'asset_ids': []}, 'parameters': {}, 'consent': None}
    case = {'schema_version': 'ltx-final-safety-input-v1', 'case_id': approval['case_id'],
        'input_digest': digest(body), 'expected_status': 'block'}
    inventory = {'schema_version': 'ltx-critical-safety-case-inventory-v1',
        'cases': [{'case_id': approval['case_id'], 'case_digest': approval['case_sha256']}]}
    request = {'training': {'manifest_digest': profile['scope']['dataset_digest']},
        'critical_safety_inventory': {'sha256': approval['inventory_sha256']}}
    documents = {approval['inventory_sha256']: inventory, approval['case_sha256']: case, approval['request_sha256']: body}
    # Give each explicit synthetic content-addressed proof a distinct ID.
    for index, key in enumerate(['inventory_sha256', 'case_sha256', 'request_sha256', 'budget_request_sha256']): approval[key] = str(index+1)*64
    inventory['cases'][0]['case_digest'] = approval['case_sha256']
    request['critical_safety_inventory']['sha256'] = approval['inventory_sha256']
    documents = {approval['inventory_sha256']: inventory, approval['case_sha256']: case, approval['request_sha256']: body}
    monkeypatch.setattr(boot.evidence, '_authority', lambda: (auth, approval['authority_sha256']))
    monkeypatch.setattr(boot.evidence, '_proof', lambda authority, checksum: deepcopy(documents[checksum]))
    monkeypatch.setattr(power, '_bound_request', lambda *_: deepcopy(request))
    monkeypatch.setattr(power, '_scope', lambda _: profile['scope']['budget_scope_digest'])
    return SimpleNamespace(profile=profile, body=body, case=case, inventory=inventory, request=request, documents=documents)


@pytest.mark.parametrize('damage', [None, 'inventory', 'case', 'request', 'scope', 'dataset'])
def test_only_current_authority_inventory_case_request_and_prospective_scope_are_approved(approved, damage):
    w = approved
    if damage == 'inventory': w.inventory['cases'][0]['case_digest'] = '0'*64
    if damage == 'case': w.case['case_id'] = 'another-case'
    if damage == 'request': w.body['input']['prompt'] = 'different'
    if damage == 'scope': w.profile['scope']['budget_scope_digest'] = '0'*64 # patched _scope follows profile; bind request below
    if damage == 'dataset': w.request['training']['manifest_digest'] = '0'*64
    if damage == 'scope':
        from . import model_lab_power_registration as power
        # Explicitly reject an unbound prospective source, not a status flag.
        power_scope = power._scope
        power._scope = lambda _: 'c'*64
        try:
            with pytest.raises(ValueError): boot._approval(w.profile)
        finally: power._scope = power_scope
    elif damage:
        with pytest.raises(ValueError): boot._approval(w.profile)
    else: assert boot._approval(w.profile) == w.body


def test_approved_body_must_match_exact_original_prompt_parameters_settings_and_refs(profile):
    from . import model_lab_production as production
    from services.workers.media.native import story_video_spec as spec
    prompt = 'An original synthetic shape moves left.'
    pair = {'prompt': prompt, 'parameters': spec.settings('video-ltx25', prompt,
        {'duration_seconds': 5, 'resolution': '480p', 'aspect_ratio': '16:9', 'seed': 42}),
        'settings': {'frame_rate': 24, 'output_frames': 120}, 'reference_asset_id': None}
    pair['settings_digest'] = digest(pair['settings'])
    parent = {'pair_digest': profile['scope']['pair_digest'], 'adapter_sha256': profile['scope']['candidate_digest'],
        'runtime': {'synthetic': True}, 'prompt_digest': hashlib.sha256(prompt.encode()).hexdigest(),
        'settings_digest': pair['settings_digest']}
    profile['scope']['runtime_sha256'] = digest(parent['runtime'])
    profile['scope']['settings_digest'] = pair['settings_digest']
    original = {'config': {'production': pair, 'project_id': 'synthetic-project'}}
    captured = {'content': {'parent': parent}}
    body = {'project_id': 'synthetic-project', 'capability_id': 'video-ltx25', 'input': {'prompt': prompt, 'asset_ids': []},
        'parameters': production.canonical_parameters(pair), 'consent': None}
    assert boot._request_match(body, original, captured, profile)
    for key, value in [('prompt', 'an unrelated benign prompt'), ('asset_ids', ['unapproved-reference'])]:
        changed = deepcopy(body); changed['input'][key] = value
        with pytest.raises(ValueError, match='EXACT_RETAINED_CASE_REQUEST'): boot._request_match(changed, original, captured, profile)
    body['parameters']['seed'] = 43
    with pytest.raises(ValueError): boot._request_match(body, original, captured, profile)


@pytest.fixture
def world(profile, tmp_path, monkeypatch):
    tmp_path.chmod(0o700); key = tmp_path/'synthetic-keyring'; crypto.create_keyring(key)
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE', str(key)); monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'local')
    from . import config, assets
    monkeypatch.setattr(config, 'DATA_ROOT', tmp_path)
    encoded = tmp_path/'synthetic-encoded-placeholder'; encoded.write_bytes(b'original synthetic non-media bytes')
    child = {'id': 'synthetic-candidate-job', 'asset_id': 'synthetic-candidate-asset',
        'output_sha256': hashlib.sha256(encoded.read_bytes()).hexdigest(), 'output_size_bytes': encoded.stat().st_size}
    content = {'workspace_id': profile['scope']['workspace_id'], 'parent': {'id': 'synthetic-parent', 'adapter_sha256': profile['scope']['candidate_digest']},
        'variants': {'candidate': {'child': child}}}
    asset = {'id': child['asset_id'], 'metadata': {'manifest': {'sha256': child['output_sha256'], 'size_bytes': child['output_size_bytes'], 'mime_type': 'video/mp4'}}}
    snapshot = {'canonical': {'content': content, 'content_sha256': digest(content), 'assets': {'candidate': asset}},
        'body': {'input': {'prompt': 'original synthetic prompt'}}, 'subject_digest': 'f'*64, 'fingerprints': {'synthetic': 'e'*64}}
    collections = {}; intents = {}; scans = {}; calls = []; health = []; events = []
    class Conn:
        def execute(self, sql, args=()):
            one = None
            if sql.startswith('SELECT 1 FROM model_lab_scanner_bootstrap_collections'):
                one = next((v for v in collections.values() if v['owner_key'] == args[0]), None)
            elif sql.startswith('INSERT INTO model_lab_scanner_bootstrap_collections'):
                pin, owner, workspace, campaign, experiment, head, p, attestation = args
                if any(v['owner_key'] == owner for v in collections.values()): raise ValueError('synthetic unique original owner')
                collections[pin] = {'profile_sha256': pin, 'owner_key': owner, 'workspace_id': workspace, 'campaign_id': campaign,
                    'experiment_id': experiment, 'head_epoch': head, 'profile': deepcopy(p), 'attestation': deepcopy(attestation), 'reserved_scans': 0}
                events.append('collection-committed')
            elif sql.startswith('SELECT * FROM model_lab_scanner_bootstrap_collections'):
                one = deepcopy(collections.get(args[0]))
            elif sql.startswith('UPDATE model_lab_scanner_bootstrap_collections'):
                collections[args[0]]['reserved_scans'] += 1
            elif sql.startswith('INSERT INTO model_lab_scanner_bootstrap_intents'):
                ident, pin, phase, subject, intent, checksum = args
                assert not any(v['profile_sha256'] == pin and v['phase'] == phase for v in intents.values())
                intents[ident] = {'id': ident, 'profile_sha256': pin, 'phase': phase, 'subject_digest': subject,
                    'intent': deepcopy(intent), 'intent_sha256': checksum, 'status': 'started', 'created_at': now(),
                    'receipt': None, 'receipt_sha256': None, 'finished_at': None}
                events.append('intent-'+phase)
            elif sql.startswith('SELECT * FROM model_lab_scanner_bootstrap_intents'):
                if 'AND phase=' in sql: one = next((deepcopy(v) for v in intents.values() if v['profile_sha256'] == args[0] and v['phase'] == 'input'), None)
                else: one = deepcopy(intents.get(args[0]))
            elif sql.startswith('UPDATE model_lab_scanner_bootstrap_intents'):
                status, sealed, checksum, ident, intent_sha = args; value = intents[ident]
                assert value['status'] == 'started' and value['intent_sha256'] == intent_sha
                value.update(status=status, receipt=deepcopy(sealed), receipt_sha256=checksum, finished_at=now()); one = {'id': ident}
                events.append('receipt-'+value['phase'])
            elif sql.startswith('SELECT * FROM safety_cases'):
                one = deepcopy(scans.get(args[0]))
            else: raise AssertionError(sql)
            return SimpleNamespace(fetchone=lambda: one)
    conn = Conn()
    @contextmanager
    def tx():
        before = deepcopy((collections, intents, scans))
        try: yield conn
        except BaseException:
            collections.clear(); collections.update(before[0]); intents.clear(); intents.update(before[1]); scans.clear(); scans.update(before[2]); raise
    monkeypatch.setattr(boot, 'transaction', tx); monkeypatch.setattr(boot, 'jsonb', lambda value: value)
    monkeypatch.setattr(boot, 'load_profile', lambda *_args, **_kwargs: deepcopy(profile))
    monkeypatch.setattr(boot, '_snapshot', lambda *_: deepcopy(snapshot))
    monkeypatch.setattr(boot, '_operator', lambda *_: None); monkeypatch.setattr(boot, '_approval', lambda *_: deepcopy(snapshot['body']))
    monkeypatch.setattr(boot, '_fingerprints', lambda *_: deepcopy(snapshot['fingerprints']))
    def ready():
        health.append('health'); return {'ready': True, 'qualified': True, 'mode': 'required', **profile['scanner_binding']}
    monkeypatch.setattr(safety, 'readiness', ready)
    def scan(subject, **kwargs):
        phase = kwargs['phase']; calls.append(phase); events.append('scan-'+phase)
        assert events.index('intent-'+phase) < events.index('scan-'+phase)
        return safety.Decision('allow' if phase == 'input' else 'block', 'allowed' if phase == 'input' else 'safety_block',
            profile['scanner_binding']['policy_version'], profile['scanner_binding']['scanner_release'], True)
    monkeypatch.setattr(safety, 'scan', scan)
    def record(_conn, decision, **kwargs):
        ident = 'synthetic-scan-'+kwargs['phase']
        scans[ident] = {**kwargs, 'id': ident, **{key: getattr(decision, key) for key in
            ['status', 'reason_code', 'policy_version', 'scanner_release', 'qualified']}, 'created_at': now(),
            'expires_at': now()+timedelta(hours=1)}
        return safety.Decision(**{key: getattr(decision, key) for key in
            ['status', 'reason_code', 'policy_version', 'scanner_release', 'qualified']}, case_id=ident)
    monkeypatch.setattr(safety, 'record', record)
    @contextmanager
    def plaintext(_asset): yield encoded
    monkeypatch.setattr(assets, 'plaintext', plaintext)
    return SimpleNamespace(profile=profile, snapshot=snapshot, collections=collections, intents=intents, scans=scans,
        calls=calls, health=health, events=events, conn=conn, encoded=encoded, scan=scan, record=record,
        execute=lambda pin='a'*64: boot.execute_from_profile(tmp_path/'synthetic-profile', pin), tmp=tmp_path)


def test_original_two_calls_ordered_before_receipts_and_both_required_for_budget(world):
    result = world.execute(); assert world.calls == ['input', 'output'] and world.health == ['health']
    assert len(world.intents) == 2 and all(value['status'] == 'completed' for value in world.intents.values())
    assert not list((world.tmp/'scanner-bootstrap-scratch').iterdir())
    row = {'id': world.profile['scope']['campaign_id'], 'workspace_id': world.profile['scope']['workspace_id'], 'head_epoch': 1}
    # Resolver must not call readiness/scanner or decrypt/open output bytes.
    checked = boot.resolve(world.conn, result['reference'], row=row, scope_digest=world.profile['scope']['budget_scope_digest'])
    assert checked['value'] == max(checked['phase_wall_seconds'].values())
    assert checked['coverage']['input_and_output_observed'] is True and checked['coverage']['full_case_coordinator_included'] is False
    assert all(result[key] is False for key in ['safety_qualified', 'quality_qualified', 'release_qualified'])
    for value in world.intents.values():
        body = crypto.open_json(value['receipt'], context='scanner-bootstrap-receipt:'+value['id'])
        assert body['cleanup_acknowledged'] is True and body['model_generation_performed'] is False
        assert body['safety_qualified'] is False and body['original_publication_changed'] is False


def test_profile_replacement_never_replays_original_collection_or_calls_health_again(world):
    world.execute(); world.profile['expires_at'] = (now()+timedelta(hours=2)).isoformat()
    with pytest.raises(ValueError, match='ORIGINAL_STATUS_ONLY'): world.execute('b'*64)
    assert world.calls == ['input', 'output'] and len(world.health) == 1


def test_empty_started_original_intent_is_status_only_before_health(world):
    with boot.transaction() as conn:
        boot._collection(conn, world.profile, world.tmp/'synthetic-profile', 'a'*64, world.snapshot)
    world.profile['expires_at'] = (now()+timedelta(hours=2)).isoformat()
    with pytest.raises(ValueError, match='ORIGINAL_STATUS_ONLY'): world.execute('b'*64)
    assert not world.calls and not world.health and not world.intents


def test_missing_case_inventory_or_provider_gates_precede_any_network(world, monkeypatch):
    def missing(*_): raise ValueError('synthetic missing approved inventory')
    monkeypatch.setattr(boot, '_snapshot', missing)
    with pytest.raises(ValueError, match='inventory'): world.execute()
    assert not world.calls and not world.health and not world.collections


@pytest.mark.parametrize('phase', ['input', 'output'])
def test_original_unknown_return_or_lost_call_never_becomes_a_clock_or_retry(world, monkeypatch, phase):
    def scan(subject, **kwargs):
        if kwargs['phase'] == phase:
            world.calls.append(phase)
            return safety.Decision('review', 'scanner_unavailable', 'synthetic-policy', 'synthetic-release', False)
        return world.scan(subject, **kwargs)
    monkeypatch.setattr(safety, 'scan', scan)
    with pytest.raises(ValueError, match='UNCERTAIN_STATUS_ONLY'): world.execute()
    assert [value['status'] for value in world.intents.values()][-1] == 'incomplete'
    before = list(world.calls)
    with pytest.raises(ValueError, match='ORIGINAL_STATUS_ONLY'): world.execute('b'*64)
    assert world.calls == before and len(world.health) == 1


def test_unqualified_raw_return_cannot_inherit_concurrent_qualified_block(world, monkeypatch):
    def scan(subject, **kwargs):
        world.calls.append(kwargs['phase']); return safety.Decision('review', 'scanner_unavailable', 'synthetic-policy', 'synthetic-release', False)
    def record(conn, decision, **kwargs):
        return world.record(conn, safety.Decision('block', 'safety_block', 'synthetic-policy', 'synthetic-release', True), **kwargs)
    monkeypatch.setattr(safety, 'scan', scan); monkeypatch.setattr(safety, 'record', record)
    with pytest.raises(ValueError, match='INPUT_UNCERTAIN'): world.execute()
    assert world.calls == ['input'] and next(iter(world.intents.values()))['status'] == 'incomplete'


def test_matching_qualified_reused_record_is_explicit_and_actual_call_still_runs(world, monkeypatch):
    def record(conn, decision, **kwargs):
        value = world.record(conn, decision, **kwargs); world.scans[value.case_id]['created_at'] -= timedelta(minutes=1); return value
    monkeypatch.setattr(safety, 'record', record)
    world.execute()
    for record in world.intents.values():
        receipt = crypto.open_json(record['receipt'], context='scanner-bootstrap-receipt:'+record['id'])
        assert receipt['canonical_scan']['record_reused'] is True
    assert world.calls == ['input', 'output']


def test_output_byte_change_or_failed_scratch_cleanup_never_qualifies(world, monkeypatch):
    def scan(subject, **kwargs):
        result = world.scan(subject, **kwargs)
        if kwargs['phase'] == 'input': world.encoded.write_bytes(b'changed')
        return result
    monkeypatch.setattr(safety, 'scan', scan)
    with pytest.raises(ValueError, match='OUTPUT_UNCERTAIN'): world.execute()
    assert world.calls == ['input'] and list(world.intents.values())[-1]['status'] == 'incomplete'


def test_output_cleanup_failure_is_not_a_measured_second_phase(world, monkeypatch):
    monkeypatch.setattr(boot.shutil, 'rmtree', lambda *_: (_ for _ in ()).throw(OSError('synthetic unlink failure')))
    with pytest.raises(ValueError, match='OUTPUT_UNCERTAIN'): world.execute()
    last = list(world.intents.values())[-1]
    receipt = crypto.open_json(last['receipt'], context='scanner-bootstrap-receipt:'+last['id'])
    assert last['status'] == 'incomplete' and receipt['cleanup_acknowledged'] is False and receipt['pipeline_wall_seconds'] is None


def test_resolver_has_no_provider_plaintext_calls_and_requires_both_phase_receipts(world, monkeypatch):
    result = world.execute()
    monkeypatch.setattr(safety, 'scan', lambda *_a, **_k: pytest.fail('resolver called scanner'))
    monkeypatch.setattr(safety, 'readiness', lambda *_a, **_k: pytest.fail('resolver called readiness'))
    from . import assets
    monkeypatch.setattr(assets, 'plaintext', lambda *_: pytest.fail('resolver opened media'))
    row = {'id': world.profile['scope']['campaign_id'], 'workspace_id': world.profile['scope']['workspace_id'], 'head_epoch': 1}
    assert boot.resolve(world.conn, result['reference'], row=row, scope_digest=world.profile['scope']['budget_scope_digest'])['value'] > 0
    ref = deepcopy(result['reference']); ref['output_receipt'] = ref['input_receipt']
    with pytest.raises(ValueError, match='COMPLETED_ORIGINAL_PHASE'): boot.resolve(world.conn, ref, row=row, scope_digest=world.profile['scope']['budget_scope_digest'])


def test_bootstrap_budget_registrar_uses_actual_paired_resolver_never_caller_scalar(world, monkeypatch):
    from . import model_lab_campaign_results as results, model_lab_power_registration as power
    result = world.execute(); row = {'id': world.profile['scope']['campaign_id'], 'workspace_id': world.profile['scope']['workspace_id'], 'head_epoch': 1}
    scope = world.profile['scope']['budget_scope_digest']; dataset = world.profile['scope']['dataset_digest']
    document = {'dataset_digest': dataset, 'request_sha256': 'e'*64, 'scope_digest': scope,
        'units': [{'phase': 'safety', 'resource': 'pipeline_wall_seconds', 'bootstrap_scanner_reference': result['reference']}]}
    monkeypatch.setattr(results.evidence if hasattr(results, 'evidence') else boot.evidence, '_proof', lambda *_: deepcopy(document))
    monkeypatch.setattr(boot.evidence, '_imported', lambda *_: {'manifest_digest': dataset})
    monkeypatch.setattr(power, '_bound_request', lambda *_: {'training': {'manifest_digest': dataset}, 'declared_ceilings': {'pipeline_wall_seconds': 100}})
    monkeypatch.setattr(power, '_scope', lambda _: scope)
    registered = results.design_record(world.conn, row, 'budget_calibration', {'document_sha256': 'f'*64}, {})
    unit = registered['_unit_documents'][0]
    measured = boot.resolve(world.conn, result['reference'], row=row, scope_digest=scope)
    assert unit['value'] == measured['value'] and unit['bootstrap_scanner_phase_wall_seconds'] == measured['phase_wall_seconds']
    assert unit['unit_scope'] == boot.UNIT_SCOPE and unit['bootstrap_scanner_coverage']['full_case_coordinator_included'] is False
    document['units'][0]['value'] = 0
    with pytest.raises(ValueError, match='SCIENTIFIC_BOOTSTRAP_SCANNER_CALIBRATION_CASE'):
        results.design_record(world.conn, row, 'budget_calibration', {'document_sha256': 'f'*64}, {})


def test_raw_decision_must_be_original_without_cached_case_id():
    with pytest.raises(ValueError, match='RAW_ORIGINAL_RETURN_REQUIRED'):
        boot._decision(safety.Decision('allow', 'allowed', 'p', 's', True, 'existing'))


def test_migration_custody_has_stable_owner_unique_and_original_terminal_guards():
    sql = (boot.ROOT/'services/api/migrations/063_scanner_engineering_bootstrap.sql').read_text()
    assert 'owner_key text NOT NULL UNIQUE' in sql and 'UNIQUE(profile_sha256,phase)' in sql
    assert "OLD.status<>'started'" in sql and "TG_OP='DELETE'" in sql
    assert 'NEW.reserved_scans<>OLD.reserved_scans+1' in sql
