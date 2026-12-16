"""One isolated offline WAN TI2V job; private request file and safe diagnostics."""
import argparse,gc,json,os,re,signal,stat,subprocess,sys,time,traceback,wave
from pathlib import Path
from .story_wan import (DIAGNOSTIC_PREFIX,EXECUTION_SECONDS,FPS,HEIGHT,NATIVE_SOURCE,
                       WIDTH,manifest,runtime_versions,validate_request)
from .validation import MediaError

STOP=False
def stop_requested(_signal,_frame):
    global STOP
    STOP=True

def read_request(path):
    path=Path(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        info=os.fstat(stream.fileno())
        if (not path.is_absolute()or path.resolve()!=path or not stat.S_ISREG(info.st_mode)
                or info.st_uid!=os.getuid()or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600
                or not 1<=info.st_size<=65536):raise MediaError('INVALID_INPUT','The native WAN request must be an owned private file')
        data=stream.read(65537)
        after=os.fstat(stream.fileno());linked=path.lstat()
        seal=lambda row:(row.st_dev,row.st_ino,row.st_size,row.st_mtime_ns,row.st_ctime_ns)
        if len(data)!=info.st_size or seal(info)!=seal(after)or seal(after)!=seal(linked):
            raise MediaError('INVALID_INPUT','The native WAN request changed')
    body=json.loads(data)
    keys={'schema_version','model_path','source_path','checkpoint_digest','parameters','prompt','scene_plan',
          'output','work_directory','reference_path','master_path','master_offset_ms'}
    if type(body)is not dict or set(body)!=keys or body['schema_version']!='wan-story-native-v1':
        raise MediaError('INVALID_INPUT','Only the exact native WAN request is accepted')
    settings,shots=validate_request(body['prompt'],body['parameters'],body['scene_plan'])
    if body['checkpoint_digest']!=manifest()['checkpoint_digest']:
        raise MediaError('CHECKPOINT_MISMATCH','Native WAN request differs from its exact snapshot')
    for key in('model_path','source_path','work_directory'):
        p=Path(body[key])
        if not p.is_absolute()or p.resolve()!=p or not p.is_dir():raise MediaError('INVALID_INPUT','Native WAN paths must be exact canonical directories')
    folder=Path(body['work_directory']);output=Path(body['output'])
    if path.parent!=folder or not output.is_absolute()or output.resolve()!=output or output.exists():
        raise MediaError('INVALID_INPUT','Native WAN output must be a new canonical file')
    for key in('reference_path','master_path'):
        if body[key]is not None:
            p=Path(body[key]);info=p.lstat()
            if not p.is_absolute()or p.resolve()!=p or not stat.S_ISREG(info.st_mode):raise MediaError('INVALID_INPUT','Native WAN inputs must be canonical immutable files')
    offset=body['master_offset_ms']
    if type(offset)is not int or not 0<=offset<=120000 or body['master_path']is None and offset:
        raise MediaError('INVALID_LIMIT','Native WAN audio offset is invalid')
    if body['master_path']is not None:
        with wave.open(body['master_path'],'rb')as audio:
            if (audio.getsampwidth()!=2 or audio.getnchannels()not in{1,2}or audio.getframerate()not in{24000,44100,48000}
                    or audio.getnframes()>audio.getframerate()*120
                    or offset+settings['duration_seconds']*1000>audio.getnframes()*1000/audio.getframerate()):
                raise MediaError('INVALID_INPUT','The selected PCM16 master must contain the complete requested excerpt')
    return body,settings,shots

def assembly_command(segments,body,settings):
    """All segments have identical stream geometry/fps/encoder settings."""
    folder=Path(body['work_directory']);playlist=folder/'segments.ffconcat'
    # Only fixed worker-generated shot basenames enter FFmpeg's concat parser.
    if any(p.parent!=folder or not re.fullmatch(r'shot-[0-5]\.mp4',p.name)for p in segments):
        raise MediaError('INVALID_INPUT','Native WAN segment list is outside the private work directory')
    with playlist.open('x')as stream:
        stream.write('ffconcat version 1.0\n')
        for path in segments:stream.write("file '"+path.name+"'\n")
    command=['/usr/bin/ffmpeg','-nostdin','-v','error','-f','concat','-safe','1','-i',str(playlist)]
    if body['master_path']is not None:
        command+=['-ss',str(body['master_offset_ms']/1000),'-i',body['master_path'],'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','192k']
    else:command+=['-map','0:v:0','-c:v','copy','-an']
    return command+['-map_metadata','-1','-t',str(settings['duration_seconds']),'-movflags','+faststart',body['output']]

def video_encode_command(path,frames,width=WIDTH,height=HEIGHT):
    """Bound each real shot's bitrate so a complete 30s result stays inside the output byte envelope."""
    return ['/usr/bin/ffmpeg','-nostdin','-v','error','-f','rawvideo','-pixel_format','rgb24',
            '-video_size',str(width)+'x'+str(height),'-framerate',str(FPS),'-i','pipe:0',
            '-an','-c:v','libx264','-preset','medium','-crf','20','-maxrate','3500k',
            '-bufsize','3500k','-threads','4','-pix_fmt','yuv420p','-frames:v',str(frames),
            '-map_metadata','-1',str(path)]

def encode_video(video,path,boundary):
    import torch
    process=subprocess.Popen(video_encode_command(path,video.shape[1],video.shape[3],video.shape[2]),stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for frame in video.unbind(1):
            boundary()
            # Encoding quantization is normal RGB8 output, not frame synthesis.
            rgb=((frame.clamp(-1,1)+1)*127.5).round().to(dtype=torch.uint8).permute(1,2,0).contiguous()
            process.stdin.write(rgb.numpy().tobytes())
        process.stdin.close();process.wait(timeout=120)
        if process.returncode:raise MediaError('ENCODING_FAILED','Native WAN shot encoding failed')
    finally:
        if process.stdin is not None and not process.stdin.closed:
            try:process.stdin.close()
            except OSError:pass
        if process.poll()is None:
            process.terminate()
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)

def safe_diagnostic(error):
    def safe(value):return value if re.fullmatch(r'[A-Za-z0-9_.<>-]{1,120}',value)else'native'
    frames=[{'file':safe(Path(frame.filename).name),'function':safe(frame.name),'line':min(10000000,max(1,frame.lineno))}
            for frame in traceback.extract_tb(error.__traceback__,limit=12)]
    klass=type(error).__name__
    if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,79}',klass):klass='NativeError'
    result={'schema_version':'wan-story-native-failure-v1','error_class':klass,'frames':frames}
    while len(json.dumps(result,separators=(',',':')).encode())>4000 and frames:frames.pop(0)
    return result

