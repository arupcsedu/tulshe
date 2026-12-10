#define _GNU_SOURCE
#include "collector.h"
#include "build_pins.h"
#include <cupti_driver_cbid.h>
#include <cupti_runtime_cbid.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define POOL_COUNT 8u
#define BUFFER_BYTES (1024u * 1024u)
#define MAX_KERNELS 4096u
#define MAX_LAUNCHES 2048u
#define MAX_NODES 256u
#define MAX_GRAPHS 64u
#define MAX_STREAMS 64u
#define MAX_DROPS 256u
#define MAX_ERRORS 64u
#define MAX_API_RESULTS 8192u

typedef struct { uint64_t start,end,node; int64_t grid; uint32_t device,context,stream,correlation,graph; } Kernel;
typedef struct { int graph_kind,captured,result; uint32_t correlation,context,stream,graph,executable,nodes,runtime_correlation,driver_correlation,runtime_cbid,driver_cbid; uint64_t runtime_entry,runtime_exit,driver_exit; } Launch;
typedef struct { uint32_t graph; uint64_t node,original; int type,cloned; } Node;
typedef struct { CUgraphExec executable; uint32_t graph,id,nodes; } Graph;
typedef struct { CUstream stream; int active; } Stream;
typedef struct { uint64_t value; int status; } Drop;
typedef struct { unsigned drop_read; uint64_t valid; } Completion;
typedef struct {const char *operation; int status;} ApiResult;
typedef struct {int active,family,driver_capture_seen;uint32_t cbid,correlation,driver_index;uint64_t entry;} RuntimeFrame;
static _Thread_local RuntimeFrame runtime_frame;
static void runtime_callback(CUpti_CallbackId,const CUpti_CallbackData*,uint64_t);
static struct {
 pthread_mutex_t mutex;
 const char *mode; unsigned expected,counter,cupti_version;
 CUpti_SubscriberHandle subscriber; int subscribed,exclusive,started,finishing,finished,synchronized;
 int deny_buffers,conflict_status,driver,major,minor,write_error,flush_confirmed,cancelled;
 unsigned final_drop_reads[3];
 unsigned pre_flush_kernels,pre_flush_returned,post_normal_kernels,post_normal_returned;
 char uuid[64];
 uint64_t start,first_cuda,final_sync,finish,mono_start,mono_finish,dropped;
 unsigned requests,handed,returned,denied,outstanding,callbacks,invalid,zero_timestamps,parser_errors,unknown_kinds;
 unsigned kernel_count,launch_count,node_count,graph_count,stream_count,drop_count,error_count,late_launches,unsupported,api_count;
 void *pool[POOL_COUNT]; unsigned busy[POOL_COUNT];
 Kernel kernels[MAX_KERNELS]; Launch launches[MAX_LAUNCHES]; Node nodes[MAX_NODES];
 Graph graphs[MAX_GRAPHS]; Stream streams[MAX_STREAMS]; Drop drops[MAX_DROPS]; Completion completions[MAX_DROPS]; const char *errors[MAX_ERRORS];ApiResult api[MAX_API_RESULTS];
 int complete,passed,runtime_version,context_released; uint64_t union_ns,callback_sequence; unsigned runtime_entries,runtime_exits;
 unsigned instantiate_calls; unsigned long long instantiate_flags; int instantiate_result;
} state = {.mutex=PTHREAD_MUTEX_INITIALIZER};

static uint64_t monotonic_ns(void) { struct timespec t; if(clock_gettime(CLOCK_MONOTONIC,&t)) return 0; return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec; }
static void error_locked(const char *code) {
 state.complete=state.passed=0;
 for(unsigned i=0;i<state.error_count;i++) if(!strcmp(state.errors[i],code)) return;
 if(state.error_count<MAX_ERRORS) state.errors[state.error_count++]=code;
 else state.unsupported++;
}
void capture_error(const char *code) { pthread_mutex_lock(&state.mutex);if(!strcmp(code,"CALIBRATION_INTERRUPTED"))state.cancelled=1;error_locked(code);pthread_mutex_unlock(&state.mutex); }
static void api_locked(const char *operation,CUptiResult r){if(state.api_count<MAX_API_RESULTS)state.api[state.api_count++]=(ApiResult){operation,(int)r};else error_locked("API_RESULT_LEDGER_OVERFLOW");}
static int ok(CUptiResult r,const char *code) {pthread_mutex_lock(&state.mutex);api_locked(code,r);if(r!=CUPTI_SUCCESS)error_locked(code);pthread_mutex_unlock(&state.mutex);return r==CUPTI_SUCCESS;}
static uint64_t timestamp(void) { uint64_t result=0; if(!ok(cuptiGetTimestamp(&result),"TIMESTAMP_ERROR")) return 0; return result; }
void capture_cuda_error(const char *operation,int status) { (void)operation; if(status) capture_error("CUDA_API_ERROR"); }
void capture_hardware(const char *uuid,int driver,int major,int minor) { snprintf(state.uuid,sizeof(state.uuid),"%s",uuid); state.driver=driver; state.major=major; state.minor=minor; }
void capture_counter(unsigned value) { state.counter=value; }
void capture_first_cuda(void) { state.first_cuda=timestamp(); }
void capture_final_sync(int confirmed) { state.synchronized=confirmed; state.final_sync=timestamp(); if(!confirmed) capture_error("CUDA_SYNC_UNCONFIRMED"); }

