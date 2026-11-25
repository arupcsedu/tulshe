"""Bounded editorial composition; original source objects are never rewritten."""
import hashlib
import html
import json
import shutil
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from services.api import assets,config,object_store
from services.api.db import transaction
from .codec import describe

def run(args,cancelled,deadline=180):
    from services.asset_processing.client import run_ffmpeg
    return run_ffmpeg(args,cancelled=cancelled,timeout=deadline)

def materialize(workspace,project_id,ident,stack):
    from services.api.editing import source
    with transaction() as conn:row=source(conn,workspace,project_id,ident)
    path=stack.enter_context(assets.plaintext(row))
    return path,row

def _stamp(ms):
    seconds,millis=divmod(ms,1000);minutes,seconds=divmod(seconds,60);hours,minutes=divmod(minutes,60)
    return f'{hours:02}:{minutes:02}:{seconds:02},{millis:03}'

def _concat_segments(segments,target,cancelled,*,video=False):
    listing=target.with_suffix('.txt');listing.write_text(''.join(f"file '{path.name}'\n" for path in segments))
    args=['-f','concat','-safe','1','-i',str(listing)]
    # Copying per-segment AAC packets carries encoder priming across the join
    # and can produce nonmonotonic DTS. Video and canonical PCM join separately.
    args+=['-map','0:v:0','-c:v','copy'] if video else ['-map','0:a:0','-c:a','copy']
    run([*args,str(target)],cancelled)

