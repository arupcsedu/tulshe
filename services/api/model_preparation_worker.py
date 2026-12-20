"""Operator-only consumer for explicitly registered cold profiles, default off.

No API worker thread owns lifecycle. An original activation intent precedes every
controller handoff; uncertain handoffs are observed, never replayed.
"""
from __future__ import annotations
import argparse,ctypes,hashlib,json,os,secrets,stat,time
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from . import model_preparation as prep,config
from .db import transaction,now,jsonb,audit
from .errors import fail
SESSION_LOCK=7092142

def error(code,message):return {'code':code,'message':message}
def exact_installed(ctl,docker,profile):
    deployment=ctl.applied(docker);record=deployment['cells'].get(profile['controller_key'])
    if not record or {k:record[k]for k in('id','image','fingerprint')}!=profile['cell']:raise ValueError('installed_cell_changed')
    row=docker.inspect(record['id']);ctl.attest_clone(profile['controller_key'],row,record)
    if ctl.CELLS[profile['controller_key']].device!=prep.profile_device(profile):raise ValueError('preparation_gpu_outside_scope')
    return record,row

def activation_identity(row,profile,token):
    return {'schema_version':'model-preparation-activation-v1','profile_id':profile['profile_id'],'controller_key':profile['controller_key'],
        'physical_device':prep.profile_device(profile),'cell':dict(profile['cell']),'inventory_sha256':row['inventory_sha256'],'activation_token_sha256':hashlib.sha256(token.encode()).hexdigest()}

def current_profile(conn,row):
    user=conn.execute('SELECT id FROM users WHERE id=%s AND deleted_at IS NULL',(row['user_id'],)).fetchone()
    workspace=conn.execute("SELECT w.*,m.role FROM workspaces w JOIN memberships m ON m.workspace_id=w.id WHERE w.id=%s AND m.user_id=%s AND m.role IN ('owner','admin','editor')",(row['workspace_id'],row['user_id'])).fetchone()
    if not user or not workspace:raise ValueError('preparation_access_removed')
    profile,inventory_sha=prep.resolve(conn,workspace,row['capability_id'])
    if profile!=row['profile']or inventory_sha!=row['inventory_sha256']or type(row['physical_device'])is not int or row['physical_device']!=prep.profile_device(profile):raise ValueError('original_preparation_changed')
    if row['state']in{'preparing','uncertain'}and(not row['activation_token']or row['started_at']is None or row['activation_intent']!=activation_identity(row,profile,row['activation_token'])):raise ValueError('original_activation_intent_changed')
    from .operations import assert_writer
    assert_writer(conn)
    return profile

def finish(conn,row,state,problem=None):
    ready_until=now()+timedelta(seconds=30)if state=='ready'else None
    conn.execute('UPDATE model_preparations SET state=%s,error=%s,ready_until=%s,finished_at=now() WHERE id=%s AND state=%s AND activation_token IS NOT DISTINCT FROM %s',(state,jsonb(problem)if problem else None,ready_until,row['id'],row['state'],row['activation_token']))
    if state=='ready':conn.execute('UPDATE model_preparation_device SET profile_id=%s,protected_until=%s WHERE physical_device=%s',(row['profile_id'],ready_until,prep.profile_device(row['profile'])))

def runtime_purge_busy(conn,device,profile=None):
    """Do not stop an endpoint before its private payload deletion is acknowledged.

    A stopped original endpoint may be restored only for an exact pinned target;
    pending deletion for any peer on this device still blocks that activation.
    """
    if type(device)is not int or device not in {0,4}:raise ValueError('preparation_gpu_outside_scope')
    if profile is not None and prep.profile_device(profile)!=device:raise ValueError('preparation_gpu_outside_scope')
    from services.workers.gpu_policy import physical_device
    rows=conn.execute("SELECT p.route,j.payload FROM runtime_purges p JOIN jobs j ON j.id=p.job_id WHERE p.state='pending' LIMIT 10001").fetchall()
    if len(rows)>10000:return True
    try:
        for row in rows:
            payload=row['payload']
            if row['route']!=payload.get('route'):return True
            if physical_device(payload,'two-a100')!=device:continue
            if (profile is None or payload.get('capability_id')!=profile['capability_id']or row['route']!=profile['route']
                or any(payload.get(key)!=value for key,value in prep.public_pins(profile['pins']).items())):return True
    except (AttributeError,KeyError,TypeError,ValueError):return True
    return False