static unsigned drop_read(void) {
 size_t value=0; CUptiResult r=cuptiActivityGetNumDroppedRecords(NULL,0,&value);
 pthread_mutex_lock(&state.mutex);
 unsigned ordinal=state.drop_count;
 if(state.drop_count<MAX_DROPS) state.drops[state.drop_count++]=(Drop){(uint64_t)value,(int)r};
 else error_locked("DROP_LEDGER_OVERFLOW");
 if(r!=CUPTI_SUCCESS) error_locked("DROP_QUERY_ERROR");
 if(UINT64_MAX-state.dropped<(uint64_t)value) error_locked("DROP_SUM_OVERFLOW"); else state.dropped+=(uint64_t)value;
 pthread_mutex_unlock(&state.mutex);return ordinal;
}
static void CUPTIAPI request_buffer(uint8_t **buffer,size_t *size,size_t *maximum) {
 *buffer=NULL; *size=0; *maximum=0;
 pthread_mutex_lock(&state.mutex); state.requests++;
 if(state.deny_buffers) { state.denied++; error_locked("INTENTIONAL_BUFFER_DENIAL"); }
 else {
  unsigned i; for(i=0;i<POOL_COUNT;i++) if(!state.busy[i]) break;
  if(i==POOL_COUNT) {state.denied++; error_locked("HOST_POOL_EXHAUSTED");}
  else {state.busy[i]=1; state.handed++; state.outstanding++; *buffer=state.pool[i]; *size=BUFFER_BYTES;}
 }
 pthread_mutex_unlock(&state.mutex);
}
static void CUPTIAPI complete_buffer(CUcontext context,uint32_t stream,uint8_t *buffer,size_t size,size_t valid) {
 if(context||stream)capture_error("UNEXPECTED_NON_GLOBAL_BUFFER");
 pthread_mutex_lock(&state.mutex); state.callbacks++; pthread_mutex_unlock(&state.mutex);
 if(valid>size||size!=BUFFER_BYTES) capture_error("BUFFER_BOUNDS_ERROR");
 else {
  CUpti_Activity *record=NULL; CUptiResult status;
  while((status=cuptiActivityGetNextRecord(buffer,valid,&record))==CUPTI_SUCCESS) {
   pthread_mutex_lock(&state.mutex);
   if(record->kind==CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL) {
    const CUpti_ActivityKernel9 *k=(const CUpti_ActivityKernel9*)record;
    if(state.kernel_count>=MAX_KERNELS) error_locked("KERNEL_LEDGER_OVERFLOW");
    else state.kernels[state.kernel_count++]=(Kernel){k->start,k->end,k->graphNodeId,k->gridId,k->deviceId,k->contextId,k->streamId,k->correlationId,k->graphId};
    if(!k->start||!k->end) {state.zero_timestamps++; error_locked("ZERO_KERNEL_TIMESTAMP");}
    if(k->end<k->start) error_locked("REVERSED_KERNEL_INTERVAL");
   } else if(record->kind!=CUPTI_ACTIVITY_KIND_DRIVER&&record->kind!=CUPTI_ACTIVITY_KIND_RUNTIME&&
             record->kind!=CUPTI_ACTIVITY_KIND_CONTEXT&&record->kind!=CUPTI_ACTIVITY_KIND_DEVICE&&
             record->kind!=CUPTI_ACTIVITY_KIND_DEVICE_ATTRIBUTE&&record->kind!=CUPTI_ACTIVITY_KIND_OVERHEAD) {
    state.unknown_kinds++; error_locked("UNEXPECTED_ACTIVITY_KIND");
   }
   pthread_mutex_unlock(&state.mutex);
  }
  if(status!=CUPTI_ERROR_MAX_LIMIT_REACHED) {pthread_mutex_lock(&state.mutex);state.parser_errors++;if(status==CUPTI_ERROR_INVALID_KIND)state.invalid++;error_locked("ACTIVITY_PARSE_ERROR");pthread_mutex_unlock(&state.mutex);}
 }
 unsigned drop_ordinal=drop_read();
 pthread_mutex_lock(&state.mutex);
 unsigned i;for(i=0;i<POOL_COUNT;i++)if(state.pool[i]==buffer)break;
 if(i==POOL_COUNT||!state.busy[i]||!state.outstanding) error_locked("UNOWNED_OR_DUPLICATE_BUFFER_RETURN");
 else {state.busy[i]=0;if(state.returned<MAX_DROPS)state.completions[state.returned]=(Completion){drop_ordinal,valid};else error_locked("COMPLETION_LEDGER_OVERFLOW");state.returned++;state.outstanding--;}
 pthread_mutex_unlock(&state.mutex);
}
static int active_stream(CUstream stream) {for(unsigned i=0;i<state.stream_count;i++)if(state.streams[i].stream==stream)return state.streams[i].active;return 0;}
static void set_stream(CUstream stream,int active) {
 unsigned i;for(i=0;i<state.stream_count;i++)if(state.streams[i].stream==stream)break;
 if(i==state.stream_count) {if(i==MAX_STREAMS){error_locked("STREAM_LEDGER_OVERFLOW");return;}state.stream_count++;state.streams[i].stream=stream;}
 if(state.streams[i].active==active) error_locked("CAPTURE_STATE_SEQUENCE");
 state.streams[i].active=active;
}
static void CUPTIAPI callback(void *userdata,CUpti_CallbackDomain domain,CUpti_CallbackId cbid,const void *data) {
 (void)userdata;pthread_mutex_lock(&state.mutex);uint64_t sequence=++state.callback_sequence;pthread_mutex_unlock(&state.mutex);
 if(domain==CUPTI_CB_DOMAIN_RUNTIME_API){runtime_callback(cbid,(const CUpti_CallbackData*)data,sequence);return;}
 if(domain==CUPTI_CB_DOMAIN_RESOURCE) {
  if(cbid!=CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED&&cbid!=CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED)return;
  const CUpti_ResourceData *resource=(const CUpti_ResourceData*)data;
  const CUpti_GraphData *g=(const CUpti_GraphData*)resource->resourceDescriptor;
  if(!g){capture_error("GRAPH_RESOURCE_DATA_MISSING");return;}
  uint32_t graph=0;uint64_t node=0,original=0;
  if(!ok(cuptiGetGraphId(g->graph,&graph),"GRAPH_ID_ERROR")||!ok(cuptiGetGraphNodeId(g->node,&node),"GRAPH_NODE_ID_ERROR"))return;
  if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED&&g->originalNode&&!ok(cuptiGetGraphNodeId(g->originalNode,&original),"GRAPH_ORIGINAL_NODE_ID_ERROR"))return;
  pthread_mutex_lock(&state.mutex);
  if(state.node_count<MAX_NODES)state.nodes[state.node_count++]=(Node){graph,node,original,(int)g->nodeType,cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED};else error_locked("GRAPH_NODE_LEDGER_OVERFLOW");
  pthread_mutex_unlock(&state.mutex);return;
 }
 if(domain!=CUPTI_CB_DOMAIN_DRIVER_API)return;
 const CUpti_CallbackData *d=(const CUpti_CallbackData*)data;
 if(d->callbackSite!=CUPTI_API_EXIT)return;
 int result=d->functionReturnValue?(int)*(const CUresult*)d->functionReturnValue:-1;
 CUstream callback_stream=NULL;uint32_t callback_stream_id=0;
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch){
  if(!d->functionParams){capture_error("LAUNCH_PARAMS_MISSING");return;}
  callback_stream=cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch?((const cuGraphLaunch_params*)d->functionParams)->hStream:((const cuLaunchKernel_params*)d->functionParams)->hStream;
  ok(cuptiGetStreamIdEx(d->context,callback_stream,0,&callback_stream_id),"STREAM_ID_ERROR");
 }
 pthread_mutex_lock(&state.mutex);
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_v2) {if(!result){if(runtime_frame.active&&runtime_frame.family==3)runtime_frame.driver_capture_seen++;else set_stream(((const cuStreamBeginCapture_v2_params*)d->functionParams)->hStream,1);}}
 else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamEndCapture) {if(!result){if(runtime_frame.active&&runtime_frame.family==4)runtime_frame.driver_capture_seen++;else set_stream(((const cuStreamEndCapture_params*)d->functionParams)->hStream,0);}}
 else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch) {
  Launch launch={0}; CUstream stream=callback_stream;launch.nodes=1;
  launch.graph_kind=cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch;launch.correlation=d->correlationId;launch.context=d->contextUid;launch.result=result;
  if(launch.graph_kind) {
   const cuGraphLaunch_params *p=(const cuGraphLaunch_params*)d->functionParams;stream=p->hStream;
   unsigned i;for(i=0;i<state.graph_count;i++)if(state.graphs[i].executable==p->hGraph)break;
   if(i==state.graph_count)error_locked("UNKNOWN_GRAPH_EXECUTABLE");
   else {launch.graph=state.graphs[i].graph;launch.executable=state.graphs[i].id;launch.nodes=state.graphs[i].nodes;}
  } else stream=((const cuLaunchKernel_params*)d->functionParams)->hStream;
  launch.stream=callback_stream_id;launch.captured=active_stream(stream);
  if(state.finishing){state.late_launches++;error_locked("LATE_CUDA_LAUNCH");}
  if(result)error_locked("LAUNCH_API_FAILED");
  launch.driver_correlation=d->correlationId;launch.driver_cbid=cbid;launch.driver_exit=sequence;
  if(state.launch_count<MAX_LAUNCHES){unsigned position=state.launch_count;state.launches[state.launch_count++]=launch;if(runtime_frame.active&&runtime_frame.family==(launch.graph_kind?2:1)){if(runtime_frame.driver_index!=UINT32_MAX)error_locked("MULTIPLE_DRIVER_ALIASES");runtime_frame.driver_index=position;}}else error_locked("LAUNCH_LEDGER_OVERFLOW");
 } else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel_ptsz||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch_ptsz||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx||cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx_ptsz||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchCooperativeKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchCooperativeKernel_ptsz||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchCooperativeKernelMultiDevice||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphExecUpdate||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphExecUpdate_v2||cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCaptureToGraph||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCaptureToGraph_ptsz||cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_ptsz||cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_v2_ptsz||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamEndCapture_ptsz) {state.unsupported++;error_locked("UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE");}
 if(d->functionName) {
  const char *name=d->functionName;
  if(!strncmp(name,"cuLaunch",8)&&cbid!=CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel){state.unsupported++;error_locked("UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE");}
  if(!strncmp(name,"cuGraph",7)&&cbid!=CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch&&
     strcmp(name,"cuGraphCreate")&&strcmp(name,"cuGraphAddKernelNode")&&strcmp(name,"cuGraphInstantiateWithFlags")&&
     strcmp(name,"cuGraphDestroy")&&strcmp(name,"cuGraphExecDestroy")&&strcmp(name,"cuGraphGetNodes")&&strcmp(name,"cuGraphNodeGetType")) {
   state.unsupported++;error_locked("UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE");
  }
  if(cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags){const cuGraphInstantiateWithFlags_params*p=(const cuGraphInstantiateWithFlags_params*)d->functionParams;state.instantiate_calls++;state.instantiate_flags=p->flags;state.instantiate_result=result;if(p->flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH||result){state.unsupported++;error_locked("UNSUPPORTED_GRAPH_INSTANTIATION_FLAGS");}}
 }
 pthread_mutex_unlock(&state.mutex);
}
void capture_graph(CUgraph graph,CUgraphExec executable,unsigned nodes) {
 uint32_t graph_id=0,exec_id=0;
 if(!ok(cuptiGetGraphId(graph,&graph_id),"GRAPH_ID_ERROR")||!ok(cuptiGetGraphExecId(executable,&exec_id),"GRAPH_EXEC_ID_ERROR"))return;
 pthread_mutex_lock(&state.mutex);
 if(state.graph_count<MAX_GRAPHS)state.graphs[state.graph_count++]=(Graph){executable,graph_id,exec_id,nodes};else error_locked("GRAPH_LEDGER_OVERFLOW");
 pthread_mutex_unlock(&state.mutex);
}

