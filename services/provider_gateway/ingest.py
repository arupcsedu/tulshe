"""Bounded supplier-output ingest, pinned DNS/TLS origin and canonical quarantine.

No supplier credentials are forwarded to media URLs. This internal stage does
not publish assets or establish supplier cost/quality.
"""
import hashlib,ipaddress,math,os,socket,ssl,tempfile,time
from pathlib import Path
from urllib.parse import urlsplit
from importlib.metadata import version
import httpx,httpcore
from httpcore._backends.sync import SyncBackend
from .gateway import ProviderError
from .real_adapters import output_url

class PinnedDNSBackend(SyncBackend):
 def __init__(self,hostname,address,delegate=None):self.hostname=hostname;self.address=address;self.delegate=delegate or SyncBackend()
 def connect_tcp(self,host,port,timeout=None,local_address=None,socket_options=None):
  if host!=self.hostname or port!=443:raise ProviderError('OUTPUT_ORIGIN','Only the validated media origin may be connected')
  # HTTPcore retains the original origin for Host and TLS server_hostname; only
  # the TCP destination changes. No second hostname lookup can rebind the IP.
  return self.delegate.connect_tcp(self.address,port,timeout,local_address,socket_options)

def pinned_transport(host,address):
 if version('httpx')!='0.28.1' or version('httpcore')!='1.0.9':raise ProviderError('TRANSPORT_VERSION','Review pinned DNS transport before changing HTTP dependencies')
 transport=httpx.HTTPTransport(trust_env=False,retries=0);transport.close()
 transport._pool=httpcore.ConnectionPool(ssl_context=ssl.create_default_context(),max_connections=1,max_keepalive_connections=0,retries=0,network_backend=PinnedDNSBackend(host,address))
 return transport

def resolve_public(host,resolver=socket.getaddrinfo):
 try:answers=resolver(host,443,type=socket.SOCK_STREAM)
 except OSError:raise ProviderError('OUTPUT_DNS','Supplier media DNS lookup failed')
 addresses=[]
 for answer in answers:
  try:address=ipaddress.ip_address(answer[4][0])
  except (ValueError,IndexError,TypeError):raise ProviderError('OUTPUT_DNS','Supplier media DNS returned an invalid address')
  if not address.is_global:raise ProviderError('OUTPUT_DNS','Every supplier media address must be globally routable')
  addresses.append(str(address))
 if not addresses:raise ProviderError('OUTPUT_DNS','Supplier media DNS returned no usable addresses')
 return addresses[0]

def inspect_mp4(path,*,duration_ms,width,height,cancelled=lambda:False):
 try:
  from services.asset_processing.client import probe,SandboxError
 except ImportError:raise ProviderError('OUTPUT_SANDBOX_UNAVAILABLE','The pinned offline media sandbox is required; no host decoder fallback exists')
 try:data=probe(path,count_frames=True,cancelled=cancelled,timeout=20,max_duration_seconds=duration_ms/1000+.1,max_width=width,max_height=height,max_tracks=2,max_frame_rate=30,max_frames=math.ceil((duration_ms/1000+.1)*30))
 except SandboxError:raise ProviderError('OUTPUT_DECODE','Supplier MP4 failed bounded offline-container decode')
 if data.get('_sandbox',{}).get('full_decode') is not True:raise ProviderError('OUTPUT_SANDBOX_UNAVAILABLE','Complete offline-container decode proof is required')
 try:
  streams=data['streams'];videos=[s for s in streams if s['codec_type']=='video'];audios=[s for s in streams if s['codec_type']=='audio'];v=videos[0]
  if len(videos)!=1 or len(audios)>1 or len(streams)!=len(videos)+len(audios) or v['codec_name']!='h264' or (v['width'],v['height'])!=(width,height):raise ValueError()
  duration=float(v['duration']);frames=int(v['nb_read_frames']);numerator,denominator=map(int,v['avg_frame_rate'].split('/'));fps=numerator/denominator
  if not math.isfinite(duration) or not 0<duration<=duration_ms/1000+.1 or not 0<fps<=30 or not 1<=frames<=math.ceil((duration_ms/1000+.1)*30):raise ValueError()
  if audios and (audios[0]['codec_name']!='aac' or abs(float(audios[0]['duration'])-duration)>.1):raise ValueError()
 except (ValueError,KeyError,IndexError,ZeroDivisionError):raise ProviderError('OUTPUT_FORMAT','Supplier output geometry, duration, streams or frame cap differ from accepted bounds')
 return {'mime_type':'video/mp4','codec':'h264+aac' if audios else 'h264','width':width,'height':height,'duration_ms':round(duration*1000),'frame_count':frames,'frame_rate':fps,'audio_present':bool(audios),'decode_sandbox':data['_sandbox']}

