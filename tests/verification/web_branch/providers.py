"""Explicit synthetic real-protocol provider injection; all TCP HTTP is denied."""
import base64,io,socket,subprocess,wave
from pathlib import Path
import httpx

def configure(root):
    root=Path(root);root.mkdir(mode=0o700,parents=True,exist_ok=True)
    state={'vendor_posts':0,'output_downloads':0,'tool_calls':[],'denied_tcp_http':0}
    sync=httpx.HTTPTransport.__init__;async_init=httpx.AsyncHTTPTransport.__init__
    def deny_sync(self,*args,**kwargs):
        if not kwargs.get('uds'):state['denied_tcp_http']+=1;raise RuntimeError('Synthetic browser fixture forbids real TCP HTTP')
        sync(self,*args,**kwargs)
    def deny_async(self,*args,**kwargs):
        if not kwargs.get('uds'):state['denied_tcp_http']+=1;raise RuntimeError('Synthetic browser fixture forbids real TCP HTTP')
        async_init(self,*args,**kwargs)
    httpx.HTTPTransport.__init__=deny_sync;httpx.AsyncHTTPTransport.__init__=deny_async
    from services.api.test_provider_runtime import configure_profiles
    from services.api import provider_runtime as runtime
    from services.workers.media.native.conditioned import codec_binary
    import os
    file,_=configure_profiles(root/'operator');os.environ.update(TULSHE_PROVIDER_ENABLED='1',TULSHE_PROVIDER_PROFILES_FILE=str(file))
    video=root/'synthetic.mp4';subprocess.run([codec_binary('ffmpeg'),'-nostdin','-v','error','-f','lavfi','-i','color=c=blue:s=1280x720:r=24:d=2','-c:v','libx264','-threads','2','-preset','ultrafast','-pix_fmt','yuv420p','-y',str(video)],check=True,timeout=15);payload=video.read_bytes();output=io.BytesIO()
    with wave.open(output,'wb')as stream:stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(b'\x10\x00'*48000*30)
    audio=output.getvalue();remote='12345678-1234-4234-8234-123456789abc'
    def vendor(request):
        if request.method=='POST':
            state['vendor_posts']+=1
            if 'lyria-002:predict' in request.url.path:return httpx.Response(200,json={'predictions':[{'mimeType':'audio/wav','audioContent':base64.b64encode(audio).decode()}]})
            return httpx.Response(200,json={'id':remote})
        if request.method=='DELETE':return httpx.Response(204)
        return httpx.Response(200,json={'id':remote,'status':'SUCCEEDED','cost':{'credits':60},'output':['https://outputs.vendor.test/video.mp4']})
    def download(request):
        state['output_downloads']+=1
        if 'authorization' in request.headers:raise RuntimeError('Supplier credentials must not reach output host')
        return httpx.Response(200,headers={'content-type':'video/mp4'},stream=httpx.ByteStream(payload))
    original=runtime.Runtime.call
    def call(service,name,args):state['tool_calls'].append(name);return original(service,name,args)
    runtime.Runtime.call=call
    runtime.runtime_for=lambda q:runtime.Runtime(runtime.frozen(q),transport=httpx.MockTransport(vendor),download_transport=httpx.MockTransport(download),resolver=lambda *_a,**_k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))])
    return state