void capture_runtime_version(int version){state.runtime_version=version;}
void capture_context_released(int released){state.context_released=released;if(!released)capture_error("RUNTIME_CONTEXT_RELEASE_UNCONFIRMED");}
static void runtime_callback(CUpti_CallbackId cbid,const CUpti_CallbackData*d,uint64_t sequence){
 int family=0;CUstream stream=NULL;
 if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernel_v7000){family=1;stream=(CUstream)((const cudaLaunchKernel_v7000_params*)d->functionParams)->stream;}
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaGraphLaunch_v10000){family=2;stream=(CUstream)((const cudaGraphLaunch_v10000_params*)d->functionParams)->stream;}
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaStreamBeginCapture_v10000){family=3;stream=(CUstream)((const cudaStreamBeginCapture_v10000_params*)d->functionParams)->stream;}
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaStreamEndCapture_v10000){family=4;stream=(CUstream)((const cudaStreamEndCapture_v10000_params*)d->functionParams)->stream;}
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaGraphInstantiateWithFlags_v11040)family=5;
 if(!family){if(d->functionName&&(!strncmp(d->functionName,"cudaLaunch",10)||(!strncmp(d->functionName,"cudaGraph",9)&&strcmp(d->functionName,"cudaGraphGetNodes")&&strcmp(d->functionName,"cudaGraphNodeGetType")&&strcmp(d->functionName,"cudaGraphDestroy")&&strcmp(d->functionName,"cudaGraphExecDestroy"))))capture_error("UNSUPPORTED_RUNTIME_LAUNCH_OR_GRAPH_MODE");return;}
 if(d->callbackSite==CUPTI_API_ENTER){
  if(runtime_frame.active){capture_error("NESTED_RUNTIME_TRACKED_API");return;}
  runtime_frame=(RuntimeFrame){1,family,0,cbid,d->correlationId,UINT32_MAX,sequence};
  pthread_mutex_lock(&state.mutex);state.runtime_entries++;pthread_mutex_unlock(&state.mutex);return;
 }
 if(!runtime_frame.active||runtime_frame.cbid!=cbid||runtime_frame.correlation!=d->correlationId){capture_error("RUNTIME_CALLBACK_SEQUENCE");return;}
 RuntimeFrame frame=runtime_frame;runtime_frame.active=0;
 int result=d->functionReturnValue?(int)*(const cudaError_t*)d->functionReturnValue:-1;
 pthread_mutex_lock(&state.mutex);state.runtime_exits++;if(result)error_locked("RUNTIME_API_FAILED");pthread_mutex_unlock(&state.mutex);
 if(family==3||family==4){pthread_mutex_lock(&state.mutex);if(frame.driver_capture_seen>1)error_locked("MULTIPLE_DRIVER_CAPTURE_ALIASES");if(!result)set_stream(stream,family==3);pthread_mutex_unlock(&state.mutex);return;}
 if(family==5){
  const cudaGraphInstantiateWithFlags_v11040_params*p=(const cudaGraphInstantiateWithFlags_v11040_params*)d->functionParams;
  if(result||p->flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH||!p->pGraphExec||!*p->pGraphExec){capture_error("RUNTIME_GRAPH_INSTANTIATION_FAILED");return;}
  uint32_t graph=0;if(!ok(cuptiGetGraphId((CUgraph)p->graph,&graph),"GRAPH_ID_ERROR"))return;
  pthread_mutex_lock(&state.mutex);unsigned nodes=0;
  for(unsigned n=0;n<state.node_count;n++)if(state.nodes[n].graph==graph&&!state.nodes[n].cloned&&!state.nodes[n].original&&state.nodes[n].type==CU_GRAPH_NODE_TYPE_KERNEL)nodes++;
  if(nodes!=3)error_locked("RUNTIME_CONTROL_GRAPH_NODE_COUNT");
  if(!state.instantiate_calls){state.instantiate_calls=1;state.instantiate_flags=p->flags;state.instantiate_result=result;}
  else if(state.instantiate_calls!=1||state.instantiate_flags!=p->flags||state.instantiate_result!=result)error_locked("RUNTIME_DRIVER_INSTANTIATION_MISMATCH");
  pthread_mutex_unlock(&state.mutex);capture_graph((CUgraph)p->graph,(CUgraphExec)*p->pGraphExec,nodes);return;
 }
 uint32_t stream_id=0,context_id=d->contextUid;
 if(!ok(cuptiGetStreamIdEx(d->context,stream,0,&stream_id),"RUNTIME_STREAM_ID_ERROR"))return;
 if(!context_id&&d->context&&!ok(cuptiGetContextId(d->context,&context_id),"RUNTIME_CONTEXT_ID_ERROR"))return;
 if(!context_id){capture_error("RUNTIME_CONTEXT_UNAVAILABLE");return;}
 pthread_mutex_lock(&state.mutex);
 Launch*l=NULL;
 if(frame.driver_index!=UINT32_MAX){
  if(frame.driver_index>=state.launch_count)error_locked("RUNTIME_DRIVER_INDEX");
  else{l=&state.launches[frame.driver_index];if(l->runtime_correlation||l->context!=context_id||l->stream!=stream_id||l->graph_kind!=(family==2)||l->result!=result)error_locked("RUNTIME_DRIVER_LAUNCH_MISMATCH");}
 }else if(state.launch_count<MAX_LAUNCHES){
  l=&state.launches[state.launch_count++];memset(l,0,sizeof(*l));l->graph_kind=family==2;l->correlation=d->correlationId;l->context=context_id;l->stream=stream_id;l->captured=active_stream(stream);l->result=result;l->nodes=1;
  if(family==2){const cudaGraphLaunch_v10000_params*p=(const cudaGraphLaunch_v10000_params*)d->functionParams;unsigned n;for(n=0;n<state.graph_count;n++)if(state.graphs[n].executable==(CUgraphExec)p->graphExec)break;if(n==state.graph_count)error_locked("UNKNOWN_RUNTIME_GRAPH_EXECUTABLE");else{l->graph=state.graphs[n].graph;l->executable=state.graphs[n].id;l->nodes=state.graphs[n].nodes;}}
 }else error_locked("LAUNCH_LEDGER_OVERFLOW");
 if(l){l->runtime_correlation=d->correlationId;l->runtime_cbid=cbid;l->runtime_entry=frame.entry;l->runtime_exit=sequence;if(state.finishing){state.late_launches++;error_locked("LATE_RUNTIME_LAUNCH");}}
 pthread_mutex_unlock(&state.mutex);
}

