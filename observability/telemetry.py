"""Explicit OTel instrumentation with bounded labels and no automatic payload capture."""
from contextlib import contextmanager
import math,os,re,threading,time
from urllib.parse import urlsplit

LABELS={
 'mode':{'text','image','speech','song','effects','video','research_brief','deep_research','export','training','unknown'},
 'engine':{'fixture-vllm','fixture-sglang','native-vllm-text','native-sglang-text','native-pretrained-text','native-pretrained-lora','trained-smollm-cpu','native-diffusers-image','native-qwen3-tts','native-acestep-music','native-kandinsky6-video','native-moss-effects','native-codec-fixture','wikipedia-readonly','wikipedia-qwen38-research','editor-export','fixture-provider-video','fixture-provider-audio','unknown'},
 'profile':{'cpu-dev','gpu-staging','live-read-only','research-staging','cpu-training','cpu-pretrained-lora','cpu-pretrained-staging','unknown'},
 'stage':{'api','admission','queue','inference','encoding','validation','safety','storage','settlement','deletion','research','provider','unknown'},
 'status':{'queued','processing','validating','completed','partial','failed','cancelled','allow','review','block','ok','error','unknown'},
 'queue':{'interactive','research','image','short-media','long-media','media','provider','encoding','training','unknown'},
 'method':{'GET','POST','PUT','PATCH','DELETE','HEAD','OPTIONS','unknown'},
 'status_class':{'1xx','2xx','3xx','4xx','5xx','unknown'},
 'reason':{'signature','cross_tenant','egress','safety_failure','unknown'},
}
COUNTERS={'tulshe_api_requests','tulshe_request_failures','tulshe_jobs','tulshe_stream_chunks','tulshe_input_tokens','tulshe_output_tokens','tulshe_cached_tokens','tulshe_retries','tulshe_safety_decisions','tulshe_deletions','tulshe_admissions','tulshe_security_rejections'}
HISTOGRAMS={'tulshe_api_duration_seconds','tulshe_job_queue_seconds','tulshe_job_duration_seconds','tulshe_text_ttft_seconds','tulshe_stream_chunk_interval_seconds','tulshe_stage_duration_seconds','tulshe_gpu_seconds','tulshe_output_credit_units'}
BUCKETS=(.005,.01,.025,.05,.1,.25,.35,.5,1,2.5,5,10,30,60,100,180,300,420,900)

def labels(value):
    result={}
    for name,item in (value or {}).items():
        if name in LABELS:result[name]=item if isinstance(item,str) and item in LABELS[name] else 'unknown'
        elif name=='route' and isinstance(item,str) and (item=='unmatched' or re.fullmatch(r'/[a-zA-Z0-9_/{}/.-]{0,160}',item)) and '?' not in item:result[name]=item
    return result

def private_collector(value):
    part=urlsplit(value)
    if part.scheme not in {'http','https'} or part.hostname not in {'127.0.0.1','localhost','otel-collector','otel-collector.internal'} or part.username or part.password or part.query or part.fragment:raise ValueError('Telemetry exports require a configured private collector origin')
    if part.path not in {'','/'}:raise ValueError('Configure the collector origin without a path')
    return value.rstrip('/')

