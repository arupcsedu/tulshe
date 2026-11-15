"""Synthetic prevalidated sources in an exclusively disposable PostgreSQL schema."""
from datetime import timedelta
import pytest
from services.api.test_operations import environment
from services.api import jobs,safety
from services.api.billing import grant
from services.api.db import transaction,now,jsonb

@pytest.fixture
def long_world(environment,monkeypatch):
    env=environment;monkeypatch.setenv('TULSHE_TEXT_CACHE_ROOT',str(env['tmp']/'cache'));monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(env['tmp']/'lineage'))
    with transaction() as conn:
        conn.execute("UPDATE workspaces SET plan='team'")
        for suffix,workspace in [('A','workspaceA'),('B','workspaceB')]:
            conn.execute('INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,%s)',('long_project'+suffix,workspace,'Public synthetic long-job fixture'))
            grant(conn,workspace,'allowance',10000,'long-fixture:'+workspace,now()+timedelta(days=2))
            for role,mime,checksum,metadata in [('image','image/png','a'*64,{'width':1024,'height':704}),('audio','audio/wav','b'*64,{'probe':{'format':{'duration':'120'},'streams':[{'codec_type':'audio','codec_name':'pcm_s16le','sample_rate':'48000','channels':2}]}})]:
                ident='long_'+role+suffix;conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready',%s,%s,100,%s,%s,%s,%s)",(ident,workspace,'long_project'+suffix,ident,mime,checksum,workspace+'/'+ident,jsonb(metadata),now()+timedelta(days=1)))
    base={'available':True,'readiness':'dev_ready','qualified':False,'price_credits':20,'environment_profile':'gpu-staging','languages':['en'],'external':False,'paid_only':False,'inputs':['text','reference_image','master_audio'],'outputs':['video'],'parameters':{},'limits':{'max_input_tokens':8000,'max_duration_seconds':5,'reference_exact_width':1024,'reference_exact_height':704},'resource_pool_id':'gpu-image','mode':'video','route':'native-conditioned-video','checkpoint_digest':'c'*64,'runtime_image_digest':'sha256:'+'d'*64,'conditioning_adapter_digest':'e'*64}
    caps=[{**base,'id':'review-long-wan','model_id':'synthetic-wan','release_id':'synthetic-wan-release','conditioning':{'target':'wan22-performer'},'limits':{**base['limits'],'max_execution_seconds':3000}},{**base,'id':'review-long-audio','model_id':'synthetic-audio','release_id':'synthetic-audio-release','conditioning':{'target':'kandinsky6-master-audio'},'limits':{**base['limits'],'max_execution_seconds':600}}]
    monkeypatch.setattr(jobs,'capabilities',lambda *_a,**_k:{'capabilities':caps});monkeypatch.setattr(safety,'check_input',lambda *_a,**_k:safety.Decision('allow','synthetic','long-policy','long-scanner',True))
    def quote(*,workspace='workspaceA',target='wan22-performer',parameters=None,extra=None):
        suffix='A' if workspace=='workspaceA' else 'B';user='owner' if suffix=='A' else 'other';cap=next(c for c in caps if c['conditioning']['target']==target)
        inputs={'prompt':'Public synthetic long-running request.','asset_ids':[],'reference_asset_id':'long_image'+suffix,'master_asset_id':'long_audio'+suffix,'master_offset_ms':0}
        if target=='wan22-performer':inputs['performer_consent']={'accepted':True,'purpose':'performer-animation','version':'performer-animation-v1','subject_id':'public-synthetic-subject','reference_asset_id':'long_image'+suffix,'evidence_id':'synthetic-permission','accepted_at':(now()-timedelta(minutes=1)).isoformat()}
        else:inputs.pop('reference_asset_id')
        body={'project_id':'long_project'+suffix,'capability_id':cap['id'],'input':inputs,'parameters':parameters or {}}
        if extra:body.update(extra)
        with transaction() as conn:
            ws=conn.execute('SELECT * FROM workspaces WHERE id=%s',(workspace,)).fetchone();return jobs.quote(conn,ws,{'user_id':user},body)
    def admit(quote,key):
        workspace=quote['workspace_id'];user='owner' if workspace=='workspaceA' else 'other'
        with transaction() as conn:
            ws=conn.execute('SELECT * FROM workspaces WHERE id=%s',(workspace,)).fetchone();return jobs.admit(conn,ws,{'user_id':user},quote['id'],key)
    return {**env,'caps':caps,'quote':quote,'admit':admit}