class RunwayOutputIngestor:
 def __init__(self,*,allowed_hosts,transport=None,resolver=socket.getaddrinfo,egress_approved=False):
  self.allowed_hosts=frozenset(allowed_hosts);self.transport=transport;self.resolver=resolver;self.egress_approved=egress_approved
 def ingest(self,url,target,*,duration_ms,width,height,cancelled=lambda:False):
  output_url(url,self.allowed_hosts);host=urlsplit(url).hostname
  if (width,height) not in {(1280,720),(720,1280)} or type(duration_ms) is not int or not 2000<=duration_ms<=5000:raise ProviderError('OUTPUT_CAP','Only the accepted two-to-five-second720p video profile can be ingested')
  if not isinstance(self.transport,httpx.MockTransport) and (self.transport is not None or self.egress_approved is not True):raise ProviderError('OUTPUT_EGRESS_DISABLED','Separate operator media-download egress approval is required')
  address=resolve_public(host,self.resolver);transport=self.transport or pinned_transport(host,address)
  target=Path(target)
  if target.exists():raise ProviderError('OUTPUT_CONFLICT','Canonical quarantine output already exists')
  target.parent.mkdir(mode=0o700,parents=True,exist_ok=True);started=time.monotonic()
  try:
   with tempfile.TemporaryDirectory(prefix='supplier-download-',dir=target.parent) as temp:
    original=Path(temp)/'input.mp4';sanitized=Path(temp)/'canonical.mp4';size=0
    with httpx.Client(transport=transport,timeout=10,trust_env=False,follow_redirects=False) as client:
     with client.stream('GET',url,headers={'Accept':'video/mp4','Accept-Encoding':'identity'}) as response:
      if response.status_code!=200 or response.headers.get('content-type','').split(';')[0].strip().lower()!='video/mp4' or response.headers.get('content-encoding','identity').lower()!='identity':raise ProviderError('OUTPUT_HTTP','Supplier download redirected or returned a non-MP4 encoding')
      declared=response.headers.get('content-length')
      if declared is not None and (not declared.isdecimal() or not 1024<=int(declared)<=20*1024*1024):raise ProviderError('OUTPUT_CAP','Supplier download declares an invalid byte bound')
      with original.open('xb') as stream:
       os.chmod(original,0o600)
       for chunk in response.iter_raw():
        if cancelled():raise InterruptedError('Supplier output ingest cancelled')
        if time.monotonic()-started>20:raise ProviderError('OUTPUT_TIMEOUT','Supplier output download exceeded its deadline')
        size+=len(chunk)
        if size>20*1024*1024:raise ProviderError('OUTPUT_CAP','Supplier output exceeded its maximum transfer size')
        stream.write(chunk)
      if size<1024 or declared is not None and size!=int(declared):raise ProviderError('OUTPUT_CAP','Supplier output transfer length is inconsistent')
    with original.open('rb') as stream:header=stream.read(12)
    if len(header)!=12 or header[4:8]!=b'ftyp':raise ProviderError('OUTPUT_FORMAT','Supplier video MIME is inconsistent with MP4 bytes')
    inspect_mp4(original,duration_ms=duration_ms,width=width,height=height,cancelled=cancelled)
    # Full decode/re-encode strips untrusted metadata, chapters and extra tracks.
    try:
     from services.asset_processing.client import run_ffmpeg,SandboxError
     run_ffmpeg(['-nostdin','-v','error','-xerror','-max_alloc','67108864','-protocol_whitelist','file','-f','mov','-enable_drefs','0','-threads','2','-filter_threads','1','-i',str(original),'-map','0:v:0','-map','0:a:0?','-map_metadata','-1','-map_chapters','-1','-sn','-dn','-c:v','libx264','-threads','2','-preset','ultrafast','-tune','zerolatency','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(sanitized)],inputs=[original],output=sanitized,cancelled=cancelled,timeout=20,max_output_bytes=20*1024*1024)
    except ImportError:raise ProviderError('OUTPUT_SANDBOX_UNAVAILABLE','The pinned offline media sandbox is required')
    except SandboxError:raise ProviderError('OUTPUT_DECODE','Supplier canonical encode failed in its bounded offline container')
    if cancelled():raise InterruptedError('Supplier output ingest cancelled before canonical publication')
    if not 1024<=sanitized.stat().st_size<=20*1024*1024:raise ProviderError('OUTPUT_CAP','Canonical MP4 exceeds the admitted byte bound')
    metadata=inspect_mp4(sanitized,duration_ms=duration_ms,width=width,height=height,cancelled=cancelled);os.chmod(sanitized,0o600);os.replace(sanitized,target)
    return dict(metadata,sha256=hashlib.sha256(target.read_bytes()).hexdigest(),size_bytes=target.stat().st_size,validation_state='quarantined',canonical=True)
  except BaseException:target.unlink(missing_ok=True);raise
