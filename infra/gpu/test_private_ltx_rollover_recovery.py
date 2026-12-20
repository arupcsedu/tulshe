"""CPU fault controls. No actual daemon, PostgreSQL, hardware or model calls."""
from contextlib import contextmanager
from copy import deepcopy
import json
import pytest

from infra.gpu import private_ltx_rollover as base, private_ltx_rollover_recovery as tool
from infra.gpu.test_private_ltx_rollover import cell, GPU
from infra.gpu.test_two_a100 import world


@pytest.fixture
def original(cell, monkeypatch, tmp_path):
    w = cell
    # Simulate the exact historical failure boundary: durable original two files,
    # retained maintenance/fault, no rename-sent and no Docker effects.
    directory = base.operation_directory(w['expected'])
    directory.parent.mkdir(mode=0o700);directory.mkdir(mode=0o700)
    row = w['docker'].inspect(w['record']['id'])
    intent = {'schema_version':base.SCHEMA+'-intent','device':0,'gpu_uuid':GPU,'profile':base.KEY,
        'record':w['record'],'expected_record_sha256':w['expected'],
        'original_applied_sha256':base.digest(w['original']),'container_id':row['Id'],
        'container_fingerprint':base.ctl.fingerprint(row),'container_state':row['State'],
        'canonical_name':base.ctl.CELLS[base.KEY].name,
        'retired_name':base.ctl.CELLS[base.KEY].name+'-retired-'+w['expected'][:16],
        'sources':base.sources(),'model_starts':0,'model_stops':0}
    base.write(directory/'original-applied.json',w['original']);base.write(directory/'intent.json',base.packed(intent))
    marker=base.ctl.STATE/'maintenance/0.json';marker.parent.mkdir(mode=0o700)
    base.write(marker,base.packed({'owner':'a'*32,'device':0,'profile':base.ctl.DEFAULT_PROFILE})+b'\n')
    fault=base.ctl.STATE/'devices/0/controller.poison'
    base.ctl.fence_controller(0,{'reason':'private_ltx_rollover_uncertain','device':0,
        'expected_record_sha256':w['expected'],'journal':str(directory),'status_only':True})
    value={'schema_version':tool.SCHEMA+'-plan','deployment_root':str(base.ctl.ROOT),
        'expected_record_sha256':w['expected'],'gpu_uuid':GPU,'original_sources':intent['sources'],
        'original_intent_sha256':base.digest((directory/'intent.json').read_bytes()),
        'original_applied_sha256':base.digest(w['original']),
        'expected_fault_sha256':base.digest(fault.read_bytes()),'expected_marker_sha256':base.digest(marker.read_bytes()),
        'recovery_sources':tool.sources()}
    filename=tmp_path/'recovery-plan.json';base.write(filename,base.packed(value))
    w.update(plan=tool.validate_plan(filename,base.digest(filename.read_bytes())),directory=directory,
        marker=marker,fault=fault,original_intent=(directory/'intent.json').read_bytes())

    @contextmanager
    def guard(controls):
        tool._unchanged_controls(controls);w['events'].append(('admission',0));yield
    monkeypatch.setattr(tool,'admission_guard',guard)
    def release(controls):
        tool._unchanged_controls(controls)
        tool._remove_exact(*controls['fault']);tool._remove_exact(*controls['marker'])
    monkeypatch.setattr(tool,'release_controls',release)
    return w


def recover(w):return tool.recover(w['docker'],w['plan'])


def test_mount_order_only_is_canonicalized(cell, monkeypatch):
    w=cell;inspect=w['docker'].inspect;calls=[0]
    def reordered(name):
        row=inspect(name)
        if row:
            calls[0]+=1
            if calls[0]%2:row['Mounts']=list(reversed(row['Mounts']))
        return row
    monkeypatch.setattr(w['docker'],'inspect',reordered)
    result=base.retire(w['docker'],expected_record_sha256=w['expected'],gpu_uuid=GPU)
    assert result['status']=='completed'and len(w['docker'].operations)==1


def test_identity_preserves_each_mount_property_and_all_other_state():
    a={'Mounts':[{'Source':'/a','Destination':'/b','RW':False},{'Source':'/x','Destination':'/y','RW':True}],
        'State':{'Running':False},'Name':'/exact'}
    b=deepcopy(a);b['Mounts'].reverse()
    assert base.inspect_identity(a)==base.inspect_identity(b)
    b['Mounts'][0]['RW']=False
    assert base.inspect_identity(a)!=base.inspect_identity(b)
    b=deepcopy(a);b['State']['Running']=True
    assert base.inspect_identity(a)!=base.inspect_identity(b)
    assert a['Mounts'][0]['Source']=='/a'


