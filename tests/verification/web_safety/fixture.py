"""Explicit synthetic moderation workflow fixture; never a moderation-quality claim.

Own API process, disposable SQL schema and private data/keys. No shared worker
queues, cache store, native model or ordinary app configuration is changed.
"""
import argparse,hashlib,json,os,secrets,signal,sys,threading,time,uuid
from datetime import timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

def write_private(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as stream:json.dump(value,stream,indent=2);stream.write('\n')

def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True);parser.add_argument('--port',type=int,default=8022);args=parser.parse_args(argv)
    if args.port!=8022:raise ValueError('This isolated browser fixture owns port8022 only')
    root=args.root.resolve();root.mkdir(mode=0o700,parents=True,exist_ok=True);root.chmod(0o700)
    if any(root.iterdir()):raise ValueError('Use a new empty fixture root; existing receipts and keys are never reused')
    base=os.getenv('TULSHE_VERIFY_DATABASE_URL','postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe');schema='web_safety_'+uuid.uuid4().hex
    with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    os.environ.update(DATABASE_URL=make_conninfo(base,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',TULSHE_DATA_ROOT=str(root/'data'),TULSHE_WEB_ORIGIN='http://localhost:5174',TULSHE_SIGNING_KEY=secrets.token_hex(32),TULSHE_CRYPTO_KEYRING_FILE=str(root/'keys.json'),TULSHE_OPERATIONS_TOKEN_FILE=str(root/'ops.token'),TULSHE_TEXT_CACHE_ROOT=str(root/'cache'),TULSHE_LINEAGE_ROOT=str(root/'lineage'),TULSHE_TRAINED_REGISTRY=str(root/'registry'),TULSHE_CONDITIONED_RUNTIME_FILE=str(root/'conditioned-disabled.json'),TULSHE_SAFETY_MODE='required',TULSHE_SAFETY_POLICY_VERSION='synthetic-web-review-v1',TULSHE_SAFETY_SCANNER_RELEASE='synthetic-controlled-scanner-v1',TULSHE_STORAGE_BACKEND='local',TULSHE_ORCHESTRATOR_ENABLED='0',TULSHE_OTEL_ENABLED='0',TULSHE_ENCRYPTION_REQUIRED='1',TULSHE_WRITER_FENCE_REQUIRED='0')
    for key in ['TULSHE_TEXT_ENABLED','TULSHE_RESEARCH_ENABLED','TULSHE_RESEARCH_MODEL_ENABLED','TULSHE_IMAGE_ENABLED','TULSHE_MEDIA_ENABLED','TULSHE_MUSIC_ENABLED','TULSHE_VIDEO_ENABLED','TULSHE_EFFECTS_ENABLED','TULSHE_TRAINED_ENABLED']:os.environ[key]='0'
    for key in ['TULSHE_SIGNING_KEY_FILE','TULSHE_ARTIFACT_SIGNING_KEY_FILE','TULSHE_OTEL_ENCRYPTED_TRACE_FILE','TULSHE_OTEL_COLLECTOR_ORIGIN','TULSHE_TEXT_CACHE_PUBLIC_KEY_FILE']:os.environ.pop(key,None)
    # The broker is a separate fixed decoder workload, not an app/model service.
    project=Path(__file__).resolve().parents[3];os.environ.update(TULSHE_DECODE_MODE='broker',TULSHE_DECODE_BROKER_SOCKET=str(project/'.data/conditioned-runtime/broker/broker.sock'),TULSHE_DECODE_BROKER_TOKEN_FILE=str(project/'.data/conditioned-runtime/broker/token'))
    write_private(root/'conditioned-disabled.json',{'schema_version':'1.0.0','targets':{}})
    fd=os.open(root/'ops.token',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,'w') as stream:stream.write(secrets.token_hex(32))
    from services.api import config,db,crypto,safety,worker
    from services.api.billing import grant
    from services.api.main import app
    crypto.create_keyring(root/'keys.json');config.DATA_ROOT.mkdir(mode=0o700,parents=True,exist_ok=True);db.migrate()
    suffix=uuid.uuid4().hex[:12];owner='safety_alice_'+suffix;staff='safety_operator_'+suffix;workspace='safety_workspace_'+suffix
    with db.transaction() as conn:
        assert conn.execute('SELECT current_schema() s').fetchone()['s']==schema
        for ident,name,is_staff in [(owner,'Alice synthetic safety fixture',False),(staff,'Operator synthetic safety fixture',True)]:conn.execute('INSERT INTO users(id,email,name,is_staff) VALUES(%s,%s,%s,%s)',(ident,ident+'@example.test',name,is_staff))
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Synthetic moderation browser fixture','team')",(workspace,))
        for ident,role in [(owner,'owner'),(staff,'admin')]:conn.execute('INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,%s)',(workspace,ident,role))
        grant(conn,workspace,'allowance',1000,'synthetic-safety-fixture:'+suffix,db.now()+timedelta(days=1))
    lock=threading.RLock();counts={};scans={'output':0,'upload':0};stopping=threading.Event()
    def fixture_scan(subject,*,workspace_id,phase,**kwargs):
        with lock:
            if phase in scans:scans[phase]+=1
        # A fixed test oracle exercises the workflow protocol only. No content
        # classifier, keyword filter, safety efficacy or production qualification.
        return safety.Decision('allow' if phase=='input' else 'review','synthetic_fixture_decision','synthetic-web-review-v1','synthetic-controlled-scanner-v1',True)
    safety.scan=fixture_scan;original_execute=worker._execute
    def counted(job,lost):
        if job['payload']['route']!='fixture-vllm' or job['payload']['mode']!='text':raise RuntimeError('Synthetic web safety fixture accepts CPU text only')
        with lock:counts[job['id']]=counts.get(job['id'],0)+1
        return original_execute(job,lost)
    worker._execute=counted
    @app.get('/__fixture__/status')
    def status():
        rows=[]
        with db.transaction() as conn:
            jobs=conn.execute('SELECT id,state,workspace_id,output_text,result FROM jobs WHERE workspace_id=%s ORDER BY created_at',(workspace,)).fetchall()
            for job in jobs:
                held=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone();buffer=crypto.open_json(held['result_ciphertext'],context='quarantined-job:'+workspace+':'+job['id']) if held else None;text=(job['result'] or {}).get('text')
                rows.append({'id':job['id'],'state':job['state'],'generation_count':counts.get(job['id'],0),'buffered_text_sha256':hashlib.sha256(buffer['text'].encode()).hexdigest() if buffer else None,'published_text_sha256':hashlib.sha256(text.encode()).hexdigest() if text else None,'output_text_present':bool(job['output_text']),'result_present':job['result']is not None})
        with lock:return {'synthetic_fixture':True,'moderation_quality_qualified':False,'generation_count':sum(counts.values()),'output_scans':scans['output'],'upload_scans':scans['upload'],'jobs':rows}
    actors={'owner':{'user':owner,'workspace':workspace,'name':'Alice synthetic safety fixture'},'staff':{'user':staff,'workspace':workspace,'name':'Operator synthetic safety fixture'},'api_url':'http://localhost:8022','web_origin':'http://localhost:5174','synthetic_fixture':True,'moderation_quality_qualified':False};write_private(root/'actors.json',actors)
    import uvicorn
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,access_log=False,log_level='warning'))
    @app.post('/__fixture__/shutdown')
    def shutdown():server.should_exit=True;return {'stopping':True,'synthetic_fixture':True}
    def jobs_loop():
        while not stopping.is_set():
            try:
                if not worker.run_once():stopping.wait(.05)
            except Exception:stopping.wait(.1)
    thread=threading.Thread(target=jobs_loop,daemon=True);thread.start();write_private(root/'active.json',{'pid':os.getpid(),'schema':schema,'port':args.port,'synthetic_fixture':True})
    signal.signal(signal.SIGTERM,lambda *_a:setattr(server,'should_exit',True));signal.signal(signal.SIGINT,lambda *_a:setattr(server,'should_exit',True))
    try:server.run()
    finally:
        stopping.set();thread.join(15);write_private(root/'final-counters.json',status())
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
        (root/'active.json').unlink(missing_ok=True);write_private(root/'stopped.json',{'schema_dropped':True,'synthetic_fixture':True})
if __name__=='__main__':main()
