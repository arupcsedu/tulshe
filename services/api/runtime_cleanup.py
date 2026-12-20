"""Durable deletion of private inference payload caches after canonical custody."""
from .db import transaction

ROUTES={'native-story-video','native-private-adapter','native-diffusers-image','native-diffusers-pair-image','native-maya-tts','native-qwen3-tts','native-acestep-music','native-acestep-music-120','native-kandinsky-video-720','native-kandinsky-video-hd','native-kandinsky6-video','native-conditioned-video','native-moss-effects','trained-smollm-cpu','trained-private-smollm-cpu'}
def enqueue(conn,job):
    route=job['payload']['route']
    if route in ROUTES or route.startswith('live-provider-'):conn.execute('INSERT INTO runtime_purges(job_id,workspace_id,route) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(job['id'],job['workspace_id'],route))

def cleanup(limit=20):
    processed=0
    with transaction() as conn:
        rows=conn.execute("SELECT p.*,j.payload FROM runtime_purges p JOIN jobs j ON j.id=p.job_id WHERE p.state='pending' ORDER BY p.attempts,p.updated_at LIMIT %s FOR UPDATE OF p SKIP LOCKED",(limit,)).fetchall()
        for row in rows:
            try:
                if row['route'].startswith('live-provider-text-'):
                    from .external_text import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'],row['payload'])
                elif row['route'].startswith('live-provider-'):
                    from .provider_runtime import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'],row['payload'])
                elif row['route']=='native-private-adapter':
                    from .native_private import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'],row['payload'])
                elif row['route']=='native-diffusers-pair-image':
                    from services.workers.image.pair_client import purge_pair_image
                    acknowledged=purge_pair_image(row['job_id'],row['workspace_id'])
                elif row['route']=='native-diffusers-image':
                    from services.workers.image.client import purge_image
                    acknowledged=purge_image(row['job_id'],row['workspace_id'],job_id=row['job_id'],quote=row['payload'])
                elif row['route']=='trained-private-smollm-cpu':
                    from ml.private_client import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'],row['payload']['release_id'])
                elif row['route']=='trained-smollm-cpu':
                    from ml.pretrained_client import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'],row['payload']['release_id'])
                elif row['route']=='native-maya-tts':
                    from .maya import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'])
                elif row['route']=='native-kandinsky-video-720':
                    from .video720 import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'])
                elif row['route']=='native-kandinsky-video-hd':
                    from .video_hd import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'],capability_id=row['payload']['capability_id'])
                elif row['route']=='native-acestep-music-120':
                    from .music120 import purge
                    acknowledged=purge(row['job_id'],row['workspace_id'])
                elif row['route']=='native-story-video':
                    if row['payload'].get('internal_purpose')=='model_lab_production':
                        from services.workers.media.native.private_ltx_client import purge_variant
                        acknowledged=purge_variant({'id':row['job_id'],'workspace_id':row['workspace_id'],'payload':row['payload']})
                    else:
                        from services.workers.media.native.story_video_client import purge_story_video
                        acknowledged=purge_story_video(row['job_id'],row['workspace_id'],capability_id=row['payload']['capability_id'])
                elif row['route']=='native-conditioned-video':
                    from services.workers.media.native.conditioned_client import purge_conditioned
                    acknowledged=purge_conditioned(row['job_id'],row['workspace_id'],target=row['payload']['conditioning']['target'])
                else:
                    from services.workers.media.native.client import purge_media
                    profile={'native-qwen3-tts':'speech','native-acestep-music':'music','native-kandinsky6-video':'video','native-moss-effects':'effects'}[row['route']]
                    acknowledged=purge_media(row['job_id'],row['workspace_id'],profile=profile)
                if acknowledged is not True:raise ValueError('Private runtime did not acknowledge payload deletion')
                conn.execute("UPDATE runtime_purges SET state='done',attempts=attempts+1,last_error_class=NULL,updated_at=clock_timestamp() WHERE job_id=%s",(row['job_id'],));processed+=1
            except Exception as error:
                conn.execute('UPDATE runtime_purges SET attempts=attempts+1,last_error_class=%s,updated_at=now() WHERE job_id=%s',(type(error).__name__[:80],row['job_id']))
    return processed

def backfill():
    with transaction() as conn:
        return conn.execute("INSERT INTO runtime_purges(job_id,workspace_id,route) SELECT id,workspace_id,payload->>'route' FROM jobs WHERE (payload->>'route'=ANY(%s) OR payload->>'route' LIKE 'live-provider-%%') AND (state IN ('completed','partial','failed','cancelled') OR EXISTS(SELECT 1 FROM quarantined_results q WHERE q.job_id=jobs.id)) ON CONFLICT DO NOTHING",(sorted(ROUTES),)).rowcount
