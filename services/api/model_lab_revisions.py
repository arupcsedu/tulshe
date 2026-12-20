"""Canonical campaign heads and quiescent revision changes; CPU metadata only."""
from contextlib import contextmanager
from copy import deepcopy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
from . import config, model_lab
from .db import audit,digest,jsonb,uid
from .errors import fail
from services.model_lab import curriculum as definitions


def head(conn,row,*,lock=False):
    return conn.execute('SELECT * FROM model_lab_curriculum_heads WHERE workspace_id=%s AND dataset_id=%s'+(' FOR UPDATE'if lock else''),
        (row['workspace_id'],row['dataset_id'])).fetchone()


def require_current(conn,row,*,lock=True):
    current=head(conn,row,lock=lock)
    if not current or current['campaign_id']!=row['id']or current['epoch']!=row['head_epoch']:
        fail(409,'campaign_superseded','This campaign is archived or its canonical head changed. Use the current revision.')
    if conn.execute('SELECT 1 FROM model_lab_campaigns WHERE workspace_id=%s AND dataset_id=%s AND revision>%s LIMIT 1',
        (row['workspace_id'],row['dataset_id'],row['revision'])).fetchone():
        fail(409,'campaign_superseded','A newer immutable revision exists; the canonical head must be reconciled before writing.')
    return current


def _private_directory(path):
    path=Path(path)
    if not path.is_absolute()or path.resolve()!=path or not path.is_dir():raise ValueError('REVISION_CONTROLLER_DIRECTORY')
    info=path.stat()
    if info.st_uid!=os.getuid()or info.st_mode&0o077:raise ValueError('REVISION_CONTROLLER_DIRECTORY')
    return path


def _clear_faults(root):
    seen=0
    def inspect(directory,depth=0):
        nonlocal seen
        if depth>4:raise ValueError('REVISION_CONTROLLER_FAULT_DEPTH')
        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            with os.scandir(fd)as entries:
                for entry in entries:
                    seen+=1
                    if seen>1024 or entry.name.endswith('.poison')or entry.is_symlink():
                        raise ValueError('REVISION_CONTROLLER_FENCED')
                    if entry.is_dir(follow_symlinks=False):inspect(directory/entry.name,depth+1)
        finally:os.close(fd)
    for directory in [root/'two-a100/devices/0',root/'two-a100/devices/4',root/'media-gpu4',root/'gpu1-shared',root/'resident-hardening/devices']:
        if directory.is_symlink():raise ValueError('REVISION_CONTROLLER_FENCED')
        if directory.exists():
            if directory.is_symlink()or not directory.is_dir():raise ValueError('REVISION_CONTROLLER_FENCED')
            inspect(directory)
    for device in [0,4]:
        marker=root/'two-a100/maintenance'/(str(device)+'.json')
        if marker.exists()or marker.is_symlink():raise ValueError('REVISION_CONTROLLER_MAINTENANCE')