class Telemetry:
    def __init__(self,*,enabled=False,span_exporter=None,metric_reader=None):
        self.lock=threading.Lock();self.counters={};self.histograms={};self.instruments={};self.tracer=None;self.meter=None;self.providers=[]
        if enabled or span_exporter is not None or metric_reader is not None:
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor,SimpleSpanProcessor
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
            resource=Resource({'service.name':'tulshe-control','service.version':'1','deployment.environment.name':'local' if os.getenv('TULSHE_PROFILE','cpu-dev')=='cpu-dev' else 'staging'})
            tracing=TracerProvider(resource=resource,shutdown_on_exit=False)
            encrypted_file=os.getenv('TULSHE_OTEL_ENCRYPTED_TRACE_FILE')
            if span_exporter is None and encrypted_file:
                from .encrypted_export import EncryptedSpanExporter
                span_exporter=EncryptedSpanExporter(encrypted_file)
            if span_exporter is None:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
                origin=private_collector(os.environ['TULSHE_OTEL_COLLECTOR_ORIGIN'])
                span_exporter=OTLPSpanExporter(endpoint=origin+'/v1/traces',timeout=3,certificate_file=os.getenv('TULSHE_OTEL_CA_FILE'),client_key_file=os.getenv('TULSHE_OTEL_CLIENT_KEY_FILE'),client_certificate_file=os.getenv('TULSHE_OTEL_CLIENT_CERT_FILE'))
                tracing.add_span_processor(BatchSpanProcessor(span_exporter,max_queue_size=512,max_export_batch_size=64,schedule_delay_millis=5000))
            else:tracing.add_span_processor(SimpleSpanProcessor(span_exporter))
            if metric_reader is None:
                if encrypted_file and not os.getenv('TULSHE_OTEL_COLLECTOR_ORIGIN'):
                    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
                    metric_reader=InMemoryMetricReader()
                else:
                    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
                    origin=private_collector(os.environ['TULSHE_OTEL_COLLECTOR_ORIGIN'])
                    exporter=OTLPMetricExporter(endpoint=origin+'/v1/metrics',timeout=3,certificate_file=os.getenv('TULSHE_OTEL_CA_FILE'),client_key_file=os.getenv('TULSHE_OTEL_CLIENT_KEY_FILE'),client_certificate_file=os.getenv('TULSHE_OTEL_CLIENT_CERT_FILE'))
                    metric_reader=PeriodicExportingMetricReader(exporter,export_interval_millis=30000,export_timeout_millis=3000)
            metering=MeterProvider(resource=resource,metric_readers=[metric_reader],shutdown_on_exit=False)
            self.tracer=tracing.get_tracer('tulshe.explicit');self.meter=metering.get_meter('tulshe.explicit');self.providers=[tracing,metering]
    def count(self,name,amount=1,attributes=None):
        if name not in COUNTERS or isinstance(amount,bool) or not isinstance(amount,(int,float)) or not math.isfinite(amount) or amount<0:raise ValueError('Unknown or invalid operational counter')
        clean=labels(attributes);key=(name,tuple(sorted(clean.items())))
        with self.lock:
            self.counters[key]=self.counters.get(key,0)+amount
            if self.meter and name not in self.instruments:self.instruments[name]=self.meter.create_counter(name,unit='1')
        if self.meter:self.instruments[name].add(amount,clean)
    def observe(self,name,value,attributes=None):
        if name not in HISTOGRAMS or isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:raise ValueError('Unknown or invalid operational observation')
        clean=labels(attributes);key=(name,tuple(sorted(clean.items())))
        with self.lock:
            current=self.histograms.setdefault(key,{'count':0,'sum':0.0,'buckets':[0]*len(BUCKETS)})
            current['count']+=1;current['sum']+=value
            for index,boundary in enumerate(BUCKETS):current['buckets'][index]+=int(value<=boundary)
            if self.meter and name not in self.instruments:self.instruments[name]=self.meter.create_histogram(name,unit='s' if name.endswith('_seconds') else '1')
        if self.meter:self.instruments[name].record(value,clean)
    @contextmanager
    def span(self,name,attributes=None):
        if name not in {'tulshe.http','tulshe.job','tulshe.stage','tulshe.ledger','tulshe.safety'}:raise ValueError('Span names must be bounded operational stages')
        if self.tracer:
            with self.tracer.start_as_current_span(name,attributes=labels(attributes),record_exception=False,set_status_on_exception=False) as span:yield span
        else:yield None
    def prometheus(self):
        def formatted(attributes):
            return '{'+','.join(f'{key}="{str(value).replace(chr(34),chr(39))}"' for key,value in sorted(attributes.items()))+'}' if attributes else ''
        lines=[]
        with self.lock:
            for (name,pairs),value in sorted(self.counters.items()):lines.append(name+'_total'+formatted(dict(pairs))+' '+str(value))
            for (name,pairs),value in sorted(self.histograms.items()):
                attributes=dict(pairs)
                for boundary,count in zip(BUCKETS,value['buckets']):lines.append(name+'_bucket'+formatted({**attributes,'le':str(boundary)})+' '+str(count))
                lines.extend([name+'_bucket'+formatted({**attributes,'le':'+Inf'})+' '+str(value['count']),name+'_sum'+formatted(attributes)+' '+str(value['sum']),name+'_count'+formatted(attributes)+' '+str(value['count'])])
        return '\n'.join(lines)+'\n'
    def close(self):
        for provider in self.providers:provider.shutdown()

