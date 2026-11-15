"""Explicit CPU fixture for real web input-draft endpoints; disposable PostgreSQL.

No native model, shared schema, runtime configuration or supplier is used.
"""
import argparse,json,os,secrets,signal,sys,threading,uuid
from pathlib import Path
from datetime import timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

def private(path,value):
    path=Path(path);path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as stream:json.dump(value,stream,indent=2);stream.write('\n')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',required=True,type=Path);parser.add_argument('--providers',action='store_true');args=parser.parse_args();root=args.root.resolve();root.mkdir(mode=0o700,parents=True,exist_ok=True);root.chmod(0o700)
    if any(root.iterdir()):raise ValueError('Use an empty private fixture root.')
    project=Path(__file__).resolve().parents[3];base=os.getenv('TULSHE_VERIFY_DATABASE_URL','postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe');schema='web_branch_'+uuid.uuid4().hex
    for key in list(os.environ):
        if key.startswith(('TULSHE_','OIDC_')):os.environ.pop(key,None)
    os.environ.update(DATABASE_URL=make_conninfo(base,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',TULSHE_DATA_ROOT=str(root/'data'),TULSHE_WEB_ORIGIN='http://localhost:5174',TULSHE_SIGNING_KEY=secrets.token_hex(32),TULSHE_CRYPTO_KEYRING_FILE=str(root/'keys.json'),TULSHE_TEXT_CACHE_ROOT=str(root/'cache'),TULSHE_LINEAGE_ROOT=str(root/'lineage'),TULSHE_TRAINED_REGISTRY=str(root/'registry'),TULSHE_CONDITIONED_RUNTIME_FILE=str(root/'conditioned-disabled.json'),TULSHE_SAFETY_MODE='development',TULSHE_STORAGE_BACKEND='local',TULSHE_ORCHESTRATOR_ENABLED='0',TULSHE_OTEL_ENABLED='0',TULSHE_ENCRYPTION_REQUIRED='1',TULSHE_WRITER_FENCE_REQUIRED='0',TULSHE_DECODE_MODE='broker',TULSHE_DECODE_BROKER_SOCKET=str(project/'.data/conditioned-runtime/broker/broker.sock'),TULSHE_DECODE_BROKER_TOKEN_FILE=str(project/'.data/conditioned-runtime/broker/token'))
    for name in ['TEXT','RESEARCH','RESEARCH_MODEL','IMAGE','MEDIA','MUSIC','VIDEO','EFFECTS','TRAINED']:os.environ['TULSHE_'+name+'_ENABLED']='0'
    private(root/'conditioned-disabled.json',{'schema_version':'1.0.0','targets':{}})
    with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    from services.api import config,db,crypto,worker
    from services.api.billing import grant
    from services.api.main import app
    provider_state=None
    if args.providers:
        from providers import configure
        provider_state=configure(root/'providers')
    crypto.create_keyring(root/'keys.json');config.DATA_ROOT.mkdir(mode=0o700,parents=True,exist_ok=True);db.migrate()
    suffix=uuid.uuid4().hex[:12];workspace='branch_workspace_'+suffix;other='branch_foreign_workspace_'+suffix;actors={name:{'user':'branch_'+name+'_'+suffix,'workspace':other if name=='foreign' else workspace,'name':'Branch '+name} for name in ['owner','viewer','foreign']}
    with db.transaction() as conn:
        assert conn.execute('SELECT current_schema() s').fetchone()['s']==schema
        for actor in actors.values():conn.execute('INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,%s,true)',(actor['user'],actor['user']+'@example.test',actor['name']))
        for wid in [workspace,other]:
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'team')",(wid,wid));grant(conn,wid,'allowance',10000,'synthetic-branch:'+wid,db.now()+timedelta(days=1))
            if args.providers:
                grant(conn,wid,'paid',10000,'synthetic-provider-paid:'+wid,db.now()+timedelta(days=1));conn.execute("UPDATE workspaces SET provider_allowlist='[\"runway\",\"vertex-lyria\"]'::jsonb WHERE id=%s",(wid,))
        for name,actor in actors.items():conn.execute('INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,%s)',(actor['workspace'],actor['user'],'viewer' if name=='viewer' else 'owner'))
    stopping=threading.Event();counts={};original=worker._execute
    def execute(job,lost):
        if not ((job['payload']['route'] in {'fixture-vllm','fixture-sglang'} and job['payload']['mode'] in {'text','research_brief','deep_research'}) or (args.providers and job['payload']['route'] in {'live-provider-runway','live-provider-vertex-lyria'})):raise RuntimeError('Only CPU text and frozen research fixtures are permitted')
        counts[job['id']]=counts.get(job['id'],0)+1;return original(job,lost)
    worker._execute=execute
    @app.get('/__fixture__/status')
    def status():return {'synthetic_fixture':True,'physical_model_calls':0,'executions':dict(counts),'schema':schema,'providers':provider_state}
    import uvicorn
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=8023,access_log=False,log_level='warning'))
    def loop():
        while not stopping.is_set():
            try:
                if not worker.run_once():stopping.wait(.05)
            except Exception:stopping.wait(.1)
    thread=threading.Thread(target=loop,daemon=True);thread.start();private(root/'actors.json',actors);private(root/'active.json',{'pid':os.getpid(),'schema':schema,'port':8023})
    signal.signal(signal.SIGTERM,lambda *_:setattr(server,'should_exit',True));signal.signal(signal.SIGINT,lambda *_:setattr(server,'should_exit',True))
    try:server.run()
    finally:
        stopping.set();thread.join(15);private(root/'final-status.json',status())
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
        (root/'active.json').unlink(missing_ok=True);private(root/'stopped.json',{'schema_dropped':True,'physical_model_calls':0})
if __name__=='__main__':main()