def run(path):
    body,settings,shots=read_request(path);runtime_versions()
    from . import story_video_spec as spec
    geometry=spec.geometry('video-wan22',{key:value for key,value in settings.items()if key!='frame_rate'})
    width,height=geometry['native_width'],geometry['native_height']
    if (os.getenv('TULSHE_GPU_PROFILE')!='two-a100'or os.getenv('TULSHE_STORY_PHYSICAL_DEVICE')!='4'
            or os.getenv('CUDA_VISIBLE_DEVICES')!='0'or os.getenv('NVIDIA_VISIBLE_DEVICES')not in{'4','void'}
            or os.getenv('TULSHE_STORY_RESOURCE_POOL_ID')!='gpu-media'or os.getenv('TULSHE_MEDIA_GPU_LOCK')!='/shared/gpu4.lock'
            or os.getenv('HF_HUB_OFFLINE')!='1'or os.getenv('TRANSFORMERS_OFFLINE')!='1'):
        raise MediaError('GPU_PROFILE_MISMATCH','Native WAN story requires the assigned offline physical A1004 namespace')
    import torch
    torch.set_num_threads(4);torch.set_num_interop_threads(2)
    if not torch.cuda.is_available()or torch.cuda.device_count()!=1 or torch.cuda.get_device_capability(0)!=(8,0)or'A100'not in torch.cuda.get_device_name(0):
        raise MediaError('GPU_PROFILE_MISMATCH','Native WAN story requires exactly one A100 SM80 at logical0')
    source=Path(body['source_path']);sys.path.insert(0,str(source))
    revision=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True,stderr=subprocess.DEVNULL).strip()
    if revision!=NATIVE_SOURCE:raise MediaError('RUNTIME_MISMATCH','Native WAN source revision changed')
    from PIL import Image,ImageOps
    import wan
    from wan.configs import WAN_CONFIGS
    from wan.modules.attention import FLASH_ATTN_2_AVAILABLE,FLASH_ATTN_3_AVAILABLE
    if FLASH_ATTN_2_AVAILABLE is not True or FLASH_ATTN_3_AVAILABLE is not False:
        raise MediaError('RUNTIME_MISMATCH','Native WAN story requires its exact FA2 attention stack')
    pipe=None;hooks=[];started=time.monotonic();folder=Path(body['work_directory']);segments=[]
    def boundary(_module=None,_args=None):
        if STOP:raise InterruptedError('Native WAN story cancelled at a model boundary')
        if time.monotonic()-started>EXECUTION_SECONDS:raise MediaError('INFERENCE_TIMEOUT','Native WAN story exceeded its accepted execution window')
    try:
        boundary()
        pipe=wan.WanTI2V(config=WAN_CONFIGS['ti2v-5B'],checkpoint_dir=body['model_path'],device_id=0,rank=0,
            t5_fsdp=False,dit_fsdp=False,use_sp=False,t5_cpu=False,init_on_cpu=True,convert_model_dtype=True)
        # Explicitly stage T5 before DiT, as in the existing qualified WAN
        # placement path; both stay BF16 and the native call offloads between.
        pipe.model.cpu();torch.cuda.empty_cache()
        for module in[pipe.text_encoder.model,*pipe.text_encoder.model.blocks,pipe.model]:
            hooks.append(module.register_forward_pre_hook(boundary))
        reference=None
        if body['reference_path']is not None:
            with Image.open(body['reference_path'])as image:
                image.load();reference=ImageOps.fit(image.convert('RGB'),(width,height),method=Image.Resampling.LANCZOS,centering=(.5,.5))
        for shot in shots:
            boundary();native_frames=shot['duration_seconds']*FPS+1;retained=native_frames-1
            video=pipe.generate(input_prompt=shot['prompt'],img=reference,size=(width,height),max_area=width*height,
                frame_num=native_frames,shift=5.0,sample_solver='unipc',sampling_steps=50,guide_scale=5.0,
                seed=shot['seed'],offload_model=True)
            if not isinstance(video,torch.Tensor)or tuple(video.shape)!=(3,native_frames,height,width):
                raise MediaError('INVALID_OUTPUT','Native WAN shot did not match its exact requested frame geometry')
            video=video[:,:retained].float().cpu()
            if not bool(torch.isfinite(video).all()):raise MediaError('INVALID_OUTPUT','Native WAN shot contains invalid pixel values')
            last=((video[:,-1].clamp(-1,1)+1)*127.5).round().to(torch.uint8).permute(1,2,0).numpy()
            reference=Image.fromarray(last,'RGB')
            segment=folder/('shot-'+str(shot['index'])+'.mp4')
            x,y=geometry['crop_x'],geometry['crop_y']
            published=video[:,:,y:y+geometry['height'],x:x+geometry['width']]
            if tuple(published.shape)!=(3,retained,geometry['height'],geometry['width']):
                raise MediaError('INVALID_OUTPUT','Native WAN output crop differs from the selected dimensions')
            encode_video(published,segment,boundary)
            del published
            if not segment.is_file()or segment.stat().st_size==0:raise MediaError('ENCODING_FAILED','Native WAN shot encoding did not produce a complete file')
            segments.append(segment);del video;gc.collect();torch.cuda.empty_cache()
        boundary()
        encoded=subprocess.run(assembly_command(segments,body,settings),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=120)
        if encoded.returncode or not Path(body['output']).is_file():raise MediaError('ENCODING_FAILED','Native WAN shot assembly failed')
        boundary()
    finally:
        for hook in reversed(hooks):hook.remove()
        if pipe is not None:
            pipe.model.cpu();pipe.text_encoder.model.cpu()
        gc.collect()
        if torch.cuda.is_initialized():torch.cuda.synchronize();torch.cuda.empty_cache();torch.cuda.synchronize()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--request-file',required=True);args=parser.parse_args()
    signal.signal(signal.SIGTERM,stop_requested);safe_fd=os.dup(2)
    try:
        with open(os.devnull,'wb')as discard:
            os.dup2(discard.fileno(),2);os.dup2(discard.fileno(),1)
        try:run(args.request_file);return 0
        except BaseException as error:
            os.write(safe_fd,b'\n'+DIAGNOSTIC_PREFIX+json.dumps(safe_diagnostic(error),separators=(',',':')).encode()+b'\n');return 1
    finally:os.close(safe_fd)

if __name__=='__main__':raise SystemExit(main())
