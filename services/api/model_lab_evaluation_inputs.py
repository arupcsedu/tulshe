"""Read-only canonical inputs for local CPU evaluation, never model admission.

The runner uses two short read-only transactions around byte/decode work. No
caller supplies a job, asset, path, measurement or positive qualification flag.
"""
from copy import deepcopy
from pathlib import Path
from types import ModuleType

from .db import digest


def require(value, code):
    if not value: raise ValueError('EVALUATION_INPUT_'+code)


def capture(conn, profile):
    """Resolve the original completed pair and current editing authority.

    All returned paths are deliberately absent. ``assets`` contains server
    rows for the normal retained/encrypted asset reader, not public output.
    Canonical child verification also checks the original reference's rights
    and bytes. No workspace/parent row locks are acquired by this bridge.
    """
    from . import assets, model_lab_curriculum as core, model_lab_production as parent
    from . import model_lab_production_jobs as children
    from . import retention, jobs as job_api
    root = Path(__file__).resolve().parents[2]
    for module in [assets, core, parent, children, retention, job_api]:
        name = module.__name__.replace('.', '/')+'.py'
        require(type(module) is ModuleType and Path(module.__file__).resolve() == root/name, 'SOURCE_ORIGIN')
    row = core._find(conn, profile['campaign_id'], profile['workspace_id'], lock=False)
    require(conn.execute("SELECT 1 FROM users u JOIN memberships m ON m.user_id=u.id WHERE u.id=%s AND u.is_staff=true AND u.deleted_at IS NULL AND m.workspace_id=%s AND m.role IN ('owner','admin','editor')",
        (profile['operator_id'], profile['workspace_id'])).fetchone(), 'STAFF_PERMISSION')
    core.require_current(conn, row, lock=False)
    require(type(row['head_epoch']) is int and type(profile['head_epoch']) is int and row['head_epoch'] == profile['head_epoch']
        and row['config_sha256'] == profile['campaign_config_sha256'], 'CAMPAIGN_CHANGED')
    original = conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',
        (profile['experiment_id'], profile['workspace_id'])).fetchone()
    require(original and original['status'] == 'completed' and original['operation'] == 'production_evaluation'
        and digest(original['config']) == original['config_sha256']
        and original['config_sha256'] == profile['experiment_config_sha256'], 'ORIGINAL_PARENT')
    cfg = original['config']; pair = cfg['production']
    require(not cfg.get('campaign_safety') and pair['campaign_id'] == row['id']
        and pair['head_epoch'] == row['head_epoch'] and pair['workspace_id'] == row['workspace_id']
        and cfg['dataset']['digest'] == profile['dataset_digest'], 'PAIR_SCOPE')
    receipt = parent.canonical_parent_receipt(conn, original['id'], row['workspace_id'])
    require(receipt['state'] == 'completed' and receipt['all_agent_jobs_completed'] is True
        and receipt['campaign_id'] == row['id'] and receipt['head_epoch'] == row['head_epoch'], 'ORIGINAL_AGENTS')
    jobs = children._children(conn, original)
    require(len(jobs) == 2, 'EXACT_TWO_VARIANTS')
    selected = {}; asset_rows = {}
    samples = cfg['evaluation']['samples']
    require(type(samples) is list and len(samples) == 1 and type(samples[0]['seed']) is int
        and samples[0]['seed'] == pair['parameters']['seed']
        and samples[0]['prompt_digest'] == receipt['prompt_digest'], 'FROZEN_SAMPLE')
    sample = samples[0]
    for job in jobs:
        require(job['workspace_id'] == row['workspace_id'] and job['state'] == 'completed'
            and not job['payload'].get('content_removed') and not retention.expired(job), 'JOB_RETENTION')
        # Public get_job rejects an archived/deleted source project.
        require(job_api.get_job(conn, row['workspace_id'], job['id'])['id'] == job['id'], 'PROJECT_SCOPE')
        child = children.canonical_child_receipt(conn, job['id'], row['workspace_id'])
        variant = child['variant']
        require(variant in {'baseline', 'candidate'} and variant not in selected
            and child['experiment_id'] == original['id'] and child['experiment_config_sha256'] == original['config_sha256']
            and child['pair_digest'] == receipt['pair_digest']
            and child['settings_digest'] == receipt['settings_digest'] and child['prompt_digest'] == receipt['prompt_digest']
            and child['state'] == 'completed' and all(child.get(key) is True for key in
                ['native_execution_verified', 'native_process_drained', 'prior_profile_restored', 'original_sources_unchanged']),
            'ORIGINAL_CHILD')
        # Hash the private complete receipt, but never export its raw lease.
        full_child_digest = digest(child)
        child = {key: value for key, value in child.items() if key != 'native_worker_lease'}
        asset = assets.get_asset(conn, row['workspace_id'], child['asset_id'])
        manifest = asset['metadata']['manifest']
        require(asset['status'] == 'ready' and asset['mime_type'] == 'video/mp4'
            and asset['workspace_id'] == row['workspace_id'] and asset['checksum'] == child['output_sha256']
            and type(asset['size_bytes']) is int and asset['size_bytes'] == child['output_size_bytes']
            and 0 < asset['size_bytes'] <= profile['limits']['encoded_bytes_per_variant'], 'ASSET_BINDING')
        geometry = {key: manifest[key] for key in ['width', 'height', 'frame_count', 'frame_rate']}
        require(all(type(value) is int and value > 0 for value in geometry.values())
            and 2 <= geometry['frame_count'] <= profile['limits']['frames']
            and 32 <= min(geometry['width'], geometry['height'])
            and geometry['width']*geometry['height'] <= 1048576
            and geometry['frame_count']*geometry['width']*geometry['height']*3 <= profile['limits']['decoded_bytes_per_variant'],
            'DECODE_BOUNDS')
        leases = conn.execute('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal', (job['id'],)).fetchall()
        outbox = conn.execute('SELECT * FROM outbox WHERE job_id=%s', (job['id'],)).fetchone()
        require(len(leases) == 1 and type(leases[0]['claim_ordinal']) is int and leases[0]['claim_ordinal'] == 1
            and leases[0]['clock_anomaly'] is False
            and leases[0]['closed_at'] is not None and leases[0]['close_reason'] == 'completed'
            and outbox and outbox['done'] is True and outbox['lease_token'] is None, 'ORIGINAL_WORKER_CLOSED')
        purge = conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s', (job['id'],)).fetchone()
        require(purge and purge['workspace_id'] == row['workspace_id'] and purge['route'] == job['payload']['route']
            and purge['state'] == 'done' and type(purge['attempts']) is int and purge['attempts'] >= 1
            and purge['last_error_class'] is None and purge['updated_at'] >= leases[0]['closed_at'], 'RUNTIME_PURGE_ACK')
        stable_asset = {key: (asset[key].isoformat() if hasattr(asset[key], 'isoformat') else asset[key])
            for key in ['id', 'workspace_id', 'project_id', 'status', 'mime_type', 'size_bytes', 'checksum', 'object_key', 'expires_at', 'metadata']}
        lease = {key: (value.isoformat() if hasattr(value, 'isoformat') else value)
                 for key, value in leases[0].items()}
        purge_view = {key: (value.isoformat() if hasattr(value, 'isoformat') else value) for key, value in purge.items()}
        selected[variant] = {'child': child, 'canonical_child_receipt_sha256': full_child_digest,
            'asset_metadata_sha256': digest(stable_asset), 'worker_closure_sha256': digest(lease),
            'runtime_purge_ack_sha256': digest(purge_view), 'geometry': geometry,
            'bindings': {'experiment_id': original['id'], 'job_id': job['id'], 'sample_id': sample['id'],
                'variant': variant, 'seed': sample['seed'], 'config_sha256': original['config_sha256'],
                'artifact_sha256': child['output_sha256'], 'prompt_sha256': child['prompt_digest'],
                'settings_sha256': child['settings_digest']}}
        asset_rows[variant] = deepcopy(asset)
    require(set(selected) == {'baseline', 'candidate'} and selected['baseline']['geometry'] == selected['candidate']['geometry']
        and selected['baseline']['child']['id'] != selected['candidate']['child']['id']
        and selected['baseline']['child']['asset_id'] != selected['candidate']['child']['asset_id'],
        'MATCHED_PAIR')
    value = {'schema_version': 'ltx-canonical-evaluation-inputs-v1', 'campaign_id': row['id'],
        'workspace_id': row['workspace_id'], 'operator_id': profile['operator_id'], 'head_epoch': row['head_epoch'],
        'campaign_config_sha256': row['config_sha256'], 'dataset_digest': profile['dataset_digest'],
        'parent': receipt, 'parent_receipt_sha256': digest(receipt), 'variants': selected}
    return {'content': value, 'content_sha256': digest(value), 'assets': asset_rows}


def unchanged(first, current):
    require(first['content_sha256'] == current['content_sha256'] and first['content'] == current['content'],
        'CANONICAL_AUTHORITY_CHANGED')


