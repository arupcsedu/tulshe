"""Bounded real CPU workers/PG/codec load and one killed-worker recovery drill."""
import argparse,json,math,os,secrets,signal,subprocess,sys,tempfile,time
from pathlib import Path
import psycopg
from psycopg import sql
from fastapi import HTTPException
from services.api import config,billing,jobs
from services.api.db import migrate,transaction

def _percentile(values,p):return sorted(values)[max(0,math.ceil(len(values)*p)-1)] if values else None

def exercise(output,timeout=60):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);original=config.DATABASE_URL;original_data=config.DATA_ROOT;schema='queue_drill_'+secrets.token_hex(8);started=time.monotonic();workers=[];files=[]
    with psycopg.connect(original,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    config.DATABASE_URL=psycopg.conninfo.make_conninfo(original,options='-csearch_path='+schema)
    temporary=tempfile.TemporaryDirectory(prefix='tulshe-queue-drill-');config.DATA_ROOT=Path(temporary.name)
    environment={name:value for name,value in os.environ.items() if name in {'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','TZ'}}
    environment.update(DATABASE_URL=config.DATABASE_URL,TULSHE_PROFILE='cpu-dev',TULSHE_DATA_ROOT=str(config.DATA_ROOT),TULSHE_SIGNING_KEY='synthetic-drill-key-local-only',TULSHE_STORAGE_BACKEND='local',TULSHE_SAFETY_MODE='development',TULSHE_TEXT_ENABLED='0',TULSHE_IMAGE_ENABLED='0',TULSHE_MEDIA_ENABLED='0',TULSHE_RESEARCH_ENABLED='0',TULSHE_OBJECT_ENCRYPTION='0',TULSHE_OTEL_ENABLED='0',TULSHE_WRITER_FENCE_REQUIRED='0',CUDA_VISIBLE_DEVICES='',NVIDIA_VISIBLE_DEVICES='void',PYTHONUNBUFFERED='1')
    prior={name:os.environ.get(name) for name in ('TULSHE_SAFETY_MODE','TULSHE_WRITER_FENCE_REQUIRED')};os.environ.update(TULSHE_SAFETY_MODE='development',TULSHE_WRITER_FENCE_REQUIRED='0')
    def start(queue,label):
        log=(config.DATA_ROOT/(label+'.log')).open('wb');files.append(log)
        child=subprocess.Popen([sys.executable,'-m','services.api.worker','--queue',queue],cwd=config.ROOT,env=environment,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        workers.append(child);return child
    try:
        migrate();admitted=[];first_quote=None;first_workspace=None
        with transaction() as conn:
            conn.execute("INSERT INTO users(id,email,name) VALUES('owner','owner@example.test','Synthetic load owner')")
            for index in range(4):
                ident='wallet'+str(index);project='project'+str(index)
                conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Synthetic load wallet','team')",(ident,))
                conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,'owner','owner')",(ident,))
                conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,'Synthetic load project')",(project,ident));billing.grant(conn,ident,'allowance',10000,'seed:'+ident)
                workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(ident,)).fetchone();user={'user_id':'owner'}
                for number in range(10):
                    capability='text-standard' if number<6 else 'research-brief' if number<8 else 'song-standard'
                    parameters={'max_output_tokens':1000} if capability=='text-standard' else {'max_searches':1,'max_pages':2} if capability=='research-brief' else {'duration_seconds':1}
                    body={'project_id':project,'capability_id':capability,'input':{'prompt':'Observatory solar research.' if capability=='research-brief' else 'Synthetic recovery test '+str(index)+' '+str(number)},'parameters':parameters}
                    quote=jobs.quote(conn,workspace,user,body);job=jobs.admit(conn,workspace,user,quote['id'],ident+':'+str(number));admitted.append(job['id'])
                    if first_quote is None:first_quote=quote;first_workspace=workspace
        rejected=0
        try:
            with transaction() as conn:
                workspace=conn.execute("SELECT * FROM workspaces WHERE id='wallet0'").fetchone();quote=jobs.quote(conn,workspace,{'user_id':'owner'},{'project_id':'project0','capability_id':'text-standard','input':{'prompt':'Synthetic overloaded request'},'parameters':{}})
                jobs.admit(conn,workspace,{'user_id':'owner'},quote['id'],'overload')
        except HTTPException as error:
            if error.status_code!=429:raise
            rejected=1
        killed=start('interactive','killed-interactive');recover=None
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            with transaction() as conn:recover=conn.execute("SELECT * FROM jobs WHERE state='processing' AND output_text<>'' ORDER BY created_at LIMIT 1").fetchone()
            if recover:break
            if killed.poll() is not None:raise RuntimeError('Isolated worker exited before the recovery checkpoint')
            time.sleep(.01)
        if not recover:raise RuntimeError('No controlled in-flight worker checkpoint observed')
        os.killpg(killed.pid,signal.SIGTERM);killed.wait(timeout=5)
        with transaction() as conn:conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(recover['id'],))
        for queue,label in [('interactive','interactive-a'),('interactive','interactive-b'),('research','research'),('image','image'),('short-media','short-media'),('long-media','long-media'),('media','media')]:start(queue,label)
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            with transaction() as conn:pending=conn.execute("SELECT count(*) n FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchone()['n']
            if not pending:break
            if any(worker.poll() is not None for worker in workers[1:]):raise RuntimeError('An isolated worker exited during the bounded load run')
            time.sleep(.05)
        if pending:raise RuntimeError('The isolated queue drill exceeded its bounded deadline')
        with transaction() as conn:
            records=conn.execute('SELECT id,state,charged_credits,max_credits,extract(epoch FROM updated_at-created_at) seconds FROM jobs').fetchall()
            drift=conn.execute("SELECT count(*) n FROM credit_lots l WHERE l.available<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='available') OR l.held<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='held')").fetchone()['n']
            unbalanced=conn.execute('SELECT count(*) n FROM (SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) x').fetchone()['n']
            held=conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n'];attempts=conn.execute('SELECT attempts FROM outbox WHERE job_id=%s',(recover['id'],)).fetchone()['attempts']
            current=conn.execute('SELECT * FROM jobs WHERE id=%s',(recover['id'],)).fetchone();tokens=conn.execute("SELECT data->>'text' piece FROM job_events WHERE job_id=%s AND type='token' ORDER BY sequence",(recover['id'],)).fetchall();terminal_count=conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='terminal'",(recover['id'],)).fetchone()['n']
            same=jobs.admit(conn,first_workspace,{'user_id':'owner'},first_quote['id'],'wallet0:0')
        durations=[float(row['seconds']) for row in records];successful=sum(row['state'] in {'completed','partial'} for row in records)
        result={'status':'PASS' if len(records)==40 and successful==40 and rejected==1 and attempts>=2 and terminal_count==1 and ''.join(row['piece'] for row in tokens)==current['output_text'] and same['id']==admitted[0] and drift==0 and unbalanced==0 and held==0 else 'FAIL','profile':'isolated-real-postgresql-cpu-fixture-workers','source_sha':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'offered':41,'admitted':len(records),'completed_or_usable_partial':successful,'overload_rejected':rejected,'worker_processes':len(workers),'killed_worker_processes':1,'recovered_attempts':attempts,'recovered_terminal_events':terminal_count,'stream_replay_matches_snapshot':''.join(row['piece'] for row in tokens)==current['output_text'],'remaining_held_credits':int(held),'unbalanced_journals':unbalanced,'wallet_projection_drift':drift,'end_to_end_seconds':{'p50':_percentile(durations,.5),'p95':_percentile(durations,.95),'maximum':max(durations)},'wall_seconds':time.monotonic()-started,'real_gpu_calls':0,'real_provider_calls':0,'source_application_tables_modified':False,'fleet_slo_qualified':False}
        (output/'queue-drain.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
        if result['status']!='PASS':raise RuntimeError('Bounded queue/recovery invariants failed')
        return result
    finally:
        for worker in workers:
            if worker.poll() is None:
                os.killpg(worker.pid,signal.SIGTERM)
                try:worker.wait(timeout=5)
                except subprocess.TimeoutExpired:os.killpg(worker.pid,signal.SIGKILL);worker.wait(timeout=5)
        for stream in files:stream.close()
        temporary.cleanup();config.DATABASE_URL=original;config.DATA_ROOT=original_data
        for name,value in prior.items():
            if value is None:os.environ.pop(name,None)
            else:os.environ[name]=value
        with psycopg.connect(original,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='infra/evidence/p5');args=parser.parse_args();exercise(args.output)
