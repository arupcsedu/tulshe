"""Trusted local grounded-method metadata/preregistration/CPU execution adapter.

No option accepts quality/approval flags, shell commands or arbitrary scorers.
This CLI does not start agents, train models, generate media or issue approvals.
"""
import argparse
import json
import resource
import signal

from .ltx_grounded_scoring import read_original, write_original


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['runtime','exposure-inventory','preregister','record-plan','run','execution-status'])
    parser.add_argument('--input'); parser.add_argument('--expected-sha256'); parser.add_argument('--output',required=True)
    args = parser.parse_args(argv)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    def expired(*_): raise TimeoutError('GROUNDED_CAMPAIGN_600_SECOND_BOUND')
    signal.signal(signal.SIGALRM,expired); signal.alarm(600)
    try:
        from services.model_lab import grounded_runner as runner
        from services.api import db, model_lab_grounded_qualification as q
        if args.operation == 'runtime': result = runner.runtime_pins()
        else:
            q.require(args.input and args.expected_sha256,'PINNED_ORIGINAL_INPUT_REQUIRED')
            value = read_original(args.input,args.expected_sha256)
            if args.operation == 'run': result = runner.execute(value)
            else:
                context={'campaign_id','workspace_id','operator_id','head_epoch','payload'}
                explicit_perceived=type(value)is dict and 'method_protocol'in value
                q.require(type(value)is dict and set(value)==(context|{'method_protocol'}if explicit_perceived else context),'LOCAL_CONTEXT')
                if explicit_perceived:
                    q.require(args.operation in{'preregister','record-plan'} and value['method_protocol']=='perceived_camera_v1','EXPLICIT_PREREGISTRATION_PROTOCOL')
                q.require(args.operation!='record-plan' or explicit_perceived,'EXPLICIT_PLAN_CUSTODY_PROTOCOL')
                with db.transaction() as conn:
                    if args.operation in{'preregister','record-plan'}:
                        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(value['workspace_id'],)).fetchone()
                        row = q.core._operator_campaign(conn,value['campaign_id'],value['workspace_id'],value['operator_id'])
                    else:
                        conn.execute('SET TRANSACTION READ ONLY')
                        row = q.core._find(conn,value['campaign_id'],value['workspace_id'],lock=False)
                        q.core.require_current(conn,row,lock=False)
                        q.require(conn.execute('''SELECT 1 FROM users u JOIN memberships m ON m.user_id=u.id
                            WHERE u.id=%s AND u.is_staff=true AND u.deleted_at IS NULL AND m.workspace_id=%s
                            AND m.role IN ('owner','admin','editor')''',(value['operator_id'],value['workspace_id'])).fetchone(),'CURRENT_STAFF_OPERATOR')
                    q.require(type(value['head_epoch']) is int and row['head_epoch'] == value['head_epoch'],'CURRENT_HEAD')
                    from services.api import model_lab_campaign_evidence as evidence
                    if args.operation == 'execution-status':
                        q.require(set(value['payload'])=={'execution_id'},'EXECUTION_STATUS_REQUEST')
                        result=q.execution_status(conn,row,value['payload']['execution_id'],value['operator_id'])
                    else:
                        authority, authority_sha = evidence._authority()
                        if args.operation == 'record-plan':
                            from services.api import model_lab_perceived_plans as plans
                            result=plans.record(conn,row,value['payload'],authority)
                        elif args.operation == 'preregister':
                            if explicit_perceived:
                                from services.api import model_lab_perceived_qualification as perceived
                                result=perceived.preregister(conn,row,value['payload'],authority)
                            else:result = q.preregister(conn,row,value['payload'],authority)
                        else:
                            q.require(set(value['payload']) == {'official_import'},'EXPOSURE_REQUEST')
                            imported = evidence._ref(conn,row,value['payload']['official_import'],kinds={'official_evaluation_import'})['content']
                            q._source_groups(row,imported,imported['group_ids'])
                            result = q._prior_source_inventory(conn,row,imported)
                        q.require(evidence._authority()[1] == authority_sha,'CURRENT_AUTHORITY_CHANGED')
        checksum = write_original(args.output,result)
        print(json.dumps({'output_sha256':checksum,'scientific_units_emitted':False,'quality_qualified':False,'gpu_operations':0}))
    finally: signal.alarm(0)


if __name__ == '__main__': main()