int capture_start(const char *mode,unsigned expected,int deny_buffers) {
 if(state.started||state.subscribed)return 0;
 state.mode=mode;state.expected=expected;state.deny_buffers=deny_buffers;state.conflict_status=-1;state.mono_start=monotonic_ns();
 CUptiResult r=cuptiSubscribe(&state.subscriber,callback,NULL);
 pthread_mutex_lock(&state.mutex);api_locked("SUBSCRIBE_FAILED",r);pthread_mutex_unlock(&state.mutex);
 if(r!=CUPTI_SUCCESS){capture_error("SUBSCRIBE_FAILED");return 0;}state.subscribed=state.exclusive=1;
 if(!ok(cuptiGetVersion(&state.cupti_version),"CUPTI_VERSION_ERROR")||state.cupti_version!=CUPTI_API_VERSION){capture_error("CUPTI_VERSION_MISMATCH");return 0;}
 for(unsigned i=0;i<POOL_COUNT;i++)if(posix_memalign(&state.pool[i],64,BUFFER_BYTES)){capture_error("HOST_POOL_ALLOCATION_FAILED");return 0;}
 if(!ok(cuptiActivityRegisterCallbacks(request_buffer,complete_buffer),"REGISTER_CALLBACKS_FAILED"))return 0;
 if(!ok(cuptiEnableDomain(1,state.subscriber,CUPTI_CB_DOMAIN_DRIVER_API),"ENABLE_DRIVER_CALLBACKS_FAILED")||
    !ok(cuptiEnableDomain(1,state.subscriber,CUPTI_CB_DOMAIN_RESOURCE),"ENABLE_RESOURCE_CALLBACKS_FAILED")||!ok(cuptiEnableDomain(1,state.subscriber,CUPTI_CB_DOMAIN_RUNTIME_API),"ENABLE_RUNTIME_CALLBACKS_FAILED"))return 0;
 size_t attr=1024u*1024u,attr_bytes=sizeof(attr);
 if(!ok(cuptiActivitySetAttribute(CUPTI_ACTIVITY_ATTR_DEVICE_BUFFER_SIZE,&attr_bytes,&attr),"SET_DEVICE_BUFFER_FAILED"))return 0;
 attr=16;
 attr_bytes=sizeof(attr);if(!ok(cuptiActivitySetAttribute(CUPTI_ACTIVITY_ATTR_DEVICE_BUFFER_POOL_LIMIT,&attr_bytes,&attr),"SET_DEVICE_POOL_LIMIT_FAILED"))return 0;
 if(!ok(cuptiActivityEnable(CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL),"ENABLE_KERNEL_FAILED")||
    !ok(cuptiActivityEnable(CUPTI_ACTIVITY_KIND_DRIVER),"ENABLE_DRIVER_ACTIVITY_FAILED")||!ok(cuptiActivityEnable(CUPTI_ACTIVITY_KIND_RUNTIME),"ENABLE_RUNTIME_ACTIVITY_FAILED"))return 0;
 state.start=timestamp();state.started=state.start!=0;return state.started;
}
int capture_conflict_probe(void) {
 CUpti_SubscriberHandle second;CUptiResult r=cuptiSubscribe(&second,callback,NULL);state.conflict_status=(int)r;
 if(r==CUPTI_SUCCESS){capture_error("SECOND_SUBSCRIBER_ACCEPTED");cuptiUnsubscribe(second);return 0;}
 if(r!=CUPTI_ERROR_MULTIPLE_SUBSCRIBERS_NOT_SUPPORTED){capture_error("UNEXPECTED_CONFLICT_STATUS");return 0;}
 return 1;
}
static int compare_kernel(const void *a,const void *b) {const Kernel *x=a,*y=b;return x->start<y->start?-1:x->start>y->start?1:0;}
static int graph_node_known(const Kernel *k,const Launch *l) {
 if(!k->node||!k->graph)return 0;
 for(unsigned i=0;i<state.node_count;i++){
  const Node *n=&state.nodes[i];
  if(n->node!=k->node||n->graph!=k->graph||n->type!=CU_GRAPH_NODE_TYPE_KERNEL)continue;
  if(n->graph==l->graph&&!n->cloned&&!n->original)return 1;
  if(n->cloned&&n->original)for(unsigned j=0;j<state.node_count;j++){
   const Node *original=&state.nodes[j];
   if(!original->cloned&&!original->original&&original->node==n->original&&original->graph==l->graph&&original->type==CU_GRAPH_NODE_TYPE_KERNEL)return 1;
  }
 }
 return 0;
}
static int joined(const Kernel *k,const Launch *l) {
 if(l->captured||l->result||(l->correlation!=k->correlation&&l->runtime_correlation!=k->correlation)||l->context!=k->context)return 0;
 return l->graph_kind?graph_node_known(k,l):l->stream==k->stream&&!k->graph&&!k->node;
}
int capture_finish(void) {
 pthread_mutex_lock(&state.mutex);
 if(state.finished){error_locked("DUPLICATE_FINALIZE");pthread_mutex_unlock(&state.mutex);return 0;}
 state.finishing=1;state.pre_flush_kernels=state.kernel_count;state.pre_flush_returned=state.returned;
 pthread_mutex_unlock(&state.mutex);
 if(state.started){
  int normal=ok(cuptiActivityFlushAll(0),"NORMAL_FLUSH_FAILED");state.final_drop_reads[0]=drop_read();
  pthread_mutex_lock(&state.mutex);state.post_normal_kernels=state.kernel_count;state.post_normal_returned=state.returned;pthread_mutex_unlock(&state.mutex);
  int forced=ok(cuptiActivityFlushAll(CUPTI_ACTIVITY_FLAG_FLUSH_FORCED),"FORCED_FLUSH_FAILED");state.final_drop_reads[1]=drop_read();
  ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL),"DISABLE_KERNEL_FAILED");
  ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_DRIVER),"DISABLE_DRIVER_FAILED");
  ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_RUNTIME),"DISABLE_RUNTIME_FAILED");
  int terminal=ok(cuptiActivityFlushAll(CUPTI_ACTIVITY_FLAG_FLUSH_FORCED),"TERMINAL_FLUSH_FAILED");state.final_drop_reads[2]=drop_read();state.flush_confirmed=normal&&forced&&terminal;
  ok(cuptiEnableDomain(0,state.subscriber,CUPTI_CB_DOMAIN_DRIVER_API),"DISABLE_DRIVER_CALLBACKS_FAILED");
  ok(cuptiEnableDomain(0,state.subscriber,CUPTI_CB_DOMAIN_RESOURCE),"DISABLE_RESOURCE_CALLBACKS_FAILED");
  ok(cuptiEnableDomain(0,state.subscriber,CUPTI_CB_DOMAIN_RUNTIME_API),"DISABLE_RUNTIME_CALLBACKS_FAILED");
 }
 state.finish=state.subscribed?timestamp():0;state.mono_finish=monotonic_ns();
 if(state.subscribed&&ok(cuptiUnsubscribe(state.subscriber),"UNSUBSCRIBE_FAILED"))state.subscribed=0;
 pthread_mutex_lock(&state.mutex);
 if(state.outstanding)error_locked("OUTSTANDING_ACTIVITY_BUFFERS");
 if(state.dropped&&!state.deny_buffers)error_locked("ACTIVITY_RECORDS_DROPPED");
 if(!state.synchronized&&strcmp(state.mode,"subscriber_conflict"))error_locked("CUDA_SYNC_UNCONFIRMED");
 if(state.first_cuda&&state.first_cuda<state.start)error_locked("COLLECTOR_STARTED_LATE");
 if(state.mono_finish<state.mono_start||state.mono_finish-state.mono_start>180000000000ull)error_locked("COLLECTOR_DEADLINE_EXCEEDED");
 if(state.kernel_count!=state.expected&&!state.deny_buffers&&strcmp(state.mode,"subscriber_conflict"))error_locked("KERNEL_COUNT_MISMATCH");
 if(state.counter!=state.expected&&strcmp(state.mode,"subscriber_conflict"))error_locked("DEVICE_COUNTER_MISMATCH");
 if(!strcmp(state.mode,"tail")&&(state.pre_flush_kernels||state.pre_flush_returned||state.post_normal_kernels!=1||!state.post_normal_returned))error_locked("TAIL_FLUSH_NOT_DEMONSTRATED");
 uint64_t left=0,right=0,total=0;
 qsort(state.kernels,state.kernel_count,sizeof(Kernel),compare_kernel);
 for(unsigned i=0;i<state.kernel_count;i++) {
  Kernel *k=&state.kernels[i];
  if(k->device!=0||!k->context||!k->correlation||!k->start||k->end<=k->start||k->start<state.first_cuda||k->end>state.final_sync)error_locked("KERNEL_IDENTITY_OR_WINDOW_ERROR");
  unsigned matches=0;
  for(unsigned j=0;j<state.launch_count;j++)if(joined(k,&state.launches[j]))matches++;
  if(matches!=1)error_locked("KERNEL_LAUNCH_JOIN_ERROR");
  if(!i){left=k->start;right=k->end;}
  else if(k->start<=right){if(k->end>right)right=k->end;}
  else {if(UINT64_MAX-total<right-left)error_locked("UNION_OVERFLOW");else total+=right-left;left=k->start;right=k->end;}
 }
 unsigned captured_calls=0,executed_budget=0,graph_calls=0;
 for(unsigned i=0;i<state.launch_count;i++){
  Launch*l=&state.launches[i];
  if(l->captured){captured_calls++;if(l->graph_kind||l->result)error_locked("INVALID_CAPTURED_LAUNCH");continue;}
  if(l->graph_kind)graph_calls++;
  executed_budget+=l->nodes;unsigned matched=0;uint64_t nodes[3]={0};
  for(unsigned j=0;j<state.kernel_count;j++)if(joined(&state.kernels[j],l)){
   if(l->graph_kind){if(matched<3)nodes[matched]=state.kernels[j].node;else error_locked("GRAPH_REPLAY_NODE_COUNT");}
   matched++;
  }
  if(!state.deny_buffers&&matched!=l->nodes)error_locked("LAUNCH_EXECUTION_COUNT_MISMATCH");
  if(l->graph_kind&&!state.deny_buffers&&(matched!=3||nodes[0]==nodes[1]||nodes[0]==nodes[2]||nodes[1]==nodes[2]))error_locked("GRAPH_REPLAY_NODE_MULTIPLICITY");
 }
 if(strcmp(state.mode,"subscriber_conflict")&&executed_budget!=state.expected)error_locked("LAUNCH_BUDGET_MISMATCH");
 if((!strcmp(state.mode,"captured_graph")&&captured_calls!=3)||(strcmp(state.mode,"captured_graph")&&captured_calls))error_locked("CAPTURED_API_COUNT_MISMATCH");
 if(((!strcmp(state.mode,"captured_graph")||!strcmp(state.mode,"explicit_graph"))&&graph_calls!=4)||
    (strcmp(state.mode,"captured_graph")&&strcmp(state.mode,"explicit_graph")&&graph_calls))error_locked("GRAPH_API_COUNT_MISMATCH");
 if(state.kernel_count){if(UINT64_MAX-total<right-left)error_locked("UNION_OVERFLOW");else total+=right-left;}state.union_ns=total;
 if(!strcmp(state.mode,"captured_graph")&&(state.instantiate_calls!=1||state.instantiate_flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH||state.instantiate_result))error_locked("AUTOFREE_INSTANTIATION_NOT_PROVED");
 if(!strcmp(state.mode,"eager")&&state.instantiate_calls)error_locked("UNEXPECTED_GRAPH_IN_EAGER_CONTROL");
 if(!state.runtime_entries||state.runtime_entries!=state.runtime_exits||runtime_frame.active||state.runtime_version!=12080||!state.context_released)error_locked("RUNTIME_CONTROL_PATH_UNPROVED");
 state.complete=strcmp(state.mode,"subscriber_conflict")&&state.started&&state.exclusive&&state.synchronized&&!state.error_count&&!state.dropped&&!state.outstanding&&state.kernel_count==state.expected;
 state.passed=state.complete;
 if(state.deny_buffers)state.passed=state.synchronized&&state.counter==state.expected&&state.denied>0&&state.dropped>0&&state.error_count==1&&!strcmp(state.errors[0],"INTENTIONAL_BUFFER_DENIAL")&&!state.outstanding;
 if(!strcmp(state.mode,"subscriber_conflict"))state.passed=state.conflict_status==CUPTI_ERROR_MULTIPLE_SUBSCRIBERS_NOT_SUPPORTED&&!state.kernel_count&&!state.counter&&!state.error_count&&!state.outstanding;
 state.finished=1;pthread_mutex_unlock(&state.mutex);return state.passed;
}
static void json_bool(FILE *f,int b){fputs(b?"true":"false",f);}
int capture_write(FILE *f) {
 if(!state.finished){capture_error("WRITE_BEFORE_FINALIZE");return 0;}
 fprintf(f,"{\"schema_version\":\"tulshe-cupti-runtime-control-v1\",\"mode\":\"%s\",\"build_id\":\"%s\",\"source_sha256\":\"%s\",\"sdk_verified_sha256\":\"%s\",\"crt_supplement_sha256\":\"%s\",\"runtime_image_digest\":\"sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6\",",state.mode,CAPTURE_BUILD_ID,CAPTURE_SOURCE_SHA256,CAPTURE_SDK_SHA256,CAPTURE_CRT_SHA256);
 fprintf(f,"\"sdk\":{\"cupti_package\":\"12.8.90\",\"runtime_package\":\"12.8.90\",\"header_api_version\":%u,\"loaded_api_version\":%u,\"cupti_record_text_sha256\":\"09e77d128dda359554c8763781f7bc28ceb8b171c988518a10735141b1006f2e\",\"runtime_record_text_sha256\":\"39ce4c2e0abd753a3ad9a4b74532107341f968fb0bb7d52637a2223e29250e64\"},",CUPTI_API_VERSION,state.cupti_version);
 fprintf(f,"\"runtime_api\":{\"version\":%d,\"entry_callbacks\":%u,\"exit_callbacks\":%u,\"context_reset_confirmed\":%s},",state.runtime_version,state.runtime_entries,state.runtime_exits,state.context_released?"true":"false");
 fprintf(f,"\"graph_instantiation\":{\"calls\":%u,\"flags\":%llu,\"result\":%d},",state.instantiate_calls,state.instantiate_flags,state.instantiate_result);
 fprintf(f,"\"hardware\":{\"gpu_uuid\":\"%s\",\"physical_device\":4,\"logical_device\":0,\"device_observed\":%s,\"driver_version\":%d,\"compute_major\":%d,\"compute_minor\":%d},\"process_id\":%ld,",state.uuid,state.driver>0?"true":"false",state.driver,state.major,state.minor,(long)getpid());
 fprintf(f,"\"expected_kernel_executions\":%u,\"device_counter\":%u,\"observed_kernel_events\":%u,",state.expected,state.counter,state.kernel_count);
 fprintf(f,"\"lifecycle\":{\"clock\":\"cupti-nanoseconds\",\"collector_start_ns\":%"PRIu64",\"first_cuda_ns\":%"PRIu64",\"final_sync_ns\":%"PRIu64",\"collector_finish_ns\":%"PRIu64",\"monotonic_start_ns\":%"PRIu64",\"monotonic_finish_ns\":%"PRIu64",\"collector_started_before_cuda\":",state.start,state.first_cuda,state.final_sync,state.finish,state.mono_start,state.mono_finish);json_bool(f,state.started&&(!state.first_cuda||state.start<=state.first_cuda));fputs(",\"native_sync_confirmed\":",f);json_bool(f,state.synchronized);fputs(",\"final_flush_confirmed\":",f);json_bool(f,state.flush_confirmed&&!state.outstanding);fputs(",\"subscriber_exclusive\":",f);json_bool(f,state.exclusive);fputs(",\"cancelled\":",f);json_bool(f,state.cancelled);fputs(",\"write_error\":false},",f);
 fprintf(f,"\"buffers\":{\"pool_count\":%u,\"buffer_bytes\":%u,\"requested\":%u,\"handed_out\":%u,\"returned\":%u,\"outstanding\":%u,\"denied\":%u,\"completion_callbacks\":%u},",POOL_COUNT,BUFFER_BYTES,state.requests,state.handed,state.returned,state.outstanding,state.denied,state.callbacks);
 fprintf(f,"\"dropped_total\":%"PRIu64",\"drop_reads\":[",state.dropped);for(unsigned i=0;i<state.drop_count;i++)fprintf(f,"%s{\"ordinal\":%u,\"context_id\":0,\"stream_id\":0,\"status\":%d,\"value\":%"PRIu64"}",i?",":"",i,state.drops[i].status,state.drops[i].value);fputs("],",f);
 fputs("\"buffer_completions\":[",f);for(unsigned i=0;i<state.returned&&i<MAX_DROPS;i++)fprintf(f,"%s{\"ordinal\":%u,\"context_id\":0,\"stream_id\":0,\"drop_read_ordinal\":%u,\"valid_bytes\":%"PRIu64"}",i?",":"",i,state.completions[i].drop_read,state.completions[i].valid);fputs("],",f);
 fprintf(f,"\"final_drop_read_ordinals\":[%u,%u,%u],",state.final_drop_reads[0],state.final_drop_reads[1],state.final_drop_reads[2]);
 fprintf(f,"\"tail_flush\":{\"kernel_events_before\":%u,\"returned_before\":%u,\"kernel_events_after_normal\":%u,\"returned_after_normal\":%u},",state.pre_flush_kernels,state.pre_flush_returned,state.post_normal_kernels,state.post_normal_returned);
 fputs("\"api_results\":[",f);for(unsigned i=0;i<state.api_count;i++)fprintf(f,"%s{\"ordinal\":%u,\"operation\":\"%s\",\"status\":%d}",i?",":"",i,state.api[i].operation,state.api[i].status);fputs("],",f);
 fprintf(f,"\"invalid_records\":%u,\"zero_timestamps\":%u,\"parser_errors\":%u,\"unknown_activity_kinds\":%u,\"late_launches\":%u,\"unsupported_launch_modes\":%u,\"subscriber_conflict_status\":%d,",state.invalid,state.zero_timestamps,state.parser_errors,state.unknown_kinds,state.late_launches,state.unsupported,state.conflict_status);
 fputs("\"errors\":[",f);for(unsigned i=0;i<state.error_count;i++)fprintf(f,"%s\"%s\"",i?",":"",state.errors[i]);fputs("],\"kernels\":[",f);
 for(unsigned i=0;i<state.kernel_count;i++){Kernel*k=&state.kernels[i];fprintf(f,"%s{\"start_ns\":%"PRIu64",\"end_ns\":%"PRIu64",\"device_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"correlation_id\":%u,\"graph_id\":%u,\"graph_node_id\":%"PRIu64",\"grid_id\":%"PRId64"}",i?",":"",k->start,k->end,k->device,k->context,k->stream,k->correlation,k->graph,k->node,k->grid);}fputs("],\"launches\":[",f);
 for(unsigned i=0;i<state.launch_count;i++){Launch*l=&state.launches[i];fprintf(f,"%s{\"kind\":\"%s\",\"correlation_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"graph_id\":%u,\"graph_exec_id\":%u,\"expected_nodes\":%u,\"capture_active\":%s,\"result\":%d,\"runtime_correlation_id\":%u,\"driver_correlation_id\":%u,\"runtime_cbid\":%u,\"driver_cbid\":%u,\"runtime_entry_sequence\":%"PRIu64",\"runtime_exit_sequence\":%"PRIu64",\"driver_exit_sequence\":%"PRIu64"}",i?",":"",l->graph_kind?"graph":"kernel",l->correlation,l->context,l->stream,l->graph,l->executable,l->nodes,l->captured?"true":"false",l->result,l->runtime_correlation,l->driver_correlation,l->runtime_cbid,l->driver_cbid,l->runtime_entry,l->runtime_exit,l->driver_exit);}fputs("],\"graph_nodes\":[",f);
 for(unsigned i=0;i<state.node_count;i++){Node*n=&state.nodes[i];fprintf(f,"%s{\"graph_id\":%u,\"node_id\":%"PRIu64",\"original_node_id\":%"PRIu64",\"node_type\":%d,\"cloned\":%s}",i?",":"",n->graph,n->node,n->original,n->type,n->cloned?"true":"false");}fputs("],\"control_passed\":",f);json_bool(f,state.passed);fputs(",\"control_capture_complete\":",f);json_bool(f,state.complete);fputs(",\"full_request_kernel_time_established\":false,\"qualified_control_kernel_union_ns\":",f);if(state.complete)fprintf(f,"%"PRIu64,state.union_ns);else fputs("null",f);fputs("}\n",f);
 if(ferror(f)||fflush(f)){state.write_error=1;state.passed=state.complete=0;return 0;}return 1;
}
void capture_cleanup(void) {
 if(state.subscribed){cuptiUnsubscribe(state.subscriber);state.subscribed=0;}
 if(!state.outstanding)for(unsigned i=0;i<POOL_COUNT;i++){free(state.pool[i]);state.pool[i]=NULL;}
}
