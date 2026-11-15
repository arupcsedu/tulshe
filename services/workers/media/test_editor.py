"""Real local codec checks for trim/export and immutable master provenance."""
from datetime import timedelta
import hashlib
from pathlib import Path
import pytest
from services.api import config
from services.api.db import transaction,migrate,uid,jsonb,now
from services.api.editing import validate_timeline
from .codec import generate,describe
from .editor import export

@pytest.fixture
def sources(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path)
    migrate();workspace=uid('workspace');project=uid('project')
    with transaction() as conn:
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Editor synthetic checks','creator')",(workspace,))
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,'Synthetic codec source')",(project,workspace))
    rows=[]
    for mode in ['speech','video']:
        path,mime,probe=generate(tmp_path/mode,mode,{'duration_seconds':2})
        manifest=describe(path,mime,probe);ident=uid('asset');key=f'{workspace}/{ident}'
        target=tmp_path/'objects'/key;target.parent.mkdir(parents=True,exist_ok=True);path.replace(target)
        with transaction() as conn:
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready',%s,%s,%s,%s,%s,%s,%s)",(ident,workspace,project,target.name,mime,manifest['size_bytes'],manifest['sha256'],key,jsonb({'manifest':manifest,'probe':probe}),now()+timedelta(days=1)))
        rows.append({'id':ident,'path':target,'sha256':manifest['sha256']})
    yield workspace,project,rows

@pytest.mark.parametrize('fmt',['mp4','wav','mp3'])
def test_real_export_preserves_master_and_bounded_trim(sources,fmt):
    workspace,project,rows=sources;audio,video=rows
    timeline={'clips':[{'asset_id':video['id'],'offset_ms':500,'duration_ms':1000,'fade_in_ms':100,'fade_out_ms':100}], 'captions':[{'start_ms':0,'end_ms':800,'text':'Synthetic caption'}] if fmt=='mp4' else [],'master_asset_id':audio['id'],'master_offset_ms':500,'width':640,'height':360}
    with transaction() as conn:timeline=validate_timeline(conn,workspace,project,timeline,require_clips=True)
    job={'id':uid('editorcheck'),'workspace_id':workspace,'project_id':project,'payload':{'capability_id':'export-'+fmt,'project_id':project,'input':{'timeline':timeline,'timeline_revision':2},'limits':{'max_output_bytes':134217728}}}
    path,mime,manifest=export(job)
    assert path.is_file() and manifest['duration_ms'] in range(950,1101)
    assert manifest['sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
    assert manifest['master']['asset_id']==audio['id'] and manifest['master']['offset_ms']==500
    assert manifest['originals_immutable'] and manifest['source_assets'][0]['offset_ms']==500
    assert all(hashlib.sha256(row['path'].read_bytes()).hexdigest()==row['sha256'] for row in rows)
    if fmt=='mp4':assert (manifest['width'],manifest['height'])==(640,360) and manifest['caption_mode']=='burned_in'

def test_timeline_rejects_overlong_trim_and_foreign_asset(sources):
    from fastapi import HTTPException
    workspace,project,rows=sources
    for clip in [{'asset_id':rows[0]['id'],'offset_ms':1900,'duration_ms':1000},{'asset_id':'asset_foreign','duration_ms':1000}]:
        with transaction() as conn,pytest.raises(HTTPException) as failure:validate_timeline(conn,workspace,project,{'clips':[clip]},require_clips=True)
        assert failure.value.status_code==422
