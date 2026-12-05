"""Private source/policy contracts with an explicit in-memory SQL substitute.

No database, services, scanner, model or GPU is accessed by these tests.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import hashlib
import importlib.util
from pathlib import Path
import sys

from fastapi import HTTPException
from PIL import Image
import pytest

from services.api import assets, db

BASE = Path(__file__).resolve().parents[2]
INSTALLED_RUNTIME = Path(assets.__file__).resolve().parents[2] / 'services/workers/image/pair_reference.py'
RUNTIME = (INSTALLED_RUNTIME if INSTALLED_RUNTIME.is_file() else
           BASE / 'pair-runtime-candidate/services/workers/image/pair_reference.py')


def load(name, path):
    previous = sys.modules.get(name)
    if previous is not None and Path(previous.__file__).resolve() == path.resolve():
        return previous
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    package, attribute = name.rsplit('.', 1)
    setattr(importlib.import_module(package), attribute, module)
    spec.loader.exec_module(module)
    return module


pair = load('services.workers.image.pair_reference', RUNTIME)
api = load('services.api.image_pair_candidate', Path(__file__).resolve().parents[1] / 'services/api/image_pair.py')


class MemorySQL:
    """Only source/helper statements are admitted; this never opens a database."""
    def __init__(self, rows):
        self.rows, self.rights, self.jobs, self.queries = rows, set(), {}, []
        self.value = None
    def execute(self, query, parameters):
        self.queries.append((query, parameters))
        self.value = None
        if query.startswith('SELECT * FROM assets'):
            ident, workspace, project = parameters
            row = self.rows.get(ident)
            if (row and (row['workspace_id'], row['project_id'], row['status']) == (workspace, project, 'ready')
                    and row['expires_at'] > api.now()):
                self.value = deepcopy(row)
        elif query.startswith('SELECT 1 FROM rights_withdrawals'):
            if parameters in self.rights:
                self.value = {'present': 1}
        elif query.startswith('SELECT payload FROM jobs'):
            job, workspace, project = parameters
            if (job, workspace, project) in self.jobs:
                self.value = {'payload': deepcopy(self.jobs[(job, workspace, project)])}
        elif query.startswith('SELECT id FROM workspaces'):
            self.value = {'id': parameters[0]}
        else:
            raise AssertionError('Unexpected helper SQL: ' + query)
        return self
    def fetchone(self):
        return self.value


@pytest.fixture
def world(tmp_path, monkeypatch):
    model = api.MODELS[pair.BASE_CAPABILITY]
    cap = {'id': pair.CAPABILITY, 'mode': 'image', 'route': api.ROUTE, 'model_id': model['model_id'],
           'release_id': pair.RELEASE, 'checkpoint_digest': model['checkpoint_digest'],
           'checkpoint_revision': model['revision'], 'runtime_version': 'diffusers==0.37.0',
           'runtime_image_digest': 'sha256:' + 'c' * 64, 'environment_profile': 'gpu-staging',
           'conditioning_adapter_digest': pair.source_digest(), 'limits': deepcopy(api.LIMITS)}
    rows, paths = {}, {}
    for index, color in enumerate(((20, 60, 100), (220, 130, 10))):
        ident = 'source_' + str(index)
        path = tmp_path / (ident + '.png')
        Image.new('RGB', (64, 64), color).save(path)
        path.chmod(0o600)
        paths[ident] = path
        rows[ident] = {'id': ident, 'workspace_id': 'workspace_pair', 'project_id': 'project_pair',
                       'status': 'ready', 'mime_type': 'image/png', 'size_bytes': path.stat().st_size,
                       'checksum': hashlib.sha256(path.read_bytes()).hexdigest(),
                       'metadata': {'width': 64, 'height': 64},
                       'expires_at': api.now() + timedelta(hours=index + 1)}
    sql = MemorySQL(rows)
    checks, unsafe = [], set()
    def safe(conn, row):
        assert conn is sql
        checks.append(row['id'])
        if row['id'] in unsafe:
            raise HTTPException(503, detail={'code': 'source_route_withdrawn'})
    monkeypatch.setattr(assets, 'assert_safe', safe)
    @contextmanager
    def transaction():
        yield sql
    monkeypatch.setattr(db, 'transaction', transaction)
    body = {'project_id': 'project_pair', 'input': {'prompt': 'Combine first shape with second color.',
             'asset_ids': ['source_0', 'source_1']}, 'parameters': {'width': 256, 'height': 256,
             'num_inference_steps': 4, 'seed': 42}}
    frozen = api.validate_quote(sql, 'workspace_pair', body, cap)
    quote = {**deepcopy(cap), **deepcopy(body), 'capability_id': cap['id'], 'workspace_id': 'workspace_pair',
             'conditioning_refs': frozen, 'retention_days': 30}
    return {'sql': sql, 'cap': cap, 'body': body, 'quote': quote, 'rows': rows, 'paths': paths,
            'checks': checks, 'unsafe': unsafe}


def denied(code, operation):
    with pytest.raises(HTTPException) as error:
        operation()
    assert error.value.detail['code'] == code


def manifest(world):
    q = world['quote']
    return {**pair.manifest(q['conditioning_refs'], q['workspace_id']),
            **{key: q[key] for key in ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest')},
            'upstream_revision': q['checkpoint_revision'], 'upstream_pipeline_sha256': pair.PIPELINE_SHA256,
            'generation_chains': 1, 'synthetic': False, 'qualified': False, 'human_reviewed': False,
            'quality_qualified': False, 'input_training_included': False, 'environment_profile': 'gpu-staging',
            'mime_type': 'image/png', 'width': 256, 'height': 256, 'num_inference_steps': 4, 'seed': 42,
            'expires_at': (api.source_expiry(q) - timedelta(minutes=10)).isoformat()}


def derived(world):
    q = world['quote']
    result = {**manifest(world), 'asset_id': 'derived', 'workspace_id': q['workspace_id'],
              'project_id': q['project_id'], 'job_id': 'pair_job'}
    row = {'id': 'derived', 'workspace_id': q['workspace_id'], 'project_id': q['project_id'],
           'metadata': {'manifest': result}, 'expires_at': api.source_expiry(q) - timedelta(minutes=10)}
    world['sql'].jobs[('pair_job', q['workspace_id'], q['project_id'])] = deepcopy(q)
    return row


def test_quote_freezes_both_originals_in_order_with_earliest_expiry(world):
    q = world['quote']
    assert [r['asset_id'] for r in q['conditioning_refs']['references']] == ['source_0', 'source_1']
    assert api.validate_accepted(world['sql'], q) == q['conditioning_refs']
    assert api.source_expiry(q) == world['rows']['source_0']['expires_at']
    assert all('INSERT ' not in query and 'UPDATE ' not in query for query, _ in world['sql'].queries)
    assert set(world['checks']) == {'source_0', 'source_1'}


@pytest.mark.parametrize('change', [
    {'asset_ids': []}, {'asset_ids': ['source_0']}, {'asset_ids': ['source_0', 'source_0']},
    {'asset_ids': ['source_0', 'source_1', 'source_2']}, {'asset_ids': ['source_0', 42]},
    {'reference_asset_id': 'source_0'}, {'mask': 'source_0'}, {'lyrics': ''}, {'master_asset_id': 'audio'},
    {'performer_consent': {'accepted': True}},
])
def test_closed_input_rejects_wrong_count_duplicates_and_unqualified_options(world, change):
    body = deepcopy(world['body']); body['input'].update(change)
    denied('unsupported_conditioning', lambda: api.validate_quote(world['sql'], 'workspace_pair', body, world['cap']))


@pytest.mark.parametrize('field,value', [('workspace_id', 'foreign'), ('project_id', 'foreign'),
                                      ('status', 'scanning'), ('status', 'rejected'), ('status', 'deleted')])
def test_current_source_scope_and_ready_state_are_required(world, field, value):
    world['rows']['source_1'][field] = value
    denied('image_pair_source_changed', lambda: api.validate_accepted(world['sql'], world['quote']))


@pytest.mark.parametrize('change', ['expiry', 'rights', 'hash', 'dimensions', 'bytes', 'duplicate-hash', 'safety'])
def test_source_mutation_or_withdrawal_blocks_accepted_work(world, change):
    second = world['rows']['source_1']
    if change == 'expiry': second['expires_at'] = api.now() - timedelta(seconds=1)
    elif change == 'rights': world['sql'].rights.add(('source_1', 'workspace_pair'))
    elif change == 'hash': second['checksum'] = 'e' * 64
    elif change == 'dimensions': second['metadata']['width'] = 96
    elif change == 'bytes': second['size_bytes'] += 1
    elif change == 'duplicate-hash': second['checksum'] = world['rows']['source_0']['checksum']
    else:
        world['unsafe'].add('source_1')
        denied('source_route_withdrawn', lambda: api.validate_accepted(world['sql'], world['quote']))
        return
    denied('image_pair_source_changed', lambda: api.validate_accepted(world['sql'], world['quote']))


@pytest.mark.parametrize('change', ['width', 'height-bool', 'too-many-pixels', 'too-many-bytes', 'mime', 'metadata'])
def test_source_technical_limits_are_admitted_before_dispatch(world, change):
    second = world['rows']['source_1']
    if change == 'width': second['metadata']['width'] = 65
    elif change == 'height-bool': second['metadata']['height'] = True
    elif change == 'too-many-pixels':
        for row in world['rows'].values(): row['metadata'].update(width=1024, height=1024)
    elif change == 'too-many-bytes': second['size_bytes'] = pair.MAX_REFERENCE_BYTES + 1
    elif change == 'mime': second['mime_type'] = 'image/svg+xml'
    else: second['metadata'] = {'manifest': []}
    denied('unsupported_conditioning', lambda: api.validate_quote(world['sql'], 'workspace_pair', world['body'], world['cap']))


@pytest.mark.parametrize('field,value', [('route', 'native-diffusers-image'), ('release_id', 'new-release'),
    ('conditioning_adapter_digest', 'e' * 64), ('runtime_version', 'unreviewed'), ('conditioning', {}),
    ('limits', {**api.LIMITS, 'supports_masks': True}), ('limits', {**api.LIMITS, 'max_reference_images': True})])
def test_pair_profile_is_separate_exact_and_mask_free(world, field, value):
    q = deepcopy(world['quote']); q[field] = value
    denied('image_pair_profile_changed', lambda: api.validate_accepted(world['sql'], q))


@pytest.mark.parametrize('change', ['source-order', 'source-sha', 'source-expiry', 'pipeline', 'steps', 'seed',
                                   'width', 'synthetic', 'quality', 'training', 'count-bool'])
def test_native_receipt_must_bind_sources_controls_and_unqualified_identity(world, change):
    value = manifest(world)
    if change == 'source-order': value['source_assets'].reverse()
    elif change == 'source-sha': value['source_assets'][1]['sha256'] = 'e' * 64
    elif change == 'source-expiry': value['reference_expires_at'] = value['reference_inputs'][1]['expires_at']
    elif change == 'pipeline': value['upstream_pipeline_sha256'] = 'e' * 64
    elif change == 'steps': value['num_inference_steps'] = 8
    elif change == 'seed': value['seed'] = 43
    elif change == 'width': value['width'] = 512
    elif change == 'synthetic': value['synthetic'] = True
    elif change == 'quality': value['quality_qualified'] = True
    elif change == 'training': value['input_training_included'] = True
    else: value['reference_count'] = True
    denied('image_pair_result_invalid', lambda: api.validate_output_binding(world['quote'], value))


def test_publication_rechecks_both_sources_and_cannot_extend_either_expiry(world):
    value = manifest(world)
    api.validate_result_publication(world['sql'], world['quote'], {'assets': [value]})
    value['expires_at'] = (api.source_expiry(world['quote']) + timedelta(seconds=1)).isoformat()
    denied('image_pair_result_invalid', lambda: api.validate_publication(world['sql'], world['quote'], value))
    world['rows']['source_1']['status'] = 'deleted'
    denied('image_pair_source_changed', lambda: api.validate_result_publication(world['sql'], world['quote'], {'assets': [manifest(world)]}))


def test_two_plaintext_lifetimes_are_scoped_and_originals_unchanged(world, monkeypatch):
    events = []
    @contextmanager
    def plaintext(row):
        events.append('enter-' + row['id'])
        try: yield world['paths'][row['id']]
        finally: events.append('exit-' + row['id'])
    monkeypatch.setattr(assets, 'plaintext', plaintext)
    originals = {ident: path.read_bytes() for ident, path in world['paths'].items()}
    with api.local_references(world['quote']) as local:
        assert [ref.asset_id for ref in local] == ['source_0', 'source_1']
        assert events == ['enter-source_0', 'enter-source_1']
    assert events[-2:] == ['exit-source_1', 'exit-source_0']
    assert {ident: path.read_bytes() for ident, path in world['paths'].items()} == originals


def test_partial_staging_failure_closes_first_source(world, monkeypatch):
    events = []
    @contextmanager
    def plaintext(row):
        if row['id'] == 'source_1': raise ValueError('inert decrypt refusal')
        try: yield world['paths'][row['id']]
        finally: events.append('first-closed')
    monkeypatch.setattr(assets, 'plaintext', plaintext)
    with pytest.raises(ValueError):
        with api.local_references(world['quote']): pytest.fail('Partial staging must not yield')
    assert events == ['first-closed']


def test_post_staging_withdrawal_cannot_yield_sources(world, monkeypatch):
    @contextmanager
    def plaintext(row):
        if row['id'] == 'source_1': world['sql'].rights.add(('source_1', 'workspace_pair'))
        yield world['paths'][row['id']]
    monkeypatch.setattr(assets, 'plaintext', plaintext)
    with pytest.raises(HTTPException):
        with api.local_references(world['quote']): pytest.fail('Withdrawn source must not dispatch')


def test_history_access_ignores_feature_withdrawal_but_requires_both_live_sources(world, monkeypatch):
    row = derived(world)
    monkeypatch.setenv('TULSHE_IMAGE_PAIR_ENABLED', '0')
    # A source-code upgrade changes serving pins, not already-safe source authority.
    monkeypatch.setattr(pair, 'source_digest', lambda: 'f' * 64)
    api.assert_asset_sources(world['sql'], row)
    world['rows']['source_1']['status'] = 'deleted'
    denied('image_pair_source_unavailable', lambda: api.assert_asset_sources(world['sql'], row))


@pytest.mark.parametrize('change', ['missing-job', 'foreign-project', 'binding', 'lineage', 'overlong'])
def test_issued_link_guard_refuses_changed_or_missing_original_dependency(world, change):
    row = derived(world)
    if change == 'missing-job': world['sql'].jobs.clear()
    elif change == 'foreign-project': row['project_id'] = 'foreign'
    elif change == 'binding': world['rows']['source_1']['checksum'] = 'e' * 64
    elif change == 'lineage': row['metadata']['manifest']['source_assets'].reverse()
    else: row['expires_at'] = api.source_expiry(world['quote']) + timedelta(seconds=1)
    denied('image_pair_source_unavailable', lambda: api.assert_asset_sources(world['sql'], row))


def test_dependency_cycles_fail_closed_and_context_resets(world, monkeypatch):
    row = derived(world)
    monkeypatch.setattr(assets, 'assert_safe', lambda conn, _source: api.assert_asset_sources(conn, row))
    denied('image_pair_source_unavailable', lambda: api.assert_asset_sources(world['sql'], row))
    assert api._VISITING.get() == ()


def test_other_image_assets_do_not_gain_pair_requirements(world):
    api.assert_asset_sources(world['sql'], {'metadata': {'manifest': {'capability_id': 'image-flux-klein'}}})


def copied_asset(world, monkeypatch):
    original = derived(world)
    original.update(status='ready', mime_type='image/png', size_bytes=100, checksum='d' * 64)
    world['rows']['derived'] = original
    source_manifest = original['metadata']['manifest']
    copied = {**deepcopy(original), 'id': 'copied', 'project_id': 'new-project',
              'expires_at': original['expires_at'] - timedelta(minutes=5)}
    copied['metadata']['manifest'].update(asset_id='copied', project_id='new-project',
        source_assets=[{'asset_id': original['id'], 'sha256': original['checksum']}],
        copied_from={'project_id': original['project_id'], 'revision': 1, 'asset_id': original['id'],
                     'sha256': original['checksum'], 'generated_at': source_manifest.get('created_at')})
    previous = assets.assert_safe
    def checked(conn, row):
        previous(conn, row)
        api.assert_asset_sources(conn, row)
    monkeypatch.setattr(assets, 'assert_safe', checked)
    return copied


def test_existing_project_copy_follows_original_sources_without_serving_renewal(world, monkeypatch):
    copied = copied_asset(world, monkeypatch)
    monkeypatch.setenv('TULSHE_IMAGE_PAIR_ENABLED', '0')
    api.assert_asset_sources(world['sql'], copied)
    world['sql'].rights.add(('source_1', 'workspace_pair'))
    denied('image_pair_source_unavailable', lambda: api.assert_asset_sources(world['sql'], copied))
    assert api._VISITING.get() == ()


@pytest.mark.parametrize('change', ['hash', 'retention', 'foreign-project', 'lineage', 'dimensions', 'copy-cycle'])
def test_project_copy_cannot_substitute_original_or_extend_retention(world, monkeypatch, change):
    copied = copied_asset(world, monkeypatch)
    if change == 'hash': copied['checksum'] = 'e' * 64
    elif change == 'retention': copied['expires_at'] += timedelta(hours=1)
    elif change == 'foreign-project': copied['metadata']['manifest']['copied_from']['project_id'] = 'other-project'
    elif change == 'lineage': copied['metadata']['manifest']['source_assets'][0]['asset_id'] = 'source_0'
    elif change == 'dimensions': copied['metadata']['manifest']['width'] = 512
    else: copied['metadata']['manifest']['copied_from']['asset_id'] = copied['id']
    denied('image_pair_source_unavailable', lambda: api.assert_asset_sources(world['sql'], copied))
    assert api._VISITING.get() == ()


@pytest.mark.parametrize('last,allowed', [(6, True), (9, False)])
def test_shared_dependency_dag_has_one_total_visit_budget_without_stale_memoization(world, monkeypatch, last, allowed):
    order = ['source_0', 'source_1']
    for index in range(2, last + 1):
        ident = 'dag_' + str(index)
        parents = [world['rows'][name] for name in order[-2:]]
        refs = {'references': [{'asset_id': row['id'], 'workspace_id': row['workspace_id'],
                'project_id': row['project_id'], 'sha256': row['checksum'], 'mime_type': row['mime_type'],
                'size_bytes': row['size_bytes'], 'width': 64, 'height': 64,
                'expires_at': row['expires_at'].isoformat()} for row in parents]}
        accepted = {**deepcopy(world['quote']), 'input': {'prompt': 'Original shared-DAG fixture.',
                     'asset_ids': [row['id'] for row in parents]}, 'conditioning_refs': refs}
        deadline = api.source_expiry(accepted)
        value = {**pair.manifest(refs, accepted['workspace_id']), 'asset_id': ident,
                 'workspace_id': 'workspace_pair', 'project_id': 'project_pair', 'job_id': 'job_' + ident,
                 'width': 64, 'height': 64}
        world['rows'][ident] = {'id': ident, 'workspace_id': 'workspace_pair', 'project_id': 'project_pair',
                               'status': 'ready', 'mime_type': 'image/png', 'size_bytes': 100,
                               'checksum': format(index, '064x'), 'metadata': {'manifest': value},
                               'expires_at': deadline}
        world['sql'].jobs[('job_' + ident, 'workspace_pair', 'project_pair')] = accepted
        order.append(ident)
    previous = assets.assert_safe
    def checked(conn, row):
        previous(conn, row)
        api.assert_asset_sources(conn, row)
    monkeypatch.setattr(assets, 'assert_safe', checked)
    before = len(world['sql'].queries)
    if allowed:
        api.assert_asset_sources(world['sql'], world['rows'][order[-1]])
    else:
        denied('image_pair_source_unavailable', lambda: api.assert_asset_sources(world['sql'], world['rows'][order[-1]]))
    # Depth stays below16 in both fixtures. This bound covers all repeated
    # shared ancestors, including non-pair original source checks and SQL reads.
    assert len(world['sql'].queries) - before <= 3 * (api.MAX_DEPENDENCY_CHECKS + 1)
    assert api._DEPENDENCY_CHECKS.get() is None and api._VISITING.get() == ()
    # A prior overflow does not poison an unrelated later authorized request.
    api.assert_asset_sources(world['sql'], derived(world))
    assert api._DEPENDENCY_CHECKS.get() is None and api._VISITING.get() == ()
