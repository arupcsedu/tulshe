"""Container-only codec worker. Never import application configuration or secrets."""
import hashlib,json,math,os,re,resource,subprocess,sys,time,warnings
from pathlib import Path

MAX_JSON=65536;MAX_INPUT=512*1024*1024
class Rejected(ValueError):pass
def isolation_policy():
    status=Path('/proc/self/status').read_text()
    memory=int(Path('/sys/fs/cgroup/memory.max').read_text());pids=int(Path('/sys/fs/cgroup/pids.max').read_text())
    quota,period=map(int,Path('/sys/fs/cgroup/cpu.max').read_text().split())
    interfaces=[line.split(':',1)[0].strip() for line in Path('/proc/net/dev').read_text().splitlines()[2:]]
    if os.getuid()==0 or not re.search(r'^Seccomp:\s+2$',status,re.M) or not re.search(r'^NoNewPrivs:\s+1$',status,re.M) or not re.search(r'^CapEff:\s+0+$',status,re.M):raise Rejected('Required kernel confinement is absent')
    if not 0<memory<=1073741824 or not 0<pids<=64 or quota<=0 or quota>period or interfaces!=['lo'] or Path('/dev/nvidia0').exists():raise Rejected('Required cgroup/network isolation is absent')
    if os.access('/opt/sandbox',os.W_OK) or os.access('/inputs/request.json',os.W_OK) or os.statvfs('/work').f_files>128:raise Rejected('Required filesystem isolation is absent')
    return {'memory_bytes':memory,'pids':pids,'cpu_quota':quota,'cpu_period':period}
def bounded_process(arguments,timeout,max_bytes=32768):
    # Child diagnostics may contain attacker-controlled metadata: they never leave
    # this cell. OS limits and the outer container watchdog are authoritative.
    completed=subprocess.run(arguments,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=timeout,check=True)
    if len(completed.stdout)>max_bytes:raise Rejected('Decoder metadata exceeded its bound')
    return completed.stdout

def media_probe(path,options):
    limit=options.get('max_duration_seconds',180);width_cap=options.get('max_width',4096);height_cap=options.get('max_height',4096)
    track_cap=options.get('max_tracks',4);fps_cap=options.get('max_frame_rate',60);frame_cap=options.get('max_frames',10800)
    for value,maximum in [(limit,180),(width_cap,4096),(height_cap,4096),(track_cap,4),(fps_cap,120),(frame_cap,21600)]:
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<value<=maximum:raise Rejected('Unsupported decoder limit')
    command=['/usr/local/bin/ffprobe','-v','error','-threads','2','-protocol_whitelist','file,pipe','-show_entries','format=format_name,duration,size,bit_rate:stream=index,codec_type,codec_name,width,height,sample_rate,channels,avg_frame_rate,r_frame_rate,duration,nb_frames,nb_read_frames,sample_aspect_ratio,display_aspect_ratio,time_base,channel_layout','-of','json']
    if options.get('count_frames'):command+=['-count_frames']
    raw=json.loads(bounded_process([*command,str(path)],30));streams=raw.get('streams',[]);fmt=raw.get('format',{})
    duration=float(fmt.get('duration',0))
    if not math.isfinite(duration) or not 0<duration<=limit or not 1<=len(streams)<=track_cap:raise Rejected('Decoded duration or track count exceeds policy')
    for stream in streams:
        if stream.get('codec_type') not in {'audio','video'}:raise Rejected('Unapproved media track')
        if stream.get('width',0)>width_cap or stream.get('height',0)>height_cap or stream.get('channels',0)>8 or int(stream.get('sample_rate',0))>96000:raise Rejected('Decoded media exceeds resource bounds')
        if stream.get('codec_type')=='video':
            rate=stream.get('avg_frame_rate',stream.get('r_frame_rate','0/1'));parts=rate.split('/');fps=float(parts[0])/float(parts[1]) if len(parts)==2 and float(parts[1]) else 0
            if not math.isfinite(fps) or fps<=0 or fps>fps_cap:raise Rejected('Frame rate exceeds policy')
            frames=stream.get('nb_read_frames',stream.get('nb_frames'))
            if frames not in {None,'N/A'} and int(frames)>frame_cap:raise Rejected('Frame count exceeds policy')
    # -xerror turns truncated/corrupt decoded frames into rejection; there is no
    # success based only on container headers or a short preview sample.
    progress=bounded_process(['/usr/local/bin/ffmpeg','-v','error','-xerror','-nostdin','-threads','2','-protocol_whitelist','file,pipe','-i',str(path),'-map','0','-progress','pipe:1','-stats_period','3600','-f','null','-'],45,max_bytes=16384).decode('ascii')
    if any(int(value)>frame_cap for value in re.findall(r'^frame=(\d+)$',progress,re.M)):raise Rejected('Decoded frame count exceeds policy')
    return {'format':fmt,'streams':streams,'full_decode':True}

