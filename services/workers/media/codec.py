"""Real bounded codec fixtures. Tone/color bars establish packaging, not AI quality."""
import hashlib
import json
import subprocess
from pathlib import Path
from services.api.assets import binary, probe

def generate(directory:Path,mode:str,parameters:dict,*,cancelled=lambda:False):
    directory.mkdir(parents=True,exist_ok=True)
    if cancelled():raise InterruptedError("cancelled")
    duration=parameters.get("duration_seconds",5 if mode=="video" else 3)
    if not isinstance(duration,int) or not 1<=duration<=120:raise ValueError("Invalid duration")
    if mode=="video":
        height=1080 if parameters.get("resolution")=="1080p" else 720
        width=1920 if height==1080 else 1280
        aspect=parameters.get("aspect_ratio","16:9")
        if aspect=="9:16":width,height=height,width
        elif aspect=="1:1":width=height
        path=directory/"fixture.mp4"
        args=["-f","lavfi","-i",f"testsrc2=size={width}x{height}:rate=24","-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t",str(duration),"-c:v","libx264","-preset","ultrafast","-threads","2","-pix_fmt","yuv420p","-c:a","aac","-ac","2","-movflags","+faststart",str(path)]
        mime="video/mp4"
    else:
        path=directory/"fixture.wav"
        args=["-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t",str(duration),"-ac","2","-c:a","pcm_s16le",str(path)]
        mime="audio/wav"
    process=subprocess.Popen([binary("ffmpeg"),"-v","error","-nostdin","-y",*args],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    import time
    started=time.monotonic()
    while process.poll() is None:
        if cancelled() or time.monotonic()-started>90:
            process.kill();process.communicate();path.unlink(missing_ok=True)
            raise InterruptedError("Media generation cancelled or deadline exceeded")
        time.sleep(.05)
    _,error=process.communicate()
    if process.returncode:raise ValueError("Fixture encode failed")
    metadata=probe(path)
    if cancelled():path.unlink(missing_ok=True);raise InterruptedError("cancelled")
    return path,mime,metadata

def describe(path,mime,metadata):
    audio=next((s for s in metadata["streams"] if s["codec_type"]=="audio"),{})
    video=next((s for s in metadata["streams"] if s["codec_type"]=="video"),{})
    result={"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"size_bytes":path.stat().st_size,"mime_type":mime,"duration_ms":round(float(metadata["format"]["duration"])*1000),"audio_present":bool(audio),"codec":video.get("codec_name",audio.get("codec_name")),"sample_rate":int(audio.get("sample_rate",0)),"channels":audio.get("channels",0)}
    if video:result.update(width=video["width"],height=video["height"],frame_rate=24)
    return result