def _clip_audio(original,row,clip,target,cancelled):
    seconds=clip['duration_ms']/1000;frames=clip['duration_ms']*48
    has_audio=row['mime_type'].startswith('audio/') or any(s.get('codec_type')=='audio' for s in row['metadata'].get('probe',{}).get('streams',[])) or bool(row['metadata'].get('manifest',{}).get('audio_present'))
    args=['-ss',str(clip['offset_ms']/1000),'-i',str(original)] if has_audio else ['-i',str(original),'-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
    audio_index='0:a:0' if has_audio else '1:a:0'
    filters=['aresample=48000',f'apad=whole_len={frames}',f'atrim=end_sample={frames}']
    if clip['fade_in_ms']:filters.append(f"afade=t=in:st=0:d={clip['fade_in_ms']/1000}")
    if clip['fade_out_ms']:filters.append(f"afade=t=out:st={seconds-clip['fade_out_ms']/1000}:d={clip['fade_out_ms']/1000}")
    run([*args,'-map',audio_index,'-t',str(seconds),'-vn','-af',','.join(filters),'-ar','48000','-ac','2','-c:a','pcm_s16le',str(target)],cancelled)

def _crop_filter(width,height,clip):
    if 'framing' not in clip:return f'crop={width}:{height}'
    framing=clip['framing']
    if not isinstance(framing,dict) or set(framing)!={'x','y'} or any(type(framing[axis]) is not int or not 0<=framing[axis]<=1000 for axis in ('x','y')):
        raise ValueError('Invalid frozen clip framing')
    # Cover scaling can leave odd travel. Round down to an even luma coordinate
    # so YUV420 chroma stays aligned, including the far edge and explicit center.
    return f"crop={width}:{height}:2*floor((iw-ow)*{framing['x']}/2000):2*floor((ih-oh)*{framing['y']}/2000)"

def export(job,cancelled=lambda:False):
    with ExitStack() as stack:return _export(job,cancelled,stack)

def _export(job,cancelled,stack):
    q=job['payload'];workspace=job['workspace_id'];project_id=q['project_id'];fmt=q['capability_id'].removeprefix('export-')
    from services.api.worker import attempt_folder
    folder=attempt_folder(job).resolve();folder.mkdir(parents=True,exist_ok=True)
    path=folder/f'export.{fmt}'
    if cancelled():raise InterruptedError('Export cancelled')
    lineage=[]
    if fmt in {'md','pdf','html'}:
        from services.api.jobs import get_job
        from .documents import export as export_document
        with transaction() as conn:
            report_job=get_job(conn,workspace,q['input']['report_job_id'])
            from services.api.document_lifecycle import assert_live as assert_document_live,selected as document_report
            assert_document_live(conn,report_job['payload'])
        mime,metadata=export_document(report_job['result']['report'],fmt,path,cancelled)
        if document_report(report_job['payload']):
            metadata.update(workspace_document_export=True,source_assets=[{'asset_id':source['id'],'sha256':source['checksum']} for source in report_job['payload']['document_sources']])
        return path,mime,{**metadata,'source_job_id':report_job['id']}
    timeline=q['input']['timeline'];width=timeline['width'];height=timeline['height'];duration=sum(c['duration_ms'] for c in timeline['clips'])/1000
    segments=[];audio_segments=[]
    for index,clip in enumerate(timeline['clips']):
        if cancelled():raise InterruptedError('Export cancelled')
        original,row=materialize(workspace,project_id,clip['asset_id'],stack)
        lineage.append({'asset_id':row['id'],'sha256':row['checksum'],'offset_ms':clip['offset_ms'],'duration_ms':clip['duration_ms'],'order':index})
        if 'framing' in clip:lineage[-1]['framing']=dict(clip['framing'])
        seconds=clip['duration_ms']/1000;offset=clip['offset_ms']/1000
        suffix='mp4' if fmt=='mp4' else 'wav';segment=folder/f'clip-{index:02}.{suffix}'
        if fmt=='mp4':
            args=['-loop','1','-i',str(original)] if row['mime_type'].startswith('image/') else ['-ss',str(offset),'-i',str(original)]
            if row['mime_type'].startswith('audio/'):
                args=['-f','lavfi','-i',f'color=c=black:s={width}x{height}:r=24','-ss',str(offset),'-i',str(original)]
            filters=[f'scale={width}:{height}:force_original_aspect_ratio=increase',_crop_filter(width,height,clip),'setsar=1','fps=24','format=yuv420p']
            if clip['fade_in_ms']:filters.append(f"fade=t=in:st=0:d={clip['fade_in_ms']/1000}")
            if clip['fade_out_ms']:filters.append(f"fade=t=out:st={seconds-clip['fade_out_ms']/1000}:d={clip['fade_out_ms']/1000}")
            args+=['-map','0:v:0','-vf',','.join(filters),'-t',str(seconds),'-c:v','libx264','-preset','veryfast','-threads','2',str(segment)]
            if not timeline['master_asset_id']:
                audio=folder/f'clip-{index:02}.wav';_clip_audio(original,row,clip,audio,cancelled);audio_segments.append(audio)
        else:
            if timeline['master_asset_id']:continue
            filters=['aresample=48000']
            if clip['fade_in_ms']:filters.append(f"afade=t=in:st=0:d={clip['fade_in_ms']/1000}")
            if clip['fade_out_ms']:filters.append(f"afade=t=out:st={seconds-clip['fade_out_ms']/1000}:d={clip['fade_out_ms']/1000}")
            args=['-ss',str(offset),'-i',str(original),'-t',str(seconds),'-vn','-af',','.join(filters),'-ar','48000','-ac','2','-c:a','pcm_s16le',str(segment)]
        run(args,cancelled);segments.append(segment)
    master=None
    if timeline['master_asset_id']:
        master,master_row=materialize(workspace,project_id,timeline['master_asset_id'],stack)
        master_pin={'asset_id':master_row['id'],'sha256':master_row['checksum'],'offset_ms':timeline['master_offset_ms'],'duration_ms':round(duration*1000)}
    else:master_pin=None
    joined=folder/('joined.mp4' if fmt=='mp4' else 'joined.wav')
    if segments:
        _concat_segments(segments,joined,cancelled,video=fmt=='mp4')
    if fmt=='mp4':
        args=['-i',str(joined)]
        if master:args+=['-ss',str(timeline['master_offset_ms']/1000),'-i',str(master)]
        else:
            joined_audio=folder/'joined-audio.wav';_concat_segments(audio_segments,joined_audio,cancelled);args+=['-i',str(joined_audio)]
        args+=['-map','0:v:0','-map','1:a:0','-t',str(duration)]
        if timeline['captions']:
            captions=folder/'captions.srt'
            captions.write_text(''.join(f"{i+1}\n{_stamp(c['start_ms'])} --> {_stamp(c['end_ms'])}\n{c['text'].replace(chr(13),'')}\n\n" for i,c in enumerate(timeline['captions'])),encoding='utf-8')
            args+=['-vf',f'subtitles={captions}','-c:v','libx264','-preset','veryfast','-threads','2']
        else:args+=['-c:v','copy']
        args+=['-c:a','aac','-ar','48000','-ac','2','-movflags','+faststart',str(path)]
        mime='video/mp4'
    else:
        args=['-ss',str(timeline['master_offset_ms']/1000),'-i',str(master)] if master else ['-i',str(joined)]
        args+=['-t',str(duration),'-vn','-ar','48000','-ac','2','-c:a','libmp3lame' if fmt=='mp3' else 'pcm_s16le',str(path)]
        mime='audio/mpeg' if fmt=='mp3' else 'audio/wav'
    run(args,cancelled)
    if path.stat().st_size>q['limits']['max_output_bytes']:raise ValueError('Export exceeds byte cap')
    metadata=describe(path,mime,assets.probe(path))
    if abs(metadata['duration_ms']-round(duration*1000))>100:raise ValueError('Export duration differs from timeline')
    metadata.update(source_assets=lineage,master=master_pin,timeline_revision=q['input']['timeline_revision'],captions=timeline['captions'],caption_mode='burned_in' if fmt=='mp4' and timeline['captions'] else None,composition='ordered-trim-dip-fades-v1',originals_immutable=True)
    return path,mime,metadata
