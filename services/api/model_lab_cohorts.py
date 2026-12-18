"""Trusted, metadata-only final-cohort declarations and pre-read exposure fences.

These local operator helpers never read a referenced video, reference, pose or
camera array. Technical import validation is not semantic exposure. Prior
train/validation designation is conservatively ineligible for a fresh final
cohort, and a recorded final exposure stays spent across immutable revisions.
No route or caller-supplied completion/quality decision is provided here.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from . import model_lab_curriculum as core
from .db import audit, digest, jsonb
from .errors import fail

SHA = re.compile(r'^[0-9a-f]{64}$')
GROUP = re.compile(r'^scn[0-9]{5}$')
VIDEO = re.compile(r'^raw/Kubric5D_tiny/(scn[0-9]{5})/rgb/(cam(?:0[0-9]|1[0-5]))\.mp4$')
LIMIT = 32 * 1024 * 1024
MAX_IMPORTS = 128


def _read(path, limit=LIMIT):
    """One bounded private metadata file; no path supplied by a JSON record."""
    path = Path(path).absolute()
    if path.resolve() != path:
        raise ValueError('COHORT_METADATA_PATH')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1
                or not 0 < info.st_size <= limit):
            raise ValueError('COHORT_METADATA_FILE')
        chunks = []
        remaining = info.st_size + 1
        while remaining:
            chunk = os.read(fd, min(remaining, 1024 * 1024))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b''.join(chunks)
        after = os.fstat(fd)
        if (len(raw) != info.st_size or after.st_size != info.st_size
                or after.st_mtime_ns != info.st_mtime_ns
                or after.st_ctime_ns != info.st_ctime_ns):
            raise ValueError('COHORT_METADATA_CHANGED')
        return raw
    finally:
        os.close(fd)


def _document(raw):
    # Reject duplicate keys and nonfinite values rather than silently accepting
    # a different interpretation of the immutable metadata.
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError('COHORT_DUPLICATE_JSON_KEY')
            value[key] = item
        return value
    def invalid(_):
        raise ValueError('COHORT_NONFINITE_JSON')
    value = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
    if type(value) is not dict:
        raise ValueError('COHORT_DOCUMENT')
    return value


def _operator(conn, campaign_id, workspace_id, operator_id):
    # Same workspace exclusion as setup/revision, then a stage-specific fence,
    # before acquiring campaign/head row locks. No capacity/GPU work is done.
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                 ('model-lab-curriculum:' + workspace_id,))
    scope = conn.execute('SELECT dataset_id FROM model_lab_campaigns WHERE id=%s AND workspace_id=%s',
                         (campaign_id, workspace_id)).fetchone()
    if scope:
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                     ('model-lab-curriculum-stage:' + workspace_id + ':' + scope['dataset_id'],))
    return core._operator_campaign(conn, campaign_id, workspace_id, operator_id)


def _imports(conn, row):
    receipts = conn.execute("SELECT r.content FROM model_lab_curriculum_receipts r JOIN model_lab_campaigns c ON c.id=r.campaign_id WHERE c.workspace_id=%s AND c.dataset_id=%s AND r.kind='dataset_import' AND r.source='importer' ORDER BY c.revision LIMIT %s",
                            (row['workspace_id'], row['dataset_id'], MAX_IMPORTS + 1)).fetchall()
    if len(receipts) > MAX_IMPORTS:
        raise ValueError('COHORT_IMPORT_HISTORY_LIMIT')
    contents = [r['content'] for r in receipts]
    for value in contents:
        if (value.get('status') != 'verified' or value.get('dataset_id') != row['dataset_id']
                or not SHA.fullmatch(str(value.get('manifest_digest', '')))):
            raise ValueError('COHORT_IMPORT_RECEIPT')
    current = [r['content'] for r in core._receipts(conn, row['id'])
               if r['kind'] == 'dataset_import' and r['source'] == 'importer']
    if len(current) != 1:
        raise ValueError('COHORT_IMPORT_REQUIRED')
    return contents, current[0]


def _manifest_paths(root):
    if (not root.is_absolute() or root.resolve() != root or not root.is_dir()
            or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077):
        raise ValueError('COHORT_PRIVATE_ROOT')
    directory = root / 'imports'
    if directory.resolve() != directory or not directory.is_dir():
        raise ValueError('COHORT_IMPORT_DIRECTORY')
    paths = {}; seen = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            seen += 1
            if seen > 1024:
                raise ValueError('COHORT_IMPORT_DIRECTORY_LIMIT')
            if not SHA.fullmatch(entry.name):
                continue
            if len(paths) >= MAX_IMPORTS or entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                raise ValueError('COHORT_IMPORT_DIRECTORY')
            path = directory / entry.name / 'manifest.json'
            manifest = _document(_read(path, 1024 * 1024))
            # The importer uses this exact canonical digest (ASCII escaping).
            from ml.ltx_lab.kubric import digest as import_digest
            value = dict(manifest)
            checksum = value.pop('manifest_digest', None)
            if (manifest.get('schema_version') != 'tulshe-kubric5d-import-v1'
                    or manifest.get('status') != 'validated' or manifest.get('import_id') != entry.name
                    or not SHA.fullmatch(str(checksum)) or import_digest(value) != checksum):
                raise ValueError('COHORT_MANIFEST_DIGEST')
            if checksum in paths:
                raise ValueError('COHORT_DUPLICATE_IMPORT')
            paths[checksum] = (manifest, entry.name)
    return paths


def _groups(root, manifest, import_id, receipt):
    if (type(manifest.get('source')) is not dict or type(manifest.get('splits')) is not dict
            or manifest.get('dataset_id') != receipt['dataset_id']
            or manifest['source'].get('sha256') != receipt.get('archive_sha256')
            or not SHA.fullmatch(str(receipt.get('archive_sha256', '')))
            or set(manifest.get('splits', {})) != {'train', 'validation', 'test'}):
        raise ValueError('COHORT_IMPORT_PINS')
    result = {}; all_ids = set(); all_fingerprints = set()
    for name in ('train', 'validation', 'test'):
        entry = manifest['splits'][name]
        expected = receipt.get('splits', {}).get(name, {})
        if (type(entry) is not dict or type(expected) is not dict
                or any(entry.get(k) != expected.get(k) for k in ('groups', 'records', 'sha256'))
                or type(entry.get('groups')) is not int or not 1 <= entry['groups'] <= 10000
                or type(entry.get('records')) is not int or not entry['groups'] <= entry['records'] <= 160000
                or not SHA.fullmatch(str(entry.get('sha256', '')))
                or entry.get('records_file') != f'imports/{import_id}/{name}.jsonl'):
            raise ValueError('COHORT_SPLIT_PINS')
        raw = _read(root / 'imports' / import_id / (name + '.jsonl'))
        if hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise ValueError('COHORT_SPLIT_DIGEST')
        groups = {}; count = 0
        for line in raw.splitlines():
            record = _document(line); group = record.get('group_id')
            video = VIDEO.fullmatch(str(record.get('video', '')))
            if type(record.get('provenance')) is not dict:
                raise ValueError('COHORT_SOURCE_GROUP_IDENTITY')
            fingerprint = record['provenance'].get('metadata_sha256')
            if (not GROUP.fullmatch(str(group)) or int(group[3:]) > 9999
                    or not video or video.group(1) != group
                    or record.get('sample_id') != group + '-' + video.group(2)
                    or record.get('split') != name or record.get('dataset_id') != receipt['dataset_id']
                    or not SHA.fullmatch(str(fingerprint))
                    or record.get('provenance', {}).get('archive_sha256') != receipt['archive_sha256']):
                raise ValueError('COHORT_SOURCE_GROUP_IDENTITY')
            current = groups.setdefault(group, {'fingerprint': fingerprint, 'samples': set()})
            if current['fingerprint'] != fingerprint or record['sample_id'] in current['samples']:
                raise ValueError('COHORT_SOURCE_GROUP_IDENTITY')
            current['samples'].add(record['sample_id']); count += 1
        if len(groups) != entry['groups'] or count != entry['records']:
            raise ValueError('COHORT_SPLIT_COUNTS')
        for group, value in groups.items():
            if group in all_ids or value['fingerprint'] in all_fingerprints:
                raise ValueError('COHORT_SOURCE_GROUP_ALIAS')
            all_ids.add(group); all_fingerprints.add(value['fingerprint'])
        result[name] = groups
    return result


def _selector(value, row, imported):
    if (set(value) != {'schema_version', 'campaign_id', 'head_epoch', 'dataset_manifest_digest',
                       'import_id', 'test_split_sha256', 'groups'}
            or value['schema_version'] != 'ltx-final-cohort-v1'
            or value['campaign_id'] != row['id'] or type(value['head_epoch']) is not int
            or value['head_epoch'] != row['head_epoch']
            or value['dataset_manifest_digest'] != imported['manifest_digest']
            or value['test_split_sha256'] != imported['splits']['test']['sha256']
            or not SHA.fullmatch(str(value['import_id']))
            or type(value['groups']) is not list or not 1 <= len(value['groups']) <= 10000
            or any(type(g) is not str or not GROUP.fullmatch(g) or int(g[3:]) > 9999 for g in value['groups'])
            or value['groups'] != sorted(set(value['groups']))):
        raise ValueError('COHORT_SELECTOR_PINS')


def register_final_cohort_from_file(conn, campaign_id, manifest_path, *, workspace_id, operator_id):
    """Declare whole sealed source groups before any final evaluation access.

    No semantic exposure is inferred from metadata reads. Revisions do not reset
    the stage-wide exclusion of prior train/validation designations/exposures.
    """
    row = _operator(conn, campaign_id, workspace_id, operator_id)
    try:
        value = _document(_read(manifest_path, 1024 * 1024))
        history, imported = _imports(conn, row)
        _selector(value, row, imported)
        root = core._dataset_root(); manifests = _manifest_paths(root)
        seen_ids = set(); seen_fingerprints = set(); current = None
        for previous in history:
            manifest, import_id = manifests[previous['manifest_digest']]
            groups = _groups(root, manifest, import_id, previous)
            for split in ('train', 'validation'):
                seen_ids.update(groups[split])
                seen_fingerprints.update(g['fingerprint'] for g in groups[split].values())
            if previous['manifest_digest'] == imported['manifest_digest']:
                if import_id != value['import_id']:
                    raise ValueError('COHORT_IMPORT_ID')
                current = groups['test']
        if current is None:
            raise ValueError('COHORT_IMPORT_REQUIRED')
        exposures = conn.execute('SELECT source_group_id,source_fingerprint FROM model_lab_heldout_exposures WHERE workspace_id=%s AND dataset_id=%s',
                                 (workspace_id, row['dataset_id'])).fetchall()
        # Own exact declaration remains replayable after its exposure marker.
        prior = conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s', (campaign_id,)).fetchone()
        for entry in exposures:
            seen_ids.add(entry['source_group_id']); seen_fingerprints.add(entry['source_fingerprint'])
        records = []
        for group in value['groups']:
            source = current.get(group)
            if source is None:
                raise ValueError('COHORT_NOT_TEST_GROUP')
            records.append({'source_group_id': group, 'source_fingerprint': source['fingerprint'],
                            'records': len(source['samples']), 'sample_ids_sha256': digest(sorted(source['samples']))})
        groups_digest = digest(records)
        cohort_digest = digest({'selector': value, 'groups_digest': groups_digest})
        if prior:
            if (prior['cohort_digest'] != cohort_digest or prior['groups_digest'] != groups_digest
                    or prior['group_records'] != records):
                fail(409, 'model_lab_final_cohort_exists', 'This campaign already has a different immutable final cohort.')
            return _summary(prior)
        if any(r['source_group_id'] in seen_ids or r['source_fingerprint'] in seen_fingerprints for r in records):
            fail(409, 'model_lab_final_cohort_not_fresh', 'Final groups must be fresh across prior train/validation designations and final exposures in this dataset stage.')
        saved = conn.execute('INSERT INTO model_lab_final_cohorts(campaign_id,workspace_id,dataset_id,head_epoch,dataset_manifest_digest,split_sha256,cohort_digest,group_records,groups_digest)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
            (campaign_id, workspace_id, row['dataset_id'], row['head_epoch'], imported['manifest_digest'], value['test_split_sha256'], cohort_digest, jsonb(records), groups_digest)).fetchone()
        audit(conn, workspace_id, operator_id, 'model_lab.final_cohort_declared', campaign_id,
              {'cohort_digest': cohort_digest, 'groups_digest': groups_digest, 'groups': len(records), 'metadata_only': True})
        return _summary(saved)
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        fail(409, 'model_lab_final_cohort_invalid', 'The private metadata, source-group identity or immutable cohort pins cannot be verified.')


def _summary(row):
    return {key: row[key] for key in ('campaign_id', 'dataset_id', 'head_epoch', 'dataset_manifest_digest', 'cohort_digest', 'groups_digest')} | {
        'groups': len(row['group_records']), 'records': sum(g['records'] for g in row['group_records']),
        'metadata_only': True, 'quality_qualified': False}


def register_heldout_exposure_from_file(conn, campaign_id, exposure_path, *, workspace_id, operator_id):
    """Persist the irreversible exposure fence BEFORE test access, without media.

    The trusted evaluator must call this inside its committed admission phase
    before opening test content. A marker does not prove an evaluation ran.
    """
    row = _operator(conn, campaign_id, workspace_id, operator_id)
    try:
        raw = _read(exposure_path, 1024 * 1024); value = _document(raw)
        cohort = conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s', (campaign_id,)).fetchone()
        if (not cohort or set(value) != {'schema_version', 'campaign_id', 'head_epoch', 'dataset_manifest_digest',
                                        'cohort_digest', 'purpose', 'recorded_before_read'}
                or value['schema_version'] != 'ltx-heldout-exposure-v1'
                or value['campaign_id'] != campaign_id or type(value['head_epoch']) is not int
                or value['head_epoch'] != row['head_epoch'] or value['head_epoch'] != cohort['head_epoch']
                or value['dataset_manifest_digest'] != cohort['dataset_manifest_digest']
                or value['cohort_digest'] != cohort['cohort_digest']
                or value['purpose'] != 'final_evaluation' or value['recorded_before_read'] is not True):
            raise ValueError('COHORT_EXPOSURE_PINS')
        imported = next(r['content'] for r in core._receipts(conn, campaign_id) if r['kind'] == 'dataset_import' and r['source'] == 'importer')
        if imported['manifest_digest'] != cohort['dataset_manifest_digest']:
            raise ValueError('COHORT_EXPOSURE_DATASET')
        checksum = hashlib.sha256(raw).hexdigest()
        prior = conn.execute('SELECT * FROM model_lab_heldout_exposures WHERE workspace_id=%s AND dataset_id=%s',
                             (workspace_id, row['dataset_id'])).fetchall()
        own = [p for p in prior if p['campaign_id'] == campaign_id]
        if own:
            if (len(own) != len(cohort['group_records']) or any(p['cohort_digest'] != cohort['cohort_digest'] or p['exposure_receipt_sha256'] != checksum for p in own)
                    or {(p['source_group_id'], p['source_fingerprint']) for p in own} != {(g['source_group_id'], g['source_fingerprint']) for g in cohort['group_records']}):
                raise ValueError('COHORT_EXPOSURE_CONFLICT')
            return {**_summary(cohort), 'exposure_receipt_sha256': checksum, 'exposure_recorded': True}
        used_ids = {p['source_group_id'] for p in prior}; used_fingerprints = {p['source_fingerprint'] for p in prior}
        if any(g['source_group_id'] in used_ids or g['source_fingerprint'] in used_fingerprints for g in cohort['group_records']):
            raise ValueError('COHORT_EXPOSURE_CONFLICT')
        for group in cohort['group_records']:
            conn.execute('INSERT INTO model_lab_heldout_exposures(workspace_id,dataset_id,source_group_id,source_fingerprint,campaign_id,cohort_digest,exposure_receipt_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)',
                (workspace_id, row['dataset_id'], group['source_group_id'], group['source_fingerprint'], campaign_id, cohort['cohort_digest'], checksum))
        audit(conn, workspace_id, operator_id, 'model_lab.final_cohort_exposure_recorded', campaign_id,
              {'cohort_digest': cohort['cohort_digest'], 'exposure_receipt_sha256': checksum, 'groups': len(cohort['group_records']), 'metadata_only': True})
        return {**_summary(cohort), 'exposure_receipt_sha256': checksum, 'exposure_recorded': True}
    except (OSError, ValueError, KeyError, TypeError, UnicodeError, StopIteration):
        fail(409, 'model_lab_heldout_exposure_invalid', 'The private exposure does not match the current immutable cohort or is already spent.')
