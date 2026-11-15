"""Independently decode retained actual media smokes; no new generation."""
from array import array
import hashlib,json,os,subprocess,wave
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[3]
CASES=[('music',0),('music',1),('effects',0),('effects',1),('video',0)]


@pytest.mark.parametrize('profile,index',CASES)
def test_retained_actual_native_artifact_matches_its_pins_hash_and_full_decode(profile,index):
    evidence=ROOT/'services/workers/media/native/evidence'/profile/'gpu-smoke.json'
    report=json.loads(evidence.read_text());assert report['profile']=='gpu-staging' and report['failed']==0
    assert report['quality_qualified'] is report['production_eligible'] is False
    manifest=(report['records'][index] if profile!='video' else report)['manifest']
    from services.workers.media.native import music,effects,video
    pin={'music':music,'effects':effects,'video':video}[profile]
    assert manifest['model_id']==pin.MODEL and manifest['release_id']==pin.RELEASE and manifest['checkpoint_digest']==pin.CHECKPOINT and manifest['upstream_revision']==pin.REVISION
    assert manifest['synthetic'] is False and manifest['qualified'] is False
    extension='.mp4' if profile=='video' else '.wav'
    candidates=(ROOT/'.data'/(profile+'-runtime')).rglob('*'+extension)
    matching=[path for path in candidates if path.stat().st_size==manifest['size_bytes'] and hashlib.sha256(path.read_bytes()).hexdigest()==manifest['sha256']]
    assert matching,'The claimed actual smoke bytes are unavailable for independent decode'
    path=matching[0]
    if profile!='video':
        with wave.open(str(path),'rb') as stream:
            assert stream.getnchannels()==manifest['channels'] and stream.getframerate()==manifest['sample_rate'] and stream.getsampwidth()==2
            frames=stream.getnframes();data=stream.readframes(frames)
            assert len(data)==frames*stream.getnchannels()*2 and abs(frames*1000/stream.getframerate()-manifest['duration_ms'])<=1
            assert max(map(abs,array('h',data)))>16
        decoded={'frames':frames,'sample_rate':manifest['sample_rate'],'channels':manifest['channels']}
    else:
        tools=ROOT/'.tools/ffmpeg-7.0.2-amd64-static'
        probe=subprocess.run([str(tools/'ffprobe'),'-v','error','-count_frames','-show_format','-show_streams','-of','json',str(path)],capture_output=True,timeout=25,check=True)
        streams=json.loads(probe.stdout)['streams'];v=next(row for row in streams if row['codec_type']=='video');a=next(row for row in streams if row['codec_type']=='audio')
        assert len(streams)==2 and (v['width'],v['height'],v['codec_name'])==(864,480,'h264')
        assert int(v['nb_read_frames'])==manifest['frame_count']==121 and a['codec_name']=='aac'
        assert abs(float(v['duration'])-float(a['duration']))*1000<=100
        result=subprocess.run([str(tools/'ffmpeg'),'-v','error','-nostdin','-i',str(path),'-threads','2','-f','null','-'],capture_output=True,timeout=30)
        assert result.returncode==0 and result.stderr==b'',result.stderr
        decoded={'video_frames':int(v['nb_read_frames']),'container_audio_video_offset_ms':round(abs(float(v['duration'])-float(a['duration']))*1000)}
    folder=os.getenv('TULSHE_VERIFY_EVIDENCE_DIR')
    if folder:
        out=Path(folder);out.mkdir(parents=True,exist_ok=True)
        (out/f'independent-{profile}-{index}.json').write_text(json.dumps({'evidence_source':str(evidence.relative_to(ROOT)),'artifact_sha256':manifest['sha256'],'manifest':manifest,'full_decode':decoded,'scope':'Read-only independent decoding of retained actual owner smoke bytes; no new inference or semantic/human quality claim.'},indent=2)+'\n')