def test_success_finishes_original_once_and_preserves_originals(original):
    w=original;result=recover(w)
    assert result['status']=='completed'and result['removed_keys']==[base.KEY]
    assert w['docker'].operations==[('rename',w['record']['id'],result['retired_name'])]
    assert (w['directory']/'intent.json').read_bytes()==w['original_intent']
    assert (w['directory']/'original-applied.json').read_bytes()==w['original']
    assert not(w['directory']/'rename-sent.json').exists()
    assert not w['fault'].exists()and not w['marker'].exists()
    assert len(w['docker'].rows)==len(w['rows_before'])
    assert result['model_starts']==result['model_stops']==result['container_removals']==result['gpu4_mutations']==0
    assert base.KEY not in json.loads((base.ctl.STATE/'applied.json').read_bytes())['cells']
    with pytest.raises(base.StatusOnly,match='NAMESPACE_EXISTS'):recover(w)
    assert len(w['docker'].operations)==1


def test_recovery_sent_and_intent_durable_before_only_rename(original,monkeypatch):
    w=original;rename=w['docker'].rename
    def guarded(ident,name):
        d=w['directory']/'presend-recovery-v1'
        assert(d/'intent.json').exists()and(d/'rename-sent.json').exists()
        assert w['fault'].exists()and w['marker'].exists()
        assert (base.ctl.STATE/'applied.json').read_bytes()==w['original']
        rename(ident,name)
    monkeypatch.setattr(w['docker'],'rename',guarded);recover(w)


@pytest.mark.parametrize('damage',['sent','extra','intent','applied','fault','marker','state','image','retired','sources','plan'])
def test_changed_original_or_controls_blocks_before_recovery_namespace(original,monkeypatch,damage):
    w=original
    if damage in {'sent','extra'}:base.write(w['directory']/('rename-sent.json'if damage=='sent'else'unknown.json'),b'{}')
    elif damage=='intent':(w['directory']/'intent.json').write_bytes(b'{}')
    elif damage=='applied':(base.ctl.STATE/'applied.json').write_bytes(b'{}')
    elif damage in {'fault','marker'}:w[damage].write_bytes(b'{}')
    elif damage=='state':w['docker'].rows[w['record']['id']]['State']['Running']=True
    elif damage=='image':w['docker'].rows[w['record']['id']]['Image']='sha256:'+'f'*64
    elif damage=='retired':
        other=deepcopy(w['docker'].rows[w['record']['id']]);other['Id']='f'*64
        other['Name']='/'+base.ctl.CELLS[base.KEY].name+'-retired-'+w['expected'][:16]
        w['docker'].rows[other['Id']]=other
    elif damage=='sources':monkeypatch.setattr(tool,'sources',lambda:{'changed':'f'*64})
    else:__import__('pathlib').Path(w['plan']['path']).write_bytes(b'{}')
    with pytest.raises((ValueError,RuntimeError,KeyError)):recover(w)
    assert not(w['directory']/'presend-recovery-v1').exists()
    assert w['docker'].operations==[]


@pytest.mark.parametrize('kind',['empty','partial','symlink'])
def test_existing_recovery_is_status_only_without_replay(original,tmp_path,kind):
    w=original;d=w['directory']/'presend-recovery-v1'
    if kind=='symlink':d.symlink_to(tmp_path)
    else:
        d.mkdir(mode=0o700)
        if kind=='partial':base.write(d/'intent.json',b'{')
    with pytest.raises(base.StatusOnly,match='NAMESPACE_EXISTS'):recover(w)
    assert w['docker'].operations==[]and w['fault'].exists()and w['marker'].exists()


@pytest.mark.parametrize('point',['idle','uuid','drain','admission'])
def test_live_blockers_keep_original_fences_and_zero_effects(original,monkeypatch,point):
    w=original
    def fail(*_):raise ValueError('synthetic blocked')
    if point in {'idle','drain'}:monkeypatch.setattr(base.ctl,'drained'if point=='drain'else'idle',fail)
    elif point=='uuid':
        from infra.gpu import ltx_campaign_probe
        monkeypatch.setattr(ltx_campaign_probe,'verify_physical_uuid',fail)
    else:monkeypatch.setattr(tool,'admission_guard',fail)
    with pytest.raises((ValueError,RuntimeError)):recover(w)
    assert w['docker'].operations==[]and w['fault'].exists()and w['marker'].exists()


@pytest.mark.parametrize('failure',['intent','sent','rename-before','rename-after','publish','receipt','release'])
def test_postclaim_failures_are_status_only_preserve_evidence_and_no_retry(original,monkeypatch,failure):
    w=original
    if failure in {'intent','sent','receipt'}:
        write=base.write
        name={'intent':'intent.json','sent':'rename-sent.json','receipt':'receipt.json'}[failure]
        def fail(filename,raw):
            if filename.parent.name=='presend-recovery-v1'and filename.name==name:raise OSError('synthetic write failure')
            return write(filename,raw)
        monkeypatch.setattr(base,'write',fail)
    elif failure.startswith('rename-'):w['docker'].fail_rename=(1,failure.split('-')[1])
    elif failure=='publish':monkeypatch.setattr(base,'replace_applied',lambda *_:(_ for _ in ()).throw(OSError('publication')))
    else:
        def release(controls):
            tool._remove_exact(*controls['fault']);raise OSError('marker release uncertainty')
        monkeypatch.setattr(tool,'release_controls',release)
    with pytest.raises(base.StatusOnly):recover(w)
    assert w['fault'].exists()and w['marker'].exists()
    assert(w['directory']/'intent.json').read_bytes()==w['original_intent']
    before=list(w['docker'].operations)
    with pytest.raises(base.StatusOnly,match='NAMESPACE_EXISTS'):recover(w)
    assert w['docker'].operations==before