def busy(conn,device=0,profile=None):
    if type(device)is not int or device not in {0,4}:raise ValueError('preparation_gpu_outside_scope')
    from services.workers.gpu_policy import physical_device
    rows=conn.execute("SELECT payload FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled') LIMIT 10001").fetchall()
    if len(rows)>10000:return True
    try:
        if any(physical_device(row['payload'],'two-a100')==device for row in rows):return True
    except ValueError:return True
    if runtime_purge_busy(conn,device,profile):return True
    if conn.execute('SELECT 1 FROM execution_leases WHERE physical_device=%s AND closed_at IS NULL LIMIT 1',(device,)).fetchone():return True
    if conn.execute("SELECT 1 FROM admin_actions WHERE kind='training.music_verify' AND state IN ('queued','running') LIMIT 1").fetchone():return True
    if conn.execute("SELECT 1 FROM native_training_actions WHERE device=%s AND execution_state IN ('preparing','running','uncertain') LIMIT 1",(device,)).fetchone():return True
    from .capacity import device_unavailable
    return device_unavailable(device)

@contextmanager
def controller_gate(ctl,docker,key):
    """Exact unchanged ctl.activate preconditions, yielding its owned handoff.

    Only intent commit is inserted after authoritative maintenance+idle. The
    existing activate_owned retains stop, physical drain, ready and fault checks.
    """
    ctl.status(docker)
    deployment=ctl.applied(docker)
    ctl.require(key in deployment['cells'],'The requested cold profile is not installed; install its reviewed stopped cell first.')
    cell=ctl.CELLS[key];ctl.require_device(cell.device,ctl.DEFAULT_PROFILE)
    owned={record['id']for record in deployment['cells'].values()}
    blocked=ctl.foreign_allocations(docker,cell.device,owned)
    ctl.require(not blocked,'Foreign GPU allocation blocks activation: '+', '.join(blocked))
    ctl.assert_activation_faults_clear(cell.device)
    with ctl.admission_maintenance(cell.device):yield deployment

