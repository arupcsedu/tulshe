"""Exact canonical production-parent ownership of temporary text planning."""
import time
from services.api.db import transaction,digest

class ProductionPlanningLane:
    def __init__(self,row):self.row=row;self.record=None
    def guard(self,*,cleanup=False):
        from services.api import model_lab as lab
        with transaction()as conn:
            if cleanup:
                current=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',(self.row['id'],self.row['workspace_id'])).fetchone()
                if (not current or current['lease_token']!=self.row['lease_token']or current['worker_id']!=self.row['worker_id']
                    or current['config_sha256']!=self.row['config_sha256']or digest(current['config'])!=current['config_sha256']):
                    raise ValueError('PRODUCTION_PLANNING_CLEANUP_CUSTODY')
            else:lab.authority(conn,self.row)
        return True
    def jobs(self):
        with transaction()as conn:
            return conn.execute("SELECT j.id,j.state,j.payload->>'capability_id' AS capability_id,c.experiment_id AS parent_id FROM model_lab_agent_calls c JOIN jobs j ON j.id=c.job_id WHERE c.experiment_id=%s ORDER BY j.id",(self.row['id'],)).fetchall()
    def acquire(self,cycle):
        from infra.gpu.planning_lane import acquire_owned_planning_lane
        owner={'kind':'model_lab_production','id':self.row['id'],'config_sha256':self.row['config_sha256'],
               'capability_id':self.row['config']['agent_capability_id'],'cycle':cycle}
        try:self.record=acquire_owned_planning_lane(owner,guard=self.guard)
        except ValueError as error:
            # A consumed phase can replay only its already completed canonical
            # model outputs. It never reacquires a released GPU cycle.
            if str(error)!='PLANNING_CYCLE_ALREADY_RELEASED'or not self._completed(cycle):raise
            self.record=None
    def _completed(self,cycle):
        slots=({'master-plan','master-execute','develop-data_developer','develop-training_developer','develop-evaluation_developer'}
               if cycle=='prepare'else{'verify-data_verifier','verify-training_verifier','verify-evaluation_verifier','master-final'}
               if cycle=='verify'else set())
        if not slots:return False
        with transaction()as conn:
            rows=conn.execute('SELECT c.slot,c.role,c.job_id,j.state,j.payload,j.workspace_id,j.user_id FROM model_lab_agent_calls c JOIN jobs j ON j.id=c.job_id WHERE c.experiment_id=%s AND c.slot=ANY(%s)',(self.row['id'],list(slots))).fetchall()
        return len(rows)==len(slots)and {row['slot']for row in rows}==slots and all(
            row['state']=='completed'and row['workspace_id']==self.row['workspace_id']and row['user_id']==self.row['operator_id']
            and row['payload'].get('internal_purpose')=='model_lab'
            and row['payload'].get('capability_id')==self.row['config']['agent_capability_id']
            and row['payload'].get('model_lab_context',{}).get('experiment_id')==self.row['id']
            and row['payload'].get('model_lab_context',{}).get('config_sha256')==self.row['config_sha256']for row in rows)
    def release(self,*,cleanup=False):
        if self.record is None:return
        from infra.gpu.planning_lane import release_owned_planning_lane
        release_owned_planning_lane(self.record,guard=lambda:self.guard(cleanup=cleanup),agent_jobs=self.jobs)
        self.record=None
    def cleanup(self):
        if self.record is None:return
        with transaction()as conn:
            conn.execute("UPDATE jobs SET cancel_requested=true WHERE id IN(SELECT job_id FROM model_lab_agent_calls WHERE experiment_id=%s)AND state NOT IN('completed','partial','failed','cancelled')",(self.row['id'],))
        deadline=time.monotonic()+90
        while any(row['state']not in{'completed','partial','failed','cancelled'}for row in self.jobs()):
            if time.monotonic()>=deadline:raise ValueError('PRODUCTION_PLANNING_CLEANUP_PENDING')
            time.sleep(.5)
        self.release(cleanup=True)