def scan(path,envelope):
    size=path.stat().st_size;checksum=hashlib.file_digest(path.open('rb'),'sha256').hexdigest()
    if size!=envelope['size_bytes'] or checksum!=envelope['sha256']:raise Rejected('Object differs from its reservation')
    mime=envelope['mime_type'];head=path.open('rb').read(32)
    if mime=='text/plain':
        text=path.read_text('utf-8')
        if '\x00' in text or text.lstrip().lower().startswith(('<!doctype html','<html','<script','<svg')):raise Rejected('Plain-text policy rejected this content')
        return {'characters':len(text),'full_decode':True}
    if mime in {'image/png','image/jpeg'}:
        from PIL import Image
        if mime=='image/png' and not head.startswith(b'\x89PNG\r\n\x1a\n'):raise Rejected('Image signature differs from declared MIME')
        if mime=='image/jpeg' and not head.startswith(b'\xff\xd8\xff'):raise Rejected('Image signature differs from declared MIME')
        Image.MAX_IMAGE_PIXELS=16000000;warnings.simplefilter('error',Image.DecompressionBombWarning)
        with Image.open(path) as image:
            if image.width>4096 or image.height>4096 or image.width*image.height>16000000 or getattr(image,'n_frames',1)!=1:raise Rejected('Image dimensions/frames exceed policy')
            width,height=image.size;image.verify()
        with Image.open(path) as image:image.load() # Actual complete pixel decode.
        return {'width':width,'height':height,'full_decode':True}
    if mime not in {'audio/wav','audio/mpeg','video/mp4'}:raise Rejected('Unsupported MIME')
    if mime=='audio/wav' and not(head.startswith(b'RIFF') and head[8:12]==b'WAVE'):raise Rejected('WAV signature mismatch')
    if mime=='video/mp4' and head[4:8]!=b'ftyp':raise Rejected('MP4 signature mismatch')
    metadata=media_probe(path,{})
    formats=set(metadata['format'].get('format_name','').split(','))
    if mime=='audio/wav' and 'wav' not in formats or mime=='audio/mpeg' and 'mp3' not in formats:raise Rejected('Decoded MIME mismatch')
    if mime.startswith('audio/') and any(s['codec_type']=='video' for s in metadata['streams']):raise Rejected('Unexpected video track')
    if mime=='video/mp4' and not any(s['codec_type']=='video' for s in metadata['streams']):raise Rejected('Missing video track')
    return {'probe':metadata,'full_decode':True}

