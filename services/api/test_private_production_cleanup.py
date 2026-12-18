"""CPU routing controls; no database, network, model start or GPU access."""
from contextlib import contextmanager
import pytest
from . import runtime_cleanup
from services.workers.media.native import private_ltx_client,story_video_client

class Connection:
    def __init__(self,row):self.row=row;self.updates=[]
    def execute(self,sql,params):
        if sql.startswith('SELECT '):return self
        self.updates.append((sql,params));return self
    def fetchall(self):return [self.row]

@pytest.mark.parametrize('private,ack',[(True,True),(True,False),(False,True)])
def test_private_purge_uses_original_native_attempt_and_acknowledgement(monkeypatch,private,ack):
    payload={'route':'native-story-video','capability_id':'video-ltx25',
        'internal_purpose':'model_lab_production'if private else None,
        'model_lab_production_context':{'native_attempt_id':'original-native-attempt'}}
    row={'route':'native-story-video','job_id':'canonical-child','workspace_id':'workspaceA','payload':payload}
    conn=Connection(row);calls=[]
    @contextmanager
    def tx():yield conn
    monkeypatch.setattr(runtime_cleanup,'transaction',tx)
    monkeypatch.setattr(private_ltx_client,'purge_variant',lambda job:calls.append(('private',job))or ack)
    monkeypatch.setattr(story_video_client,'purge_story_video',lambda jid,wid,**kw:calls.append(('story',jid,wid,kw))or ack)
    assert runtime_cleanup.cleanup()==int(ack)
    assert len(calls)==1
    if private:assert calls[0]==('private',{'id':row['job_id'],'workspace_id':row['workspace_id'],'payload':payload})
    else:assert calls[0]==('story','canonical-child','workspaceA',{'capability_id':'video-ltx25'})
    assert len(conn.updates)==1 and ("state='done'"in conn.updates[0][0])is ack