@contextmanager
def revision_custody(conn,workspace_id):
    """Hold the existing controller/device mutexes and DB admission exclusion.

    No snapshot/certificate can assert idle. Locks, poison/maintenance and live
    admitted/uncertain work are checked independently, without stopping anything
    or importing Torch, invoking Docker or querying NVIDIA.
    """
    from . import capacity
    from services.workers.gpu_policy import physical_device,DEFAULT_PROFILE
    from .model_lab_curriculum import _private_record
    opened=[]
    try:
        capacity.lock(conn)
        root=Path(config.DATA_ROOT).absolute();state=_private_directory(root/'two-a100')
        _clear_faults(root)
        for path in [state/'controller.lock',state/'devices/4/gpu4.lock']:
            _private_directory(path.parent)
            fd=os.open(path,os.O_RDWR|os.O_NOFOLLOW)
            opened.append((path,fd));info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode)or info.st_uid!=os.getuid()or info.st_mode&0o077 or info.st_nlink!=1:
                raise ValueError('REVISION_CONTROLLER_LOCK')
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        _clear_faults(root)
        deployment,deployment_sha=_private_record(state/'applied.json')
        if deployment.get('profile')!='two-a100'or deployment.get('allowed_devices')!=[0,4]or type(deployment.get('cells'))is not dict or not deployment['cells']:
            raise ValueError('REVISION_CONTROLLER_IDENTITY')
        if conn.execute("SELECT 1 FROM model_lab_native_actions WHERE execution_state IN ('planned','preparing','running','uncertain','restoring') LIMIT 1").fetchone():
            raise ValueError('REVISION_NATIVE_ACTION_BUSY')
        if conn.execute("SELECT 1 FROM native_training_actions WHERE execution_state IN ('planned','preparing','running','uncertain') LIMIT 1").fetchone():
            raise ValueError('REVISION_NATIVE_TRAINING_BUSY')
        if conn.execute("SELECT 1 FROM model_lab_experiments WHERE workspace_id=%s AND status IN ('queued','running','cancel_requested') LIMIT 1",(workspace_id,)).fetchone():
            raise ValueError('REVISION_EXPERIMENT_BUSY')
        if conn.execute("SELECT 1 FROM admin_actions WHERE state IN ('queued','running')AND kind LIKE 'training.%%' LIMIT 1").fetchone():
            raise ValueError('REVISION_ADMIN_TRAINING_BUSY')
        for job in conn.execute("SELECT payload FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchall():
            if job['payload'].get('internal_purpose')=='model_lab'or physical_device(job['payload'],DEFAULT_PROFILE)==4:
                raise ValueError('REVISION_ADMITTED_JOB_BUSY')
        yield {'controller_deployment_sha256':deployment_sha,'device':4,'no_gpu_calls':True,
               'mutexes_held':True,'sql_work_idle':True,'faults_clear':True}
        _clear_faults(root)
        if _private_record(state/'applied.json')[1]!=deployment_sha:raise ValueError('REVISION_CONTROLLER_CHANGED')
        for path,fd in opened:
            before=os.fstat(fd);after=path.lstat()
            if (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino)or stat.S_ISLNK(after.st_mode):
                raise ValueError('REVISION_CONTROLLER_LOCK_CHANGED')
    except (OSError,ValueError,RuntimeError):
        fail(409,'campaign_revision_busy','A revision requires independently idle, drained and restored controller custody. No service was stopped.')
    finally:
        for _,fd in reversed(opened):os.close(fd)


def create(conn,request,campaign_id,body):
    from . import model_lab_curriculum as core
    user,workspace=model_lab.scope(conn,request,write=True)
    if (type(body)is not dict or set(body)!={'request_id','expected_head_epoch','reason'}
        or type(body['request_id'])is not str or not core.ID.fullmatch(body['request_id'])
        or type(body['expected_head_epoch'])is not int or body['expected_head_epoch']<1
        or type(body['reason'])is not str or not 20<=len(body['reason'].strip())or len(body['reason'])>2000 or '\0'in body['reason']):
        fail(422,'campaign_revision_invalid','Use a stable request ID, expected current epoch and a reason of 20 through 2000 characters.')
    try:body['reason'].encode('utf-8',errors='strict')
    except UnicodeError:fail(422,'campaign_revision_invalid','Use valid UTF-8 revision metadata.')
    key=request.headers.get('idempotency-key','')
    if not core.ID.fullmatch(key):fail(422,'idempotency_key_required','Use a stable bounded Idempotency-Key.')
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('model-lab-curriculum:'+workspace['id'],))
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('model-lab-curriculum-request:'+user['user_id']+':'+key,))
    from . import capacity
    capacity.lock(conn)
    parent=core._find(conn,campaign_id,workspace['id'])
    expected=digest({'workspace_id':workspace['id'],'supersedes_campaign_id':parent['id'],**body})
    prior=conn.execute('SELECT * FROM model_lab_campaigns WHERE(operator_id=%s AND idempotency_key=%s)OR(workspace_id=%s AND request_id=%s)FOR UPDATE',
        (user['user_id'],key,workspace['id'],body['request_id'])).fetchall()
    if prior:
        if (len(prior)!=1 or prior[0]['workspace_id']!=workspace['id']or prior[0]['operator_id']!=user['user_id']
            or prior[0]['idempotency_key']!=key or prior[0]['request_hash']!=expected):
            fail(409,'idempotency_conflict','This request belongs to a different immutable revision.')
        recovered=core._find(conn,prior[0]['id'],workspace['id'])
        return core._public(recovered,core._receipts(conn,recovered['id']))
    current=head(conn,parent,lock=True)
    if not parent['is_current']or not current or current['campaign_id']!=parent['id']or current['epoch']!=body['expected_head_epoch']:
        fail(409,'campaign_head_changed','The canonical campaign or epoch changed. Refresh the current revision before continuing.')
    stages=[]
    for dataset in definitions.DATASETS:
        record=conn.execute('SELECT h.campaign_id,h.epoch,c.head_epoch,c.revision,(SELECT max(newer.revision)FROM model_lab_campaigns newer WHERE newer.workspace_id=h.workspace_id AND newer.dataset_id=h.dataset_id)AS latest_revision FROM model_lab_curriculum_heads h JOIN model_lab_campaigns c ON c.id=h.campaign_id WHERE h.workspace_id=%s AND h.dataset_id=%s',(workspace['id'],dataset['id'])).fetchone()
        valid=bool(record and record['epoch']==record['head_epoch']and record['revision']==record['latest_revision'])
        closed=valid and definitions.derive(core._receipts(conn,record['campaign_id']))['closed']
        exists=bool(record)or bool(conn.execute('SELECT 1 FROM model_lab_campaigns WHERE workspace_id=%s AND dataset_id=%s LIMIT 1',(workspace['id'],dataset['id'])).fetchone())
        stages.append({'id':dataset['id'],'exists':exists,'closed':closed})
    position=next(i for i,s in enumerate(stages)if s['id']==parent['dataset_id'])
    if any(s['exists']and not s['closed']for s in stages[position+1:]):
        fail(409,'campaign_revision_busy','Finish or archive open later dataset stages before revising this earlier stage.')
    if any(not s['closed']for s in stages[:position]):
        fail(409,'campaign_revision_busy','Earlier dataset stages must close before this stage can be revised.')
    with revision_custody(conn,workspace['id'])as custody:
        core.pin_review_packet(conn,parent,optional=True)
        revision=parent['revision']+1;epoch=current['epoch']+1
        policy={**definitions.policy(),'dataset_id':parent['dataset_id'],'revision':revision,'head_epoch':epoch,
            'supersedes_campaign_id':parent['id'],'revision_reason':body['reason'],'revision_custody_sha256':digest(custody)}
        row=conn.execute('INSERT INTO model_lab_campaigns(id,workspace_id,operator_id,dataset_id,request_id,idempotency_key,request_hash,policy,config_sha256,revision,head_epoch,supersedes_campaign_id,revision_reason)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
            (uid('campaign'),workspace['id'],user['user_id'],parent['dataset_id'],body['request_id'],key,expected,jsonb(policy),digest(policy),revision,epoch,parent['id'],body['reason'])).fetchone()
        changed=conn.execute('UPDATE model_lab_curriculum_heads SET campaign_id=%s,epoch=%s WHERE workspace_id=%s AND dataset_id=%s AND campaign_id=%s AND epoch=%s RETURNING campaign_id',
            (row['id'],epoch,workspace['id'],parent['dataset_id'],parent['id'],body['expected_head_epoch'])).fetchone()
        if not changed:fail(409,'campaign_head_changed','The current head changed before revision publication.')
        audit(conn,workspace['id'],user['user_id'],'model_lab.campaign_revised',row['id'],
            {'supersedes_campaign_id':parent['id'],'revision':revision,'head_epoch':epoch,'custody_sha256':digest(custody)})
    created=core._find(conn,row['id'],workspace['id'])
    return core._public(created,[])