def main():
    limits=isolation_policy()
    envelope=json.loads(Path('/inputs/request.json').read_text())
    if envelope.get('version')!=1:raise Rejected('Unsupported sandbox protocol')
    action=envelope['action'];output_limit=envelope.get('max_output_bytes',134217728)
    if isinstance(output_limit,bool) or not isinstance(output_limit,int) or not 1<=output_limit<=134217728:raise Rejected('Invalid output cap')
    resource.setrlimit(resource.RLIMIT_FSIZE,(output_limit,output_limit));resource.setrlimit(resource.RLIMIT_NOFILE,(64,64));resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    metadata={};output=None
    if action=='probe':metadata=media_probe(Path(envelope['input']),envelope.get('options',{}))
    elif action=='scan':metadata=scan(Path(envelope['input']),envelope)
    elif action=='ffmpeg':
        arguments=envelope['arguments']
        if not isinstance(arguments,list) or not 1<=len(arguments)<=256 or any(not isinstance(a,str) or len(a)>8192 for a in arguments):raise Rejected('Invalid encoder arguments')
        output_name=envelope.get('output')
        if not isinstance(output_name,str) or not re.fullmatch(r'/work/output(?:\.(?:mp4|wav|mp3|png|jpg|jpeg|m4a))?',output_name) or arguments[-1]!=output_name:raise Rejected('Output must remain in disposable scratch')
        bounded_process(['/usr/local/bin/ffmpeg','-v','error','-xerror','-nostdin','-y','-protocol_whitelist','file,pipe,crypto','-threads','2',*arguments],180,max_bytes=1024)
        output=Path(output_name)
        if not output.is_file() or output.is_symlink() or not 0<output.stat().st_size<=output_limit:raise Rejected('Encoded output exceeds policy')
    elif action=='isolation-test' and envelope.get('test_policy') is True:
        # Test-only diagnostics contain no application contents or credentials.
        import socket
        network=False
        try:socket.create_connection(('1.1.1.1',443),timeout=.1).close();network=True
        except OSError:pass
        status=Path('/proc/self/status').read_text();seccomp=int(re.search(r'^Seccomp:\s+(\d+)',status,re.M).group(1))
        mount=Path('/proc/self/mountinfo').read_text();work=next(line for line in mount.splitlines() if ' /work ' in line)
        metadata={'network_connected':network,'environment_keys':sorted(os.environ),'uid':os.getuid(),'root_read_only':not os.access('/opt/sandbox',os.W_OK),'input_read_only':not os.access('/inputs/request.json',os.W_OK),'gpu_visible':Path('/dev/nvidia0').exists(),'seccomp':seccomp,'no_new_privileges':bool(re.search(r'^NoNewPrivs:\s+1$',status,re.M)),'work_mount':work,'work_inode_limit':os.statvfs('/work').f_files,'work_byte_limit':os.statvfs('/work').f_blocks*os.statvfs('/work').f_frsize,'cgroups':limits}
    elif action=='resource-test' and envelope.get('test_policy') is True:
        kind=envelope['kind']
        if kind=='memory':junk=bytearray(1024*1024*1024);metadata={'allocated':len(junk)}
        elif kind=='disk':
            with Path('/work/output').open('wb') as stream:
                while True:stream.write(b'x'*1048576)
        elif kind=='inodes':
            for number in range(10000):Path('/work/'+str(number)).touch()
        elif kind=='sleep':time.sleep(60)
        else:raise Rejected('Unknown resource test')
    else:raise Rejected('Unknown sandbox action')
    header={'version':1,'status':'ok','metadata':metadata,'output_bytes':output.stat().st_size if output else 0,'output_sha256':hashlib.file_digest(output.open('rb'),'sha256').hexdigest() if output else None}
    sys.stdout.buffer.write(json.dumps(header,separators=(',',':')).encode()+b'\n');sys.stdout.buffer.flush()
    if output:
        with output.open('rb') as stream:
            for block in iter(lambda:stream.read(65536),b''):sys.stdout.buffer.write(block)
        sys.stdout.buffer.flush()

if __name__=='__main__':
    try:main()
    except BaseException as error:
        # Parser stderr and exception text can contain malicious file metadata.
        code='resource_limit' if isinstance(error,(MemoryError,OSError)) else 'decode_rejected'
        sys.stdout.write(json.dumps({'version':1,'status':'error','code':code})+'\n');sys.stdout.flush();raise SystemExit(2)