def test_other_gpu4_fault_is_untouched(original):
    w=original;base.ctl.fence_controller(4,{'reason':'original GPU4 fault'})
    other=base.ctl.STATE/'devices/4/controller.poison';before=other.read_bytes()
    recover(w);assert other.read_bytes()==before


def test_unrelated_new_fault_or_marker_never_overwritten(original,monkeypatch):
    w=original;foreign=b'{"owner":"changed"}'
    def release(controls):
        w['fault'].unlink();base.write(w['fault'],foreign)
        w['marker'].unlink();base.write(w['marker'],foreign)
        raise OSError('owner changed')
    monkeypatch.setattr(tool,'release_controls',release)
    with pytest.raises(base.StatusOnly):recover(w)
    assert w['fault'].read_bytes()==w['marker'].read_bytes()==foreign


def test_plan_external_hash_and_source_pins_are_mandatory(original):
    w=original
    with pytest.raises(ValueError,match='PLAN_CHANGED'):tool.validate_plan(w['plan']['path'],'0'*64)
    value=deepcopy(w['plan']['value']);value['recovery_sources']={}
    p=__import__('pathlib').Path(w['plan']['path']);p.write_bytes(base.packed(value))
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):tool.validate_plan(p,base.digest(p.read_bytes()))


def test_actual_admission_guard_authenticates_existing_marker_under_shared_db_lock(original,monkeypatch):
    w=original
    from services.api import db,capacity
    events=[]
    class Conn:
        def execute(self,sql):
            assert sql=='SELECT pg_advisory_xact_lock(7092123)';events.append('lock')
    @contextmanager
    def transaction():
        events.append('enter');yield Conn();events.append('commit')
    monkeypatch.setattr(db,'transaction',transaction)
    monkeypatch.setattr(capacity,'maintenance_path',lambda d:w['marker'])
    # Recover the real function, which the fixture replaces to prohibit DB I/O.
    import importlib.util
    spec=importlib.util.spec_from_file_location('recovery_admission_control',tool.__file__)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    controls=tool._controls(w['plan'],w['directory'])
    with module.admission_guard(controls):
        events.append('body');assert events==['enter','lock','commit','body']
    assert w['marker'].exists()and w['fault'].exists()


def test_release_holds_admission_lock_and_removes_owned_marker_last(original,monkeypatch):
    w=original
    from services.api import db
    events=[]
    class Conn:
        def execute(self,sql):assert'7092123'in sql;events.append('lock')
    @contextmanager
    def transaction():
        events.append('enter');yield Conn();events.append('commit')
    monkeypatch.setattr(db,'transaction',transaction)
    import importlib.util
    spec=importlib.util.spec_from_file_location('recovery_release_control',tool.__file__)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    remove=module._remove_exact
    def checked(filename,*args):
        events.append(filename.name)
        assert events[0:2]==['enter','lock']
        if filename==w['fault']:assert w['marker'].exists()
        else:assert not w['fault'].exists()
        remove(filename,*args)
    monkeypatch.setattr(module,'_remove_exact',checked)
    module.release_controls(tool._controls(w['plan'],w['directory']))
    assert events==['enter','lock','controller.poison','0.json','commit']


def test_source_drift_after_rename_prevents_applied_publication(original,monkeypatch):
    w=original;rename=w['docker'].rename
    def drift(*args):
        rename(*args);monkeypatch.setattr(tool,'sources',lambda:{'changed':'f'*64})
    monkeypatch.setattr(w['docker'],'rename',drift)
    with pytest.raises(base.StatusOnly):recover(w)
    assert(base.ctl.STATE/'applied.json').read_bytes()==w['original']
    assert w['marker'].exists()and w['fault'].exists()


def test_exact_removal_rejects_same_inode_byte_change(original):
    w=original;raw=w['marker'].read_bytes();ident=base.identity(w['marker'].stat())
    w['marker'].write_bytes(raw+b' ')
    with pytest.raises(ValueError,match='BOUND_FILE_CHANGED'):tool._remove_exact(w['marker'],raw,ident)
    assert w['marker'].exists()


def test_unlink_ack_failure_retains_fences_and_blocks_repeat(original,monkeypatch):
    w=original
    def release(controls):
        tool._remove_exact(*controls['fault']);tool._remove_exact(*controls['marker'])
        raise OSError('lost final directory fsync acknowledgement')
    monkeypatch.setattr(tool,'release_controls',release)
    with pytest.raises(base.StatusOnly):recover(w)
    assert w['fault'].exists()and w['marker'].exists()
    with pytest.raises(base.StatusOnly,match='NAMESPACE_EXISTS'):recover(w)
    assert len(w['docker'].operations)==1
