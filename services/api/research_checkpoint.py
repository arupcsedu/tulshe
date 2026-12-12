"""Fenced, cross-host intent and encrypted checkpoints for bounded model stages."""
import json,re
from . import config,crypto,jobs,activity
from .db import transaction,jsonb,digest

class StageUncertain(RuntimeError):code='STAGE_UNCERTAIN'
class StageConflict(ValueError):code='STAGE_CONFLICT'

def callbacks(job):
    def locked(conn):
        from .worker import _owns,LeaseLost
        from .operations import assert_writer
        assert_writer(conn)
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
        current=jobs.internal_job(conn,job['workspace_id'],job['id'],True)
        if not _owns(conn,job):raise LeaseLost('Research stage lease was superseded')
        if current['state'] in config.TERMINAL or current['cancel_requested']:raise InterruptedError('Research was cancelled before its next model stage')
    def validate(stage,request_hash,pins):
        if stage not in {'plan','synthesis'} or not re.fullmatch('[0-9a-f]{64}',request_hash or '') or not isinstance(pins,dict):raise ValueError('Invalid trusted research-stage identity')
        expected=job['payload'].get('research_model_pins')
        if not isinstance(expected,dict) or digest(expected)!=digest(pins):raise ValueError('Research model stage differs from accepted immutable pins')
    def intent(stage,request_hash,pins):
        validate(stage,request_hash,pins)
        with transaction() as conn:
            locked(conn)
            row=conn.execute('SELECT * FROM research_stages WHERE job_id=%s AND stage_id=%s FOR UPDATE',(job['id'],stage)).fetchone()
            if row:
                if row['request_hash']!=request_hash or row['pins']!=pins:raise StageConflict('A completed or uncertain stage belongs to changed inputs; never resubmit')
                if row['state']!='completed':raise StageUncertain('The original model-stage acceptance is uncertain; never infer a second time')
                result=crypto.open_json(row['result_ciphertext'],context='research-stage:'+job['workspace_id']+':'+job['id']+':'+stage)
                return {'state':'completed','result':result,'usage':row['usage']}
            count=conn.execute('SELECT count(*) n FROM research_stages WHERE job_id=%s',(job['id'],)).fetchone()['n']
            if count>=job['payload']['limits'].get('max_model_calls',2):raise StageUncertain('The immutable model-call budget is exhausted')
            conn.execute("INSERT INTO research_stages(job_id,stage_id,workspace_id,request_hash,pins,state) VALUES(%s,%s,%s,%s,%s,'dispatching')",(job['id'],stage,job['workspace_id'],request_hash,jsonb(pins)))
            activity.emit(conn,job['id'],activity.row('research-model-'+stage,'Research model',stage.capitalize()+' the research report','running',
                'The accepted model stage has a durable dispatch intent. Its private reasoning is not part of this activity record.',tool_name='accepted-research-model'))
            return {'state':'new'}
    def result(stage,request_hash,pins,value,usage):
        validate(stage,request_hash,pins)
        if not isinstance(value,dict) or len(json.dumps(value,ensure_ascii=False).encode())>262144:raise ValueError('Parsed research checkpoint exceeds its byte cap')
        if not isinstance(usage,dict) or usage.get('authoritative') is not True or any(type(usage.get(key)) is not int or usage[key]<0 for key in ('input_tokens','output_tokens','total_tokens')) or usage['total_tokens']!=usage['input_tokens']+usage['output_tokens']:raise ValueError('Model-stage usage must be authoritative integer tokens')
        limits=job['payload']['limits']
        if usage['input_tokens']>min(limits.get('max_model_input_tokens',16000),2000 if stage=='plan' else 16000) or usage['output_tokens']>min(limits.get('max_model_output_tokens',1024),512 if stage=='plan' else 1024):raise ValueError('Research model usage exceeds the accepted stage envelope')
        with transaction() as conn:
            locked(conn)
            row=conn.execute('SELECT * FROM research_stages WHERE job_id=%s AND stage_id=%s FOR UPDATE',(job['id'],stage)).fetchone()
            if not row or row['request_hash']!=request_hash or row['pins']!=pins:raise StageConflict('No matching original research-stage intent exists')
            if row['state']=='completed':
                old=crypto.open_json(row['result_ciphertext'],context='research-stage:'+job['workspace_id']+':'+job['id']+':'+stage)
                if old!=value or row['usage']!=usage:raise StageConflict('Conflicting model-stage result cannot replace a committed checkpoint')
                return
            sealed=crypto.seal_json(value,context='research-stage:'+job['workspace_id']+':'+job['id']+':'+stage)
            conn.execute("UPDATE research_stages SET state='completed',result_ciphertext=%s,usage=%s,updated_at=now() WHERE job_id=%s AND stage_id=%s",(jsonb(sealed),jsonb(usage),job['id'],stage))
            activity.emit(conn,job['id'],activity.row('research-model-'+stage,'Research model',stage.capitalize()+' the research report','completed',
                f'The accepted {stage} stage completed with {usage["input_tokens"]} input and {usage["output_tokens"]} output tokens.',tool_name='accepted-research-model'))
    return intent,result

def tool_budget(job):
    def reserve(kind,units=1):
        from .worker import _owns,LeaseLost
        from .operations import assert_writer
        q=job['payload'];limits=q['limits'];parameters=q['parameters']
        ceilings={'search':min(limits.get('max_searches',0),parameters.get('max_searches',limits.get('max_searches',0))),
          'page':min(limits.get('max_pages',0),parameters.get('max_pages',limits.get('max_pages',0))),
          'evidence_unit':limits.get('max_evidence_units',32000 if q['mode']=='deep_research' else 12000) if q['route']in {'approved-web-readonly','approved-web-qwen38-research'} else limits.get('max_tokens',32000 if q['mode']=='deep_research' else 12000),
          'embedding_input':limits.get('max_embedding_inputs',21),'rerank_pair':limits.get('max_rerank_pairs',20)}
        if kind not in ceilings or type(units) is not int or units<0:raise ValueError('Invalid research attempt budget kind or units')
        with transaction() as conn:
            assert_writer(conn);conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
            current=jobs.internal_job(conn,job['workspace_id'],job['id'],True)
            if not _owns(conn,job):raise LeaseLost('Research tool lease was superseded')
            if current['state'] in config.TERMINAL or current['cancel_requested']:raise InterruptedError('Research was cancelled before the next tool attempt')
            conn.execute('INSERT INTO research_tool_budgets(job_id,workspace_id,kind,ceiling) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',(job['id'],job['workspace_id'],kind,ceilings[kind]))
            updated=conn.execute('UPDATE research_tool_budgets SET used=used+%s WHERE job_id=%s AND kind=%s AND used+%s<=ceiling RETURNING used',(units,job['id'],kind,units)).fetchone()
            if updated:
                activity.emit(conn,job['id'],activity.row('research-tool-'+kind,'Evidence retriever','Reserve '+kind.replace('_',' ')+' budget','running',
                    f'Reserved {updated["used"]} of {ceilings[kind]} accepted {kind.replace("_"," ")} units before the next tool attempt. Reservation is not a claim of successful retrieval.',tool_name=kind))
            return bool(updated)
    return reserve

def budget_snapshot(job_id):
    with transaction() as conn:return {row['kind']:{'used':row['used'],'ceiling':row['ceiling']} for row in conn.execute('SELECT kind,used,ceiling FROM research_tool_budgets WHERE job_id=%s',(job_id,)).fetchall()}