class Consumer:
    def __init__(self,ctl=None,docker=None):
        if ctl is None:from infra.gpu import two_a100 as ctl
        with transaction()as conn:self.identity=prep.main_identity(conn);self.inventory_sha=prep.inventory(conn)[1]
        self.database_url=config.DATABASE_URL;self.data_root=config.DATA_ROOT
        self.ctl=ctl;self.docker=docker or ctl.Docker();self.owned_docker=docker is None
    def binding(self,conn):
        if config.DATABASE_URL!=self.database_url or config.DATA_ROOT!=self.data_root or prep.main_identity(conn)!=self.identity or prep.inventory(conn)[1]!=self.inventory_sha:raise ValueError('immutable_operator_binding_changed')
        if not prep.enabled():raise ValueError('preparation_flag_withdrawn')
    def once(self):
        if not prep.enabled():return False
        from .db import psycopg,dict_row
        with psycopg.connect(self.database_url,row_factory=dict_row,autocommit=True)as session:
            if not session.execute('SELECT pg_try_advisory_lock(%s) owned',(SESSION_LOCK,)).fetchone()['owned']:return False
            try:
                with self.ctl.exclusive():return self.locked_once()
            except BlockingIOError:return False
            finally:session.execute('SELECT pg_advisory_unlock(%s)',(SESSION_LOCK,))
    def ready(self,profile,container):
        from .capacity import device_unavailable
        device=prep.profile_device(profile)
        if not container['State']['Running']or device_unavailable(device):return False
        try:self.ctl.assert_activation_faults_clear(device)
        except Exception:return False
        if not prep.live(profile):return False
        if device_unavailable(device):return False
        try:self.ctl.assert_activation_faults_clear(device)
        except Exception:return False
        return True
    def locked_once(self):
        selected=None;chosen=None
        with transaction()as conn:
            self.binding(conn)
            # Match the API: workspace before queue before writer/receipt rows.
            first=conn.execute("SELECT * FROM model_preparations WHERE state IN ('preparing','uncertain','queued') ORDER BY CASE WHEN state IN ('preparing','uncertain') THEN 0 ELSE 1 END,created_at,id LIMIT 1").fetchone()
            if first is None:return False
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(first['workspace_id'],)).fetchone()
            conn.execute('SELECT pg_advisory_xact_lock(%s)',(prep.QUEUE_LOCK,))
            conn.execute("UPDATE model_preparations SET state='expired',finished_at=now(),error=%s WHERE state='queued' AND queued_until<=now()",(jsonb(error('preparation_expired','The model preparation waiting limit expired. No credits were reserved.')),))
            row=conn.execute('SELECT * FROM model_preparations WHERE id=%s FOR UPDATE',(first['id'],)).fetchone()
            if row is None or row['state']not in{'queued','preparing','uncertain'}:return False
            try:profile=current_profile(conn,row);record,container=exact_installed(self.ctl,self.docker,profile)
            except Exception:
                if row['state']=='queued':finish(conn,row,'failed',error('preparation_withdrawn','This model preparation is no longer eligible. No credits were reserved.'))
                elif row['state']=='preparing':finish(conn,row,'uncertain',error('preparation_reconciliation_required','The original preparation needs operator reconciliation. No credits were reserved.'))
                return False
            if self.ready(profile,container):
                self.binding(conn);current_profile(conn,row);finish(conn,row,'ready');audit(conn,row['workspace_id'],row['user_id'],'model.preparation_ready',row['id'],{'profile_id':row['profile_id'],'generation_calls':0});return True
            if row['state']=='uncertain':return False
            if row['state']=='preparing':
                finish(conn,row,'uncertain',error('preparation_reconciliation_required','The original preparation outcome is unknown. An operator must reconcile it; do not submit another preparation.'));return True
            device=prep.profile_device(profile)
            protection=conn.execute('SELECT * FROM model_preparation_device WHERE physical_device=%s FOR UPDATE',(device,)).fetchone()
            if protection is None:raise ValueError('preparation_device_unregistered')
            if protection['protected_until']and protection['protected_until']>now()and protection['profile_id']!=profile['profile_id']:return False
            if busy(conn,device,profile):return False
            selected=row
        if selected is None:return False
        try:
            # A rejected maintenance/idle gate has no consumed activation intent.
            with controller_gate(self.ctl,self.docker,selected['profile']['controller_key'])as deployment:
                with transaction()as conn:
                    self.binding(conn);conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(selected['workspace_id'],)).fetchone();row=conn.execute('SELECT * FROM model_preparations WHERE id=%s FOR UPDATE',(selected['id'],)).fetchone()
                    if not row or row['state']!='queued':return False
                    if row['queued_until']<=now():finish(conn,row,'expired',error('preparation_expired','The model preparation waiting limit expired. No credits were reserved.'));return True
                    profile=current_profile(conn,row);record,container=exact_installed(self.ctl,self.docker,profile)
                    if deployment['cells'].get(profile['controller_key'])!=record:raise ValueError('controller_changed_inside_gate')
                    # The authoritative idle check may observe a job becoming
                    # terminal after the first eligibility transaction. Its
                    # purge intent commits with that terminal transition.
                    if runtime_purge_busy(conn,prep.profile_device(profile),profile):return False
                    token=secrets.token_hex(24);intent=activation_identity(row,profile,token)
                    chosen=conn.execute("UPDATE model_preparations SET state='preparing',started_at=now(),activation_token=%s,activation_intent=%s,error=NULL WHERE id=%s AND state='queued' RETURNING *",(token,jsonb(intent),row['id'])).fetchone()
                if chosen is None:return False
                # Recheck fresh operator configuration immediately at handoff.
                with transaction()as conn:
                    self.binding(conn);conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(chosen['workspace_id'],)).fetchone();profile=current_profile(conn,chosen)
                self.ctl.activate_owned(self.docker,profile['controller_key'],deployment)
            with transaction()as conn:
                self.binding(conn);conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(chosen['workspace_id'],)).fetchone();fresh=conn.execute('SELECT * FROM model_preparations WHERE id=%s FOR UPDATE',(chosen['id'],)).fetchone()
                if fresh['state']!='preparing'or fresh['activation_token']!=chosen['activation_token']:return False
                profile=current_profile(conn,fresh);record,container=exact_installed(self.ctl,self.docker,profile)
                if not self.ready(profile,container):raise ValueError('exact_live_health_missing')
                self.binding(conn);current_profile(conn,fresh)
                finish(conn,fresh,'ready');audit(conn,fresh['workspace_id'],fresh['user_id'],'model.preparation_ready',fresh['id'],{'profile_id':fresh['profile_id'],'generation_calls':0})
        except BaseException as problem:
            if chosen is None:
                if not isinstance(problem,Exception):raise
                return False # Known pre-handoff refusal; no lifecycle replay occurred.
            with transaction()as conn:
                fresh=conn.execute('SELECT * FROM model_preparations WHERE id=%s FOR UPDATE',(chosen['id'],)).fetchone()
                if fresh and fresh['state']=='preparing'and fresh['activation_token']==chosen['activation_token']:
                    finish(conn,fresh,'uncertain',error('preparation_reconciliation_required','The original preparation could not be confirmed. An operator must reconcile it. No credits were reserved.'))
            raise
        return True
    def close(self):
        if self.owned_docker:self.docker.client.close()

