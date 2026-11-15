"""Bounded encrypted local trace spool; no raw SDK events or payload fields."""
import fcntl,json,os
from pathlib import Path
from opentelemetry.sdk.trace.export import SpanExporter,SpanExportResult
from services.api.crypto import seal_json,open_json
from .telemetry import labels

class EncryptedSpanExporter(SpanExporter):
    def __init__(self,path,*,keyring=None,max_bytes=20*1024*1024):
        self.path=Path(path);self.keyring=keyring;self.max_bytes=max_bytes
        self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    def export(self,spans):
        try:
            lock_path=self.path.with_name(self.path.name+'.lock')
            descriptor=os.open(lock_path,os.O_RDWR|os.O_CREAT,0o600)
            with os.fdopen(descriptor,'r+') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                if self.path.exists() and self.path.stat().st_size>=self.max_bytes:os.replace(self.path,self.path.with_name(self.path.name+'.1'))
                descriptor=os.open(self.path,os.O_WRONLY|os.O_APPEND|os.O_CREAT,0o600)
                with os.fdopen(descriptor,'ab') as stream:
                    for span in spans:
                        name=span.name if span.name in {'tulshe.http','tulshe.job','tulshe.stage','tulshe.ledger','tulshe.safety'} else 'tulshe.stage'
                        value={'name':name,'trace_id':format(span.context.trace_id,'032x'),'span_id':format(span.context.span_id,'016x'),'start_time':span.start_time,'end_time':span.end_time,'attributes':labels(dict(span.attributes or {}))}
                        encrypted=seal_json(value,context='operational-trace:'+self.path.name,keyring=self.keyring)
                        stream.write(json.dumps(encrypted,separators=(',',':')).encode()+b'\n')
            return SpanExportResult.SUCCESS
        except Exception:return SpanExportResult.FAILURE
    def shutdown(self):pass
    def force_flush(self,timeout_millis=30000):return True
    def records(self,path=None):
        with Path(path or self.path).open('rb') as stream:
            for line in stream:
                if len(line)>65536:raise ValueError('Encrypted trace record exceeds its bound')
                yield open_json(json.loads(line),context='operational-trace:'+self.path.name,keyring=self.keyring)