_GLOBAL=None;_LOCK=threading.Lock()
def telemetry():
    global _GLOBAL
    with _LOCK:
        if _GLOBAL is None:_GLOBAL=Telemetry(enabled=os.getenv('TULSHE_OTEL_ENABLED')=='1')
        return _GLOBAL

def job_labels(job):
    q=job['payload'];return labels({'mode':q.get('mode'),'engine':q.get('route'),'profile':q.get('environment_profile')})
def job_started(job):
    attributes=job_labels(job)
    created=job.get('created_at')
    if created is not None:
        from datetime import datetime,timezone
        telemetry().observe('tulshe_job_queue_seconds',max(0,(datetime.now(timezone.utc)-created).total_seconds()),attributes)
    telemetry().count('tulshe_jobs',attributes={**attributes,'status':'processing'})
    return {'started':time.monotonic(),'first_token':None,'previous_token':None,'attributes':attributes}
def token_observed(timing):
    stamp=time.monotonic();meter=telemetry();attributes=timing['attributes']
    if timing['first_token'] is None:
        timing['first_token']=stamp;meter.observe('tulshe_text_ttft_seconds',stamp-timing['started'],attributes)
    if timing['previous_token'] is not None:meter.observe('tulshe_stream_chunk_interval_seconds',stamp-timing['previous_token'],attributes)
    timing['previous_token']=stamp;meter.count('tulshe_stream_chunks',attributes=attributes)
def job_finished(timing,state,*,charged_credits=0,gpu_seconds=None,usage=None):
    meter=telemetry();attributes={**timing['attributes'],'status':state}
    meter.count('tulshe_jobs',attributes=attributes);meter.observe('tulshe_job_duration_seconds',time.monotonic()-timing['started'],attributes)
    meter.observe('tulshe_output_credit_units',charged_credits,attributes)
    if gpu_seconds is not None:meter.observe('tulshe_gpu_seconds',gpu_seconds,attributes)
    for source,target in [('input_tokens','tulshe_input_tokens'),('output_tokens','tulshe_output_tokens'),('cached_tokens','tulshe_cached_tokens')]:
        value=(usage or {}).get(source) if (usage or {}).get('authoritative') is True else None
        if isinstance(value,int) and not isinstance(value,bool) and value>=0:meter.count(target,value,attributes)

class TelemetryMiddleware:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        started=time.monotonic();status=500;meter=telemetry()
        async def observed(message):
            nonlocal status
            if message['type']=='http.response.start':status=message['status']
            await send(message)
        with meter.span('tulshe.http',{'method':scope['method']}) as span:
            try:await self.app(scope,receive,observed)
            finally:
                route=getattr(scope.get('route'),'path','unmatched')
                attributes={'method':scope['method'],'route':route,'status_class':str(status//100)+'xx'}
                meter.count('tulshe_api_requests',attributes=attributes);meter.observe('tulshe_api_duration_seconds',time.monotonic()-started,attributes)
                if span:span.set_attributes(labels(attributes))
