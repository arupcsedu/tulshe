"""Actual CPU MP4 decoding; synthetic colors are not generated model evidence."""
import hashlib
from pathlib import Path
import pytest
from . import model_lab_production_jobs as bridge


@pytest.mark.parametrize('duration',[20,25,30,True,None])
def test_long_file_requires_original_preview_scope_before_decoder(tmp_path,monkeypatch,duration):
    from services.workers.media.native import story_video_runtime
    path=tmp_path/'not-decoded.mp4';path.write_bytes(b'Untrusted input, not a generated video.')
    def unexpected(*args,**kwargs):raise AssertionError('Unscoped long video must not enter decoding')
    monkeypatch.setattr(story_video_runtime,'validate_output',unexpected)
    job={'payload':{'parameters':{'duration_seconds':duration}}}
    with pytest.raises(ValueError,match='PRODUCTION_MP4_UNBOUND_DURATION'):
        bridge.validate_file(job,path,{})


def test_returned_mp4_is_fully_decoded_and_changed_bytes_rejected(tmp_path):
    from services.asset_processing.client import configuration,run_ffmpeg,SandboxUnavailable
    try:configuration()
    except SandboxUnavailable:pytest.skip('Pinned CPU decode sandbox required')
    path=tmp_path/'synthetic-cpu-color.mp4'
    run_ffmpeg(['-nostdin','-v','error','-f','lavfi','-i','color=c=blue:s=854x480:r=24:d=5',
        '-f','lavfi','-i','anullsrc=r=48000:cl=stereo','-t','5','-c:v','libx264','-threads','1','-preset','ultrafast',
        '-pix_fmt','yuv420p','-c:a','aac','-shortest',str(path)],output=path,timeout=30)
    job={'payload':{'parameters':{'resolution':'480p','aspect_ratio':'16:9','duration_seconds':5,'seed':42}}}
    metadata={'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'size_bytes':path.stat().st_size}
    decoded=bridge.validate_file(job,path,metadata)
    assert decoded['decode_sandbox']['full_decode']is True and decoded['frame_count']==120
    with pytest.raises(ValueError):bridge.validate_file(job,path,{**metadata,'sha256':'0'*64})
    broken=tmp_path/'truncated.mp4';broken.write_bytes(path.read_bytes()[:128])
    with pytest.raises(Exception):bridge.validate_file(job,broken,metadata)