def publish_inventory(target,value):
    target=Path(target);parent=target.parent;before=parent.lstat()
    if parent.resolve()!=parent or not stat.S_ISDIR(before.st_mode)or before.st_uid!=os.getuid()or stat.S_IMODE(before.st_mode)&0o077:raise ValueError('private_inventory_directory_required')
    seal=(before.st_dev,before.st_ino,before.st_uid,stat.S_IMODE(before.st_mode));directory=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    def guard():
        linked=parent.lstat();opened=os.fstat(directory)
        if parent.resolve()!=parent or (linked.st_dev,linked.st_ino,linked.st_uid,stat.S_IMODE(linked.st_mode))!=seal or (opened.st_dev,opened.st_ino,opened.st_uid,stat.S_IMODE(opened.st_mode))!=seal:raise ValueError('inventory_directory_changed')
    try:
        guard();name='.'+target.name+'.'+secrets.token_hex(12)
        descriptor=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
        with os.fdopen(descriptor,'w')as stream:
            created=os.fstat(stream.fileno());json.dump(value,stream,sort_keys=True);stream.write('\n');stream.flush();os.fsync(stream.fileno())
        guard();libc=ctypes.CDLL(None,use_errno=True);rename=libc.renameat2;rename.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];rename.restype=ctypes.c_int
        if rename(directory,os.fsencode(name),directory,os.fsencode(target.name),1)!=0:raise ValueError('inventory_no_replace_publication_failed')
        guard();os.fsync(directory);guard();linked=os.stat(target.name,dir_fd=directory,follow_symlinks=False)
        if not stat.S_ISREG(linked.st_mode)or linked.st_nlink!=1 or stat.S_IMODE(linked.st_mode)!=0o600 or (linked.st_dev,linked.st_ino)!=(created.st_dev,created.st_ino):raise ValueError('published_inventory_identity_changed')
    finally:os.close(directory) # Unknown/prepared/published bytes are retained, never removed or adopted.

def write_inventory(path,*,allow_unavailable_optional=False):
    """Explicit operator snapshot creation; Docker GET/SQL SELECT, no activation."""
    if os.getenv('TULSHE_MODEL_PREPARATION_OPERATOR')!='1':raise ValueError('explicit_operator_inventory_required')
    if type(allow_unavailable_optional)is not bool:raise ValueError('explicit_optional_inventory_policy_required')
    from infra.gpu import two_a100 as ctl
    target=Path(path).absolute()
    if target.resolve()!=target or target.parent!=prep.ROOT/'.data/model-preparation'or target.exists():raise ValueError('new_operator_inventory_only')
    with transaction()as conn:database=prep.main_identity(conn)
    docker=ctl.Docker()
    try:
        with ctl.exclusive():
            deployment=ctl.applied(docker);profiles={}
            for capability_id in sorted(prep.configured_profiles()):
                from services.workers.media.native.validation import MediaError
                try:profile=prep.runtime_profile(capability_id)
                except(OSError,ValueError,TypeError,KeyError,MediaError):
                    if not allow_unavailable_optional or capability_id not in prep.OPTIONAL_FLAGS:raise
                    profiles[capability_id]=prep.unavailable_optional(capability_id);continue
                record=deployment['cells'].get(profile['controller_key'])
                if not record:raise ValueError('installed_cell_missing')
                row=docker.inspect(record['id']);ctl.attest_clone(profile['controller_key'],row,record)
                if record['image']!=profile['pins']['runtime_image_digest']or ctl.CELLS[profile['controller_key']].device!=prep.profile_device(profile):raise ValueError('installed_cell_pins_changed')
                profiles[capability_id]={**profile,'cell':{k:record[k]for k in('id','image','fingerprint')}}
            value={'schema_version':'model-preparation-inventory-v1','database':database,'controller_state':{'directory':str(prep.ROOT/'.data/two-a100'),'layout':str(prep.ROOT/'infra/gpu/two-a100.json')},'control_sources_sha256':prep.control_sources(),'operator_binding_sha256':prep.operator_binding(),'profiles':profiles}
            target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            publish_inventory(target,value)
    finally:docker.client.close()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--watch',action='store_true');p.add_argument('--write-inventory');p.add_argument('--allow-unavailable-optional',action='store_true');a=p.parse_args()
    if a.allow_unavailable_optional and not a.write_inventory:p.error('--allow-unavailable-optional requires --write-inventory')
    if a.write_inventory:write_inventory(a.write_inventory,allow_unavailable_optional=a.allow_unavailable_optional);return
    if not prep.enabled():raise SystemExit('Model preparation is disabled.')
    consumer=Consumer()
    try:
        while True:
            try:worked=consumer.once()
            except Exception:worked=False # Durable original state and fences remain; no automatic handoff replay.
            if not a.watch:break
            time.sleep(1 if worked else 2)
    finally:consumer.close()
if __name__=='__main__':main()
