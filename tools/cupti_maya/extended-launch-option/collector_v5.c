#define _GNU_SOURCE
#include "collector.h"
#include "build_pins.h"
#include "diagnostic.h"
#include "request_index.h"
#include "resource_nodes.h"
#include "numeric_map.h"
#include "creator_provenance.h"
#include "source_authority.h"
#include <cupti_driver_cbid.h>
#include <cupti_runtime_cbid.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <stdatomic.h>
#include <sys/stat.h>

#define POOL_COUNT 8u
#define BUFFER_BYTES (4u * 1024u * 1024u)
#define MAX_KERNELS 524288u
#define MAX_LAUNCHES 524288u
#define MAX_NODES 65536u
#define MAX_GRAPHS 8192u
#define MAX_STREAMS 8192u
#define MAX_DROPS 4096u
#define MAX_ERRORS 64u
#define MAX_API_RESULTS 128u
#define MAX_RESOURCE_EVENTS (4u*MAX_NODES)

typedef struct {uint32_t grid[3],block[3],shared;} LaunchConfig;
typedef struct { uint64_t start,end,node; int64_t grid; uint32_t device,context,stream,correlation,graph; int32_t grid_dims[3],block_dims[3],shared; } Kernel;
typedef struct { int graph_kind,captured,result; uint32_t correlation,context,stream,graph,executable,nodes,runtime_correlation,driver_correlation,runtime_cbid,driver_cbid; uint64_t runtime_entry,runtime_exit,driver_exit,driver_entry;uint32_t thread;LaunchConfig config;int runtime_result; } Launch;
typedef struct {uint32_t stage;uint64_t sequence,timestamp;} Stage;
typedef struct {uint32_t slot;uint64_t sequence,timestamp,expected,observed;} Value;
typedef struct {uint32_t owner,retained;int status;uint64_t sequence,timestamp;} Reference;
typedef struct { CUgraphExec executable; uint32_t graph,id,nodes; uint64_t flags,sequence;int result;} Graph;
typedef struct { CUstream stream; int active; } Stream;
typedef struct { uint64_t value; int status; } Drop;
typedef struct { unsigned drop_read; uint64_t valid; } Completion;
typedef struct {const char *operation;uint64_t calls,failures;int last_status;} ApiResult;
typedef struct {int active,family,driver_capture_seen;uint32_t cbid,correlation,driver_index;uint64_t entry;LaunchConfig config;uintptr_t function,stream,args,context_handle;uint32_t context_uid;} RuntimeFrame;
typedef struct {int active;uint32_t context,correlation;uint64_t entry;LaunchConfig config;uintptr_t function,stream,args,extra;} ExtendedDriverFrame;
static _Thread_local ExtendedDriverFrame extended_driver;
static _Thread_local RuntimeFrame runtime_frame;
typedef struct{uint32_t cbid,graph,thread,raw_type,origin_cbid,origin_correlation;uint64_t node,original,sequence;}RawResource;
static _Thread_local uint32_t origin_driver_cbid,origin_driver_correlation;
static _Thread_local int finalizer_logging;
static void runtime_callback(CUpti_CallbackId,const CUpti_CallbackData*,uint64_t);
static struct {
 pthread_mutex_t mutex;pthread_cond_t drained;unsigned active_callbacks;
 const char *mode; unsigned expected,cupti_version;
 CUpti_SubscriberHandle subscriber; int subscribed,exclusive,started,finishing,finished,synchronized;
 int driver,major,minor,write_error,flush_confirmed,cancelled;atomic_int post_close_guard;
 int python_status,main_returned,retained,reset,released,inactive,driver_shutdown_status;
 unsigned reference_count,atexit_registered;Reference references[4];Stage registration;
 unsigned stage_count,value_count,context_created,context_destroyed,context_id;
 Stage stages[9];Value values[5];ResourceNodes*resources;RequestIndex*index;NumericMap exec_map,stream_map,graph_nodes,extended_map;
 CreatorProvenance*creators;SourceAuthority*authority;int creator_complete,authority_complete;RawResource raw_resources[MAX_RESOURCE_EVENTS];unsigned raw_resource_count;
 unsigned final_drop_reads[3];
 unsigned pre_flush_kernels,pre_flush_returned,post_normal_kernels,post_normal_returned;
 int process_scope;uint64_t scope_monotonic,pid_namespace_inode;
 char uuid[64],input_sha[65],assets_sha[65],poison_sha[65];uint64_t input_size;
 uint64_t start,first_cuda,final_sync,finish,mono_start,mono_finish,dropped;
 unsigned requests,handed,returned,denied,outstanding,callbacks,invalid,zero_timestamps,parser_errors,unknown_kinds,unknown_kind_count;uint32_t unknown_kind_values[MAX_ERRORS];
 unsigned excluded_memcpy_activity_records;
 unsigned kernel_count,launch_count,graph_count,drop_count,error_count,late_launches,unsupported,api_count,extended_driver_active;
 void *pool[POOL_COUNT]; unsigned busy[POOL_COUNT];
 Kernel kernels[MAX_KERNELS]; Launch launches[MAX_LAUNCHES];
 Graph graphs[MAX_GRAPHS]; Drop drops[MAX_DROPS]; Completion completions[MAX_DROPS]; const char *errors[MAX_ERRORS];ApiResult api[MAX_API_RESULTS];
 int complete,passed,runtime_version;uint32_t diagnostic_context,diagnostic_correlation;uint64_t model_union_ns,diagnostic_union_ns,overlap_ns; uint64_t union_ns,callback_sequence; unsigned runtime_entries,runtime_exits;
 unsigned instantiate_calls; unsigned long long instantiate_flags; int instantiate_result;
} state = {.mutex=PTHREAD_MUTEX_INITIALIZER,.drained=PTHREAD_COND_INITIALIZER};

void capture_input_pins(const char*input,const char*assets,const char*poison,uint64_t size){snprintf(state.input_sha,sizeof(state.input_sha),"%s",input);snprintf(state.assets_sha,sizeof(state.assets_sha),"%s",assets);snprintf(state.poison_sha,sizeof(state.poison_sha),"%s",poison);state.input_size=size;}
static uint64_t monotonic_ns(void) { struct timespec t; if(clock_gettime(CLOCK_MONOTONIC,&t)) return 0; return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec; }
void capture_process_scope(void){struct stat ns;if(stat("/proc/self/ns/pid",&ns))return;state.pid_namespace_inode=(uint64_t)ns.st_ino;state.scope_monotonic=monotonic_ns();state.process_scope=getpid()==1&&state.scope_monotonic!=0;}
static void error_locked(const char *code) {
 state.complete=state.passed=0;
 for(unsigned i=0;i<state.error_count;i++) if(!strcmp(state.errors[i],code)) return;
 diagnostic_collector_error(code,state.error_count==0);
 if(state.error_count<MAX_ERRORS) state.errors[state.error_count++]=code;
 else state.unsupported++;
}
void capture_error(const char *code) { pthread_mutex_lock(&state.mutex);if(atomic_load(&state.post_close_guard)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,75,0,0);_exit(75);}if(!strcmp(code,"CALIBRATION_INTERRUPTED"))state.cancelled=1;error_locked(code);pthread_mutex_unlock(&state.mutex); }
static void api_locked(const char *operation,CUptiResult r){
 if(atomic_load(&state.post_close_guard)&&!finalizer_logging){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}
 unsigned i;for(i=0;i<state.api_count;i++)if(!strcmp(state.api[i].operation,operation))break;
 if(i==state.api_count){if(i==MAX_API_RESULTS){error_locked("API_RESULT_LEDGER_OVERFLOW");return;}state.api_count++;state.api[i].operation=operation;}
 ApiResult*a=&state.api[i];if(a->calls==UINT64_MAX){error_locked("API_COUNT_OVERFLOW");return;}a->calls++;a->last_status=(int)r;if(r!=CUPTI_SUCCESS){a->failures++;diagnostic_api_error(operation,(int)r);}
}
static int ok(CUptiResult r,const char *code) {pthread_mutex_lock(&state.mutex);api_locked(code,r);if(r!=CUPTI_SUCCESS)error_locked(code);pthread_mutex_unlock(&state.mutex);return r==CUPTI_SUCCESS;}
int capture_driver_result(const char*operation,int status){return ok((CUptiResult)status,operation);}
static uint64_t timestamp(void) { uint64_t result=0; if(!ok(cuptiGetTimestamp(&result),"TIMESTAMP_ERROR")) return 0; return result; }
void capture_cuda_error(const char *operation,int status) { if(status){diagnostic_api_error(operation,status);capture_error("CUDA_API_ERROR");} }
void capture_hardware(const char *uuid,int driver,int major,int minor) { snprintf(state.uuid,sizeof(state.uuid),"%s",uuid); state.driver=driver; state.major=major; state.minor=minor; }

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
static void request_buffer_body(uint8_t **buffer,size_t *size,size_t *maximum) {
 *buffer=NULL; *size=0; *maximum=0;
 pthread_mutex_lock(&state.mutex); state.requests++;
 {
  unsigned i; for(i=0;i<POOL_COUNT;i++) if(!state.busy[i]) break;
  if(i==POOL_COUNT) {state.denied++; error_locked("HOST_POOL_EXHAUSTED");}
  else {state.busy[i]=1; state.handed++; state.outstanding++; *buffer=state.pool[i]; *size=BUFFER_BYTES;}
 }
 pthread_mutex_unlock(&state.mutex);
}
static void complete_buffer_body(CUcontext context,uint32_t stream,uint8_t *buffer,size_t size,size_t valid) {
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
    else state.kernels[state.kernel_count++]=(Kernel){k->start,k->end,k->graphNodeId,k->gridId,k->deviceId,k->contextId,k->streamId,k->correlationId,k->graphId,{k->gridX,k->gridY,k->gridZ},{k->blockX,k->blockY,k->blockZ},k->dynamicSharedMemory};
    if(k->dynamicSharedMemory<0)error_locked("NEGATIVE_KERNEL_SHARED_MEMORY");
    if(!k->start||!k->end) {state.zero_timestamps++; error_locked("ZERO_KERNEL_TIMESTAMP");}
    if(k->end<k->start) error_locked("REVERSED_KERNEL_INTERVAL");
   } else if(record->kind==CUPTI_ACTIVITY_KIND_MEMCPY) {
    /* Incidental known-kind diagnostics only: no copy record payload, interval,
     * role or complete-copy-coverage authority is acquired or retained. */
    if(state.excluded_memcpy_activity_records==MAX_KERNELS)error_locked("EXCLUDED_MEMCPY_ACTIVITY_QUOTA");
    else state.excluded_memcpy_activity_records++;
   } else if(record->kind!=CUPTI_ACTIVITY_KIND_DRIVER&&record->kind!=CUPTI_ACTIVITY_KIND_RUNTIME&&
             record->kind!=CUPTI_ACTIVITY_KIND_CONTEXT&&record->kind!=CUPTI_ACTIVITY_KIND_DEVICE&&
             record->kind!=CUPTI_ACTIVITY_KIND_DEVICE_ATTRIBUTE&&record->kind!=CUPTI_ACTIVITY_KIND_OVERHEAD) {
    state.unknown_kinds++;unsigned known=0;for(unsigned j=0;j<state.unknown_kind_count;j++)known|=state.unknown_kind_values[j]==(uint32_t)record->kind;
    if(!known){if(state.unknown_kind_count==MAX_ERRORS)error_locked("UNKNOWN_ACTIVITY_KIND_LEDGER_OVERFLOW");else{state.unknown_kind_values[state.unknown_kind_count++]=(uint32_t)record->kind;request_capture_diagnostic_v1(REQUEST_DIAG_TECHNICAL_FAILURE,4401,0,(uint32_t)record->kind);}}
    error_locked("UNEXPECTED_ACTIVITY_KIND");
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
static int config_valid(const LaunchConfig*c){
 if(!c||!c->grid[0]||!c->grid[1]||!c->grid[2]||!c->block[0]||!c->block[1]||!c->block[2])return 0;
 uint64_t product=1;for(unsigned i=0;i<3;i++){if(c->block[i]>1024u||product>1024u/c->block[i])return 0;product*=c->block[i];}return 1;
}
static int config_equal(const LaunchConfig*a,const LaunchConfig*b){return !memcmp(a,b,sizeof(*a));}
static int driver_config(const cuLaunchKernelEx_params*p,LaunchConfig*out,CUstream*stream){
 if(!p||!p->config||!p->f){capture_error("EXTENDED_DRIVER_PARAMS_MISSING");return 0;}const CUlaunchConfig*c=p->config;
 if(c->numAttrs){request_capture_diagnostic_v1(REQUEST_DIAG_TECHNICAL_FAILURE,4402,0,c->numAttrs);capture_error("UNSUPPORTED_EXTENDED_LAUNCH_ATTRIBUTES");return 0;}
 *out=(LaunchConfig){{c->gridDimX,c->gridDimY,c->gridDimZ},{c->blockDimX,c->blockDimY,c->blockDimZ},c->sharedMemBytes};*stream=c->hStream;
 if(!config_valid(out)){capture_error("INVALID_EXTENDED_LAUNCH_CONFIG");return 0;}return 1;
}
static int runtime_config(const cudaLaunchKernelExC_v11060_params*p,LaunchConfig*out,CUstream*stream){
 if(!p||!p->config||!p->func){capture_error("EXTENDED_RUNTIME_PARAMS_MISSING");return 0;}const cudaLaunchConfig_t*c=p->config;
 if(c->numAttrs){request_capture_diagnostic_v1(REQUEST_DIAG_TECHNICAL_FAILURE,4402,0,c->numAttrs);capture_error("UNSUPPORTED_EXTENDED_LAUNCH_ATTRIBUTES");return 0;}
 *out=(LaunchConfig){{c->gridDim.x,c->gridDim.y,c->gridDim.z},{c->blockDim.x,c->blockDim.y,c->blockDim.z},(uint32_t)c->dynamicSmemBytes};*stream=(CUstream)c->stream;
 if(c->dynamicSmemBytes>UINT32_MAX||!config_valid(out)){capture_error("INVALID_EXTENDED_LAUNCH_CONFIG");return 0;}return 1;
}
static int active_stream(CUstream stream){NumericEntry*e=numeric_slot(&state.stream_map,(uintptr_t)stream,0,0);if(state.stream_map.failed)error_locked("STREAM_MAP_ERROR");return e?(int)e->value:0;}
static void set_stream(CUstream stream,int active){NumericEntry*e=numeric_slot(&state.stream_map,(uintptr_t)stream,0,1);if(!e){error_locked("STREAM_MAP_ERROR");return;}if(e->value==(uint32_t)active)error_locked("CAPTURE_STATE_SEQUENCE");e->value=(uint32_t)active;}
static Graph*graph_lookup(CUgraphExec executable){NumericEntry*e=numeric_slot(&state.exec_map,(uintptr_t)executable,0,0);if(state.exec_map.failed)error_locked("GRAPH_MAP_ERROR");return e&&e->value<state.graph_count?&state.graphs[e->value]:NULL;}
static void capture_graph(CUgraph graph,CUgraphExec executable,uint64_t flags,int result,uint64_t sequence){
 uint32_t graph_id=0,exec_id=0;if(!graph||!executable||result||flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH){capture_error("UNSUPPORTED_GRAPH_INSTANTIATION");return;}
 if(!ok(cuptiGetGraphId(graph,&graph_id),"GRAPH_ID_ERROR")||!ok(cuptiGetGraphExecId(executable,&exec_id),"GRAPH_EXEC_ID_ERROR"))return;
 if(!graph_id||!exec_id){capture_error("ZERO_GRAPH_IDENTITY");return;}
 pthread_mutex_lock(&state.mutex);NumericEntry*e=numeric_slot(&state.exec_map,(uintptr_t)executable,0,1);
 if(!e)error_locked("GRAPH_MAP_ERROR");else if(e->flags){Graph*g=&state.graphs[e->value];if(g->graph!=graph_id||g->id!=exec_id||g->flags!=flags||g->result!=result)error_locked("GRAPH_REGISTRATION_CHANGED");}
 else if(state.graph_count==MAX_GRAPHS)error_locked("GRAPH_LEDGER_OVERFLOW");
 else{e->flags=1;e->value=state.graph_count;state.graphs[state.graph_count++]=(Graph){executable,graph_id,exec_id,0,flags,sequence,result};}
 pthread_mutex_unlock(&state.mutex);
}
static void callback_leave(void){pthread_mutex_lock(&state.mutex);if(!state.active_callbacks){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,79,0,0);_exit(79);}state.active_callbacks--;if(!state.active_callbacks)pthread_cond_broadcast(&state.drained);pthread_mutex_unlock(&state.mutex);}
static int callback_admit(uint64_t*sequence){pthread_mutex_lock(&state.mutex);if(atomic_load(&state.post_close_guard)){pthread_mutex_unlock(&state.mutex);return 0;}state.active_callbacks++;if(sequence)*sequence=++state.callback_sequence;pthread_mutex_unlock(&state.mutex);return 1;}
static void CUPTIAPI request_buffer(uint8_t**buffer,size_t*size,size_t*maximum){if(!callback_admit(NULL)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}request_buffer_body(buffer,size,maximum);callback_leave();}
static void CUPTIAPI complete_buffer(CUcontext context,uint32_t stream,uint8_t*buffer,size_t size,size_t valid){if(!callback_admit(NULL)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}complete_buffer_body(context,stream,buffer,size,valid);callback_leave();}
static void raw_resource_locked(uint32_t cbid,uint32_t graph,uint64_t node,uint64_t original,uint32_t type,uint64_t seq){
 if(state.raw_resource_count==MAX_RESOURCE_EVENTS){error_locked("RESOURCE_OBSERVATION_QUOTA");return;}
 state.raw_resources[state.raw_resource_count++]=(RawResource){cbid,graph,(uint32_t)gettid(),type,origin_driver_cbid,origin_driver_correlation,node,original,seq};
}
static void callback_body(CUpti_CallbackDomain domain,CUpti_CallbackId cbid,const void*data,uint64_t sequence){
 if(domain==CUPTI_CB_DOMAIN_RUNTIME_API){runtime_callback(cbid,(const CUpti_CallbackData*)data,sequence);return;}
 if(domain==CUPTI_CB_DOMAIN_RESOURCE){
  const CUpti_ResourceData*r=(const CUpti_ResourceData*)data;
  if(cbid==CUPTI_CBID_RESOURCE_CONTEXT_CREATED||cbid==CUPTI_CBID_RESOURCE_CONTEXT_DESTROY_STARTING){uint32_t id=0;if(!r||!r->context||!ok(cuptiGetContextId(r->context,&id),"RESOURCE_CONTEXT_ID_ERROR"))return;pthread_mutex_lock(&state.mutex);if(!id||(state.context_id&&state.context_id!=id))error_locked("MULTIPLE_OR_UNKNOWN_CONTEXT");state.context_id=id;if(cbid==CUPTI_CBID_RESOURCE_CONTEXT_CREATED)state.context_created++;else state.context_destroyed++;pthread_mutex_unlock(&state.mutex);return;}
  if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATE_STARTING||cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_DESTROY_STARTING||cbid==CUPTI_CBID_RESOURCE_GRAPH_DESTROY_STARTING){const CUpti_GraphData*g=r?(const CUpti_GraphData*)r->resourceDescriptor:NULL;if(!g){capture_error("RESOURCE_LIFETIME_DATA_MISSING");return;}pthread_mutex_lock(&state.mutex);raw_resource_locked(cbid,0,0,0,cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATE_STARTING?(uint32_t)g->nodeType:0,sequence);pthread_mutex_unlock(&state.mutex);return;}
  if(cbid!=CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED&&cbid!=CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED)return;
  const CUpti_GraphData*g=r?(const CUpti_GraphData*)r->resourceDescriptor:NULL;
  if(!g){capture_error("GRAPH_RESOURCE_DATA_MISSING");return;}
  uint32_t graph=0;uint64_t node=0,original=0;
  if(!ok(cuptiGetGraphId(g->graph,&graph),"GRAPH_ID_ERROR")||!ok(cuptiGetGraphNodeId(g->node,&node),"GRAPH_NODE_ID_ERROR"))return;
  if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED&&g->originalNode&&!ok(cuptiGetGraphNodeId(g->originalNode,&original),"GRAPH_ORIGINAL_NODE_ID_ERROR"))return;
  pthread_mutex_lock(&state.mutex);if(!resources_add(state.resources,graph,node,(uint32_t)g->nodeType,cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED,original,sequence))error_locked(resources_error(state.resources));raw_resource_locked(cbid,graph,node,original,(uint32_t)g->nodeType,sequence);if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED&&!creator_created(state.creators,(uint32_t)gettid(),state.context_id,graph,node,sequence,(uint32_t)g->nodeType))error_locked("CREATOR_NODE_BINDING_FAILED");pthread_mutex_unlock(&state.mutex);return;
 }
 if(domain!=CUPTI_CB_DOMAIN_DRIVER_API)return;
 const CUpti_CallbackData *d=(const CUpti_CallbackData*)data;
 if(d->callbackSite!=CUPTI_API_ENTER&&d->callbackSite!=CUPTI_API_EXIT){capture_error("UNKNOWN_DRIVER_CALLBACK_SITE");return;}
 if(d->callbackSite==CUPTI_API_ENTER){origin_driver_cbid=cbid;origin_driver_correlation=d->correlationId;}
 int is_extended=cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx;LaunchConfig extended_config={0};CUstream extended_stream=NULL;ExtendedDriverFrame closed_extended={0};
 if(is_extended){
  const cuLaunchKernelEx_params*p=(const cuLaunchKernelEx_params*)d->functionParams;
  if(!driver_config(p,&extended_config,&extended_stream))return;
  if(d->callbackSite==CUPTI_API_ENTER){
   if(extended_driver.active){capture_error("NESTED_EXTENDED_DRIVER_API");return;}
   extended_driver=(ExtendedDriverFrame){1,d->contextUid,d->correlationId,sequence,extended_config,(uintptr_t)p->f,(uintptr_t)extended_stream,(uintptr_t)p->kernelParams,(uintptr_t)p->extra};
   pthread_mutex_lock(&state.mutex);state.extended_driver_active++;pthread_mutex_unlock(&state.mutex);
  }else{
   closed_extended=extended_driver;extended_driver.active=0;
   pthread_mutex_lock(&state.mutex);if(state.extended_driver_active)state.extended_driver_active--;else error_locked("EXTENDED_DRIVER_EXIT_WITHOUT_ENTER");pthread_mutex_unlock(&state.mutex);
   if(!closed_extended.active||closed_extended.context!=d->contextUid||closed_extended.correlation!=d->correlationId||closed_extended.entry>=sequence||!config_equal(&closed_extended.config,&extended_config)||closed_extended.function!=(uintptr_t)p->f||closed_extended.stream!=(uintptr_t)extended_stream||closed_extended.args!=(uintptr_t)p->kernelParams||closed_extended.extra!=(uintptr_t)p->extra){capture_error("EXTENDED_DRIVER_ENTRY_EXIT_MISMATCH");return;}
  }
 }else if(extended_driver.active){capture_error("NESTED_UNQUALIFIED_EXTENDED_DRIVER_API");return;}
 CUstream creator_stream=NULL;uint32_t creator_stream_id=0,creator_context=d->contextUid;
 int selected=cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoDAsync_v2||cbid==CUPTI_DRIVER_TRACE_CBID_cuMemsetD8Async||is_extended,unqualified_copy=0;
 if(selected){if(!d->functionParams){capture_error("CREATOR_PARAMS_MISSING");return;}creator_stream=is_extended?extended_stream:cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel?((const cuLaunchKernel_params*)d->functionParams)->hStream:cbid==CUPTI_DRIVER_TRACE_CBID_cuMemsetD8Async?((const cuMemsetD8Async_params*)d->functionParams)->hStream:((const cuMemcpyDtoDAsync_v2_params*)d->functionParams)->hStream;}
 else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyAsync||cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyAsync_ptsz||cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoDAsync_v2_ptsz){if(!d->functionParams){capture_error("UNKNOWN_COPY_PARAMS_MISSING");return;}unqualified_copy=1;if(cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyAsync)creator_stream=((const cuMemcpyAsync_params*)d->functionParams)->hStream;else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyAsync_ptsz)creator_stream=((const cuMemcpyAsync_ptsz_params*)d->functionParams)->hStream;else creator_stream=((const cuMemcpyDtoDAsync_v2_ptsz_params*)d->functionParams)->hStream;}
 pthread_mutex_lock(&state.mutex);int captured=(selected||unqualified_copy)?active_stream(creator_stream):0;pthread_mutex_unlock(&state.mutex);
 if(selected&&captured){if(!creator_context&&!ok(cuptiGetContextId(d->context,&creator_context),"CREATOR_CONTEXT_ID_ERROR"))return;if(!ok(cuptiGetStreamIdEx(d->context,creator_stream,0,&creator_stream_id),"CREATOR_STREAM_ID_ERROR"))return;}
 pthread_mutex_lock(&state.mutex);
 if(unqualified_copy&&captured){state.unsupported++;error_locked("UNQUALIFIED_CAPTURED_COPY_CREATOR_CALLBACK");}
 int cr=d->callbackSite==CUPTI_API_ENTER?creator_enter(state.creators,(uint32_t)gettid(),creator_context,creator_stream_id,d->correlationId,cbid,sequence,selected&&captured):creator_exit(state.creators,(uint32_t)gettid(),creator_context,creator_stream_id,d->correlationId,cbid,sequence,selected&&captured,d->functionReturnValue?(int)*(const CUresult*)d->functionReturnValue:-1);
 if(!cr){error_locked("CREATOR_DRIVER_FRAME_FAILED");}
 pthread_mutex_unlock(&state.mutex);
 if(d->callbackSite==CUPTI_API_ENTER)return;
 int result=d->functionReturnValue?(int)*(const CUresult*)d->functionReturnValue:-1;
 CUstream callback_stream=NULL;uint32_t callback_stream_id=0;
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch||is_extended){
  if(!d->functionParams){capture_error("LAUNCH_PARAMS_MISSING");return;}
  callback_stream=is_extended?extended_stream:cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch?((const cuGraphLaunch_params*)d->functionParams)->hStream:((const cuLaunchKernel_params*)d->functionParams)->hStream;
  ok(cuptiGetStreamIdEx(d->context,callback_stream,0,&callback_stream_id),"STREAM_ID_ERROR");
 }
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags){const cuGraphInstantiateWithFlags_params*p=(const cuGraphInstantiateWithFlags_params*)d->functionParams;if(!p||!p->phGraphExec){capture_error("GRAPH_INSTANTIATION_PARAMS_MISSING");return;}capture_graph(p->hGraph,*p->phGraphExec,p->flags,result,sequence);}
 pthread_mutex_lock(&state.mutex);
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_v2) {if(!result){if(runtime_frame.active&&runtime_frame.family==3)runtime_frame.driver_capture_seen++;else set_stream(((const cuStreamBeginCapture_v2_params*)d->functionParams)->hStream,1);}}
 else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamEndCapture) {if(!result){if(runtime_frame.active&&runtime_frame.family==4)runtime_frame.driver_capture_seen++;else set_stream(((const cuStreamEndCapture_params*)d->functionParams)->hStream,0);}}
 else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch||is_extended) {
  Launch launch={0}; CUstream stream=callback_stream;launch.nodes=1;
  launch.graph_kind=cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch;launch.correlation=d->correlationId;launch.context=d->contextUid;launch.result=result;
  if(launch.graph_kind) {
   const cuGraphLaunch_params *p=(const cuGraphLaunch_params*)d->functionParams;stream=p->hStream;
   Graph*g=graph_lookup(p->hGraph);if(!g)error_locked("UNKNOWN_GRAPH_EXECUTABLE");else{launch.graph=g->graph;launch.executable=g->id;launch.nodes=0;}
  } else stream=is_extended?extended_stream:((const cuLaunchKernel_params*)d->functionParams)->hStream;
  launch.stream=callback_stream_id;launch.captured=active_stream(stream);if(is_extended){launch.config=extended_config;launch.driver_entry=closed_extended.entry;}
  if(state.finishing){state.late_launches++;error_locked("LATE_CUDA_LAUNCH");}
  if(result){error_locked("LAUNCH_API_FAILED");diagnostic_api_error("LAUNCH_API_FAILED",result);}
  launch.thread=(uint32_t)gettid();launch.driver_correlation=d->correlationId;launch.driver_cbid=cbid;launch.driver_exit=sequence;
  if(state.launch_count<MAX_LAUNCHES){unsigned position=state.launch_count;state.launches[state.launch_count++]=launch;if(runtime_frame.active&&runtime_frame.family==(is_extended?6:launch.graph_kind?2:1)){if(runtime_frame.driver_index!=UINT32_MAX)error_locked("MULTIPLE_DRIVER_ALIASES");runtime_frame.driver_index=position;}}else error_locked("LAUNCH_LEDGER_OVERFLOW");
 } else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel_ptsz||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch_ptsz||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx_ptsz||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchCooperativeKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchCooperativeKernel_ptsz||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchCooperativeKernelMultiDevice||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphExecUpdate||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphExecUpdate_v2||cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCaptureToGraph||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCaptureToGraph_ptsz||cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_ptsz||cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_v2_ptsz||
            cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamEndCapture_ptsz) {state.unsupported++;error_locked("UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE");}
 if(d->functionName) {
  const char *name=d->functionName;
  if(!strncmp(name,"cuLaunch",8)&&cbid!=CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel&&!is_extended){state.unsupported++;error_locked("UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE");}
  if(!strncmp(name,"cuGraph",7)&&cbid!=CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch&&
     strcmp(name,"cuGraphCreate")&&strcmp(name,"cuGraphAddKernelNode")&&strcmp(name,"cuGraphInstantiateWithFlags")&&
     strcmp(name,"cuGraphDestroy")&&strcmp(name,"cuGraphExecDestroy")&&strcmp(name,"cuGraphGetNodes")&&strcmp(name,"cuGraphNodeGetType")) {
   state.unsupported++;error_locked("UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE");
  }
  if(cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags){const cuGraphInstantiateWithFlags_params*p=(const cuGraphInstantiateWithFlags_params*)d->functionParams;state.instantiate_calls++;state.instantiate_flags=p->flags;state.instantiate_result=result;if(p->flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH||result){state.unsupported++;error_locked("UNSUPPORTED_GRAPH_INSTANTIATION_FLAGS");}}
 }
 pthread_mutex_unlock(&state.mutex);if(origin_driver_cbid==cbid&&origin_driver_correlation==d->correlationId){origin_driver_cbid=origin_driver_correlation=0;}
}
static void CUPTIAPI callback(void*userdata,CUpti_CallbackDomain domain,CUpti_CallbackId cbid,const void*data){
 (void)userdata;DiagnosticContext saved=diagnostic_context_get();diagnostic_context_set((DiagnosticContext){(uint32_t)domain,(uint32_t)cbid,0});uint64_t sequence=0;if(!callback_admit(&sequence)){
  if(domain==CUPTI_CB_DOMAIN_RESOURCE&&(cbid==CUPTI_CBID_RESOURCE_CONTEXT_CREATED||cbid==CUPTI_CBID_RESOURCE_CONTEXT_DESTROY_STARTING||cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED||cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}
  if(domain==CUPTI_CB_DOMAIN_DRIVER_API||domain==CUPTI_CB_DOMAIN_RUNTIME_API){const CUpti_CallbackData*d=data;if(d&&d->functionName&&(!strncmp(d->functionName,"cuMemcpy",8)||!strncmp(d->functionName,"cudaMemcpy",10)||!strncmp(d->functionName,"cuLaunch",8)||!strncmp(d->functionName,"cuGraphLaunch",13)||!strncmp(d->functionName,"cudaLaunch",10)||!strncmp(d->functionName,"cudaGraphLaunch",15))){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}}
  diagnostic_context_set(saved);return;
 }
 diagnostic_context_set((DiagnosticContext){(uint32_t)domain,(uint32_t)cbid,sequence});callback_body(domain,cbid,data,sequence);callback_leave();diagnostic_context_set(saved);
}
void capture_runtime_version(int version){state.runtime_version=version;}
static void runtime_callback(CUpti_CallbackId cbid,const CUpti_CallbackData*d,uint64_t sequence){
 if(!d||(d->callbackSite!=CUPTI_API_ENTER&&d->callbackSite!=CUPTI_API_EXIT)){capture_error("RUNTIME_CALLBACK_PARAMS_OR_SITE");return;}
 if((cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernel_v7000||cbid==CUPTI_RUNTIME_TRACE_CBID_cudaGraphLaunch_v10000||cbid==CUPTI_RUNTIME_TRACE_CBID_cudaStreamBeginCapture_v10000||cbid==CUPTI_RUNTIME_TRACE_CBID_cudaStreamEndCapture_v10000||cbid==CUPTI_RUNTIME_TRACE_CBID_cudaGraphInstantiateWithFlags_v11040||cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernelExC_v11060)&&!d->functionParams){capture_error("RUNTIME_CALLBACK_PARAMS_MISSING");return;}
 int family=0;CUstream stream=NULL;LaunchConfig config={0};
 if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernel_v7000){family=1;stream=(CUstream)((const cudaLaunchKernel_v7000_params*)d->functionParams)->stream;}
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaGraphLaunch_v10000){family=2;stream=(CUstream)((const cudaGraphLaunch_v10000_params*)d->functionParams)->stream;}
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaStreamBeginCapture_v10000){family=3;stream=(CUstream)((const cudaStreamBeginCapture_v10000_params*)d->functionParams)->stream;}
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaStreamEndCapture_v10000){family=4;stream=(CUstream)((const cudaStreamEndCapture_v10000_params*)d->functionParams)->stream;}
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaGraphInstantiateWithFlags_v11040)family=5;
 else if(cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernelExC_v11060){family=6;if(!runtime_config((const cudaLaunchKernelExC_v11060_params*)d->functionParams,&config,&stream))return;}
 if(!family){if(d->functionName&&(!strncmp(d->functionName,"cudaLaunch",10)||(!strncmp(d->functionName,"cudaGraph",9)&&strcmp(d->functionName,"cudaGraphGetNodes")&&strcmp(d->functionName,"cudaGraphNodeGetType")&&strcmp(d->functionName,"cudaGraphDestroy")&&strcmp(d->functionName,"cudaGraphExecDestroy"))))capture_error("UNSUPPORTED_RUNTIME_LAUNCH_OR_GRAPH_MODE");return;}
 if(d->callbackSite==CUPTI_API_ENTER){
  if(runtime_frame.active){capture_error("NESTED_RUNTIME_TRACKED_API");return;}
  runtime_frame=(RuntimeFrame){.active=1,.family=family,.cbid=cbid,.correlation=d->correlationId,.driver_index=UINT32_MAX,.entry=sequence};if(family==6){const cudaLaunchKernelExC_v11060_params*p=d->functionParams;runtime_frame.config=config;runtime_frame.function=(uintptr_t)p->func;runtime_frame.stream=(uintptr_t)stream;runtime_frame.args=(uintptr_t)p->args;runtime_frame.context_uid=d->contextUid;runtime_frame.context_handle=(uintptr_t)d->context;}
  pthread_mutex_lock(&state.mutex);state.runtime_entries++;pthread_mutex_unlock(&state.mutex);return;
 }
 if(!runtime_frame.active||runtime_frame.cbid!=cbid||runtime_frame.correlation!=d->correlationId){capture_error("RUNTIME_CALLBACK_SEQUENCE");return;}
 RuntimeFrame frame=runtime_frame;runtime_frame.active=0;
 if(family==6){const cudaLaunchKernelExC_v11060_params*p=d->functionParams;if(!config_equal(&frame.config,&config)||frame.function!=(uintptr_t)p->func||frame.stream!=(uintptr_t)stream||frame.args!=(uintptr_t)p->args||frame.context_uid!=d->contextUid||frame.context_handle!=(uintptr_t)d->context){capture_error("EXTENDED_RUNTIME_ENTRY_EXIT_MISMATCH");return;}}
 int result=d->functionReturnValue?(int)*(const cudaError_t*)d->functionReturnValue:-1;
 pthread_mutex_lock(&state.mutex);state.runtime_exits++;if(result){error_locked("RUNTIME_API_FAILED");diagnostic_api_error("RUNTIME_API_FAILED",result);}pthread_mutex_unlock(&state.mutex);
 if(family==3||family==4){pthread_mutex_lock(&state.mutex);if(frame.driver_capture_seen>1)error_locked("MULTIPLE_DRIVER_CAPTURE_ALIASES");if(!result)set_stream(stream,family==3);pthread_mutex_unlock(&state.mutex);return;}
 if(family==5){
  const cudaGraphInstantiateWithFlags_v11040_params*p=(const cudaGraphInstantiateWithFlags_v11040_params*)d->functionParams;
  if(result||p->flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH||!p->pGraphExec||!*p->pGraphExec){capture_error("RUNTIME_GRAPH_INSTANTIATION_FAILED");return;}
  capture_graph((CUgraph)p->graph,(CUgraphExec)*p->pGraphExec,p->flags,result,sequence);return;
 }
 uint32_t stream_id=0,context_id=d->contextUid;
 if(!ok(cuptiGetStreamIdEx(d->context,stream,0,&stream_id),"RUNTIME_STREAM_ID_ERROR"))return;
 if(!context_id&&d->context&&!ok(cuptiGetContextId(d->context,&context_id),"RUNTIME_CONTEXT_ID_ERROR"))return;
 if(!context_id){capture_error("RUNTIME_CONTEXT_UNAVAILABLE");return;}
 pthread_mutex_lock(&state.mutex);
 Launch*l=NULL;
 if(frame.driver_index!=UINT32_MAX){
  if(frame.driver_index>=state.launch_count)error_locked("RUNTIME_DRIVER_INDEX");
  else{l=&state.launches[frame.driver_index];if(l->runtime_correlation||l->context!=context_id||l->stream!=stream_id||l->graph_kind!=(family==2)||l->result!=result||(family==6&&(l->driver_cbid!=CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx||!config_equal(&l->config,&config)||!l->driver_entry||l->driver_entry<=frame.entry)))error_locked("RUNTIME_DRIVER_LAUNCH_MISMATCH");}
 }else if(state.launch_count<MAX_LAUNCHES){
  l=&state.launches[state.launch_count++];memset(l,0,sizeof(*l));l->graph_kind=family==2;l->correlation=d->correlationId;l->context=context_id;l->stream=stream_id;l->captured=active_stream(stream);l->result=result;l->nodes=1;
  if(family==2){const cudaGraphLaunch_v10000_params*p=(const cudaGraphLaunch_v10000_params*)d->functionParams;Graph*g=graph_lookup((CUgraphExec)p->graphExec);if(!g)error_locked("UNKNOWN_RUNTIME_GRAPH_EXECUTABLE");else{l->graph=g->graph;l->executable=g->id;l->nodes=0;}}
 }else error_locked("LAUNCH_LEDGER_OVERFLOW");
 if(frame.driver_index==UINT32_MAX)error_locked("UNCALIBRATED_RUNTIME_ONLY_ALIAS");
 if(l&&l->driver_correlation!=d->correlationId)error_locked("UNCALIBRATED_RUNTIME_CORRELATION_ALIAS");
 if(l){l->runtime_result=result;l->runtime_correlation=d->correlationId;l->runtime_cbid=cbid;l->runtime_entry=frame.entry;l->runtime_exit=sequence;if(state.finishing){state.late_launches++;error_locked("LATE_RUNTIME_LAUNCH");}}
 pthread_mutex_unlock(&state.mutex);
}

int capture_start(const char *mode) {
 if(!mode||strcmp(mode,"maya_creator_gpu0_probe")||state.started||state.subscribed)return 0;
 state.mode=mode;state.python_status=-1;state.mono_start=monotonic_ns();
 state.resources=resources_create(MAX_NODES);state.creators=creator_create((CreatorLimits){MAX_NODES,256});state.index=index_create((IndexLimits){MAX_LAUNCHES,MAX_NODES,MAX_KERNELS,MAX_GRAPHS});
 if(!state.resources||!state.creators||!state.index||!numeric_init(&state.exec_map,MAX_GRAPHS)||!numeric_init(&state.stream_map,MAX_STREAMS)||!numeric_init(&state.graph_nodes,MAX_GRAPHS)||!numeric_init(&state.extended_map,MAX_LAUNCHES)){capture_error("PREALLOCATION_FAILED");return 0;}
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
int capture_is_valid(void){pthread_mutex_lock(&state.mutex);int value=!state.error_count;pthread_mutex_unlock(&state.mutex);return value;}
int capture_mark(uint32_t stage){
 request_capture_diagnostic_v1(REQUEST_DIAG_LIFECYCLE,stage,0,0);
 uint64_t ts=timestamp();pthread_mutex_lock(&state.mutex);if(atomic_load(&state.post_close_guard)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}uint32_t expected=10u*(state.stage_count+1u);
 if(state.stage_count>=9||stage!=expected||!ts||(state.stage_count&&ts<state.stages[state.stage_count-1].timestamp)){error_locked("STAGE_SEQUENCE_ERROR");pthread_mutex_unlock(&state.mutex);return 0;}
 state.stages[state.stage_count++]=(Stage){stage,++state.callback_sequence,ts};int valid=!state.error_count;pthread_mutex_unlock(&state.mutex);return valid;
}
int capture_value(uint32_t slot,uint64_t expected,uint64_t observed){
 request_capture_diagnostic_v1(REQUEST_DIAG_LIFECYCLE,1000u+slot,0,observed);
 uint64_t ts=timestamp();pthread_mutex_lock(&state.mutex);if(atomic_load(&state.post_close_guard)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}
 if(slot!=5||state.value_count||expected!=1||observed!=1||!ts||state.stage_count!=4){error_locked("VALUE_SEQUENCE_OR_COUNTER_ERROR");pthread_mutex_unlock(&state.mutex);return 0;}
 state.values[state.value_count++]=(Value){slot,++state.callback_sequence,ts,expected,observed};int valid=!state.error_count;pthread_mutex_unlock(&state.mutex);return valid;
}
void capture_closing(int python_status,int main_returned,int retained,int synchronized,int reset,int released,int inactive){state.python_status=python_status;state.main_returned=main_returned;state.retained=retained;state.synchronized=synchronized;state.reset=reset;state.released=released;state.inactive=inactive;}
int capture_reference(uint32_t owner_id,uint32_t retained,int status){
 static const unsigned owners[]={1,2,2,1},operations[]={1,1,0,0},stages[]={0,1,5,5};
 uint64_t ts=timestamp();pthread_mutex_lock(&state.mutex);
 if(atomic_load(&state.post_close_guard)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}
 unsigned n=state.reference_count;
 if(n>=4||owner_id!=owners[n]||retained!=operations[n]||status||!ts||state.stage_count!=stages[n]){error_locked("OBSERVER_REFERENCE_LEDGER_ERROR");pthread_mutex_unlock(&state.mutex);return 0;}
 state.references[n]=(Reference){owner_id,retained,status,++state.callback_sequence,ts};state.reference_count++;
 int valid=!state.error_count;pthread_mutex_unlock(&state.mutex);return valid;
}
int capture_atexit_registration(void){
 uint64_t ts=timestamp();pthread_mutex_lock(&state.mutex);
 if(atomic_load(&state.post_close_guard)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}
 if(state.atexit_registered||state.stage_count!=2||!ts){error_locked("ORDINARY_ATEXIT_REGISTRATION_UNPROVED");pthread_mutex_unlock(&state.mutex);return 0;}
 state.atexit_registered=1;state.registration=(Stage){0,++state.callback_sequence,ts};int valid=!state.error_count;pthread_mutex_unlock(&state.mutex);return valid;
}
void capture_shutdown_closing(int python_status,int main_returned,int driver_status){state.python_status=python_status;state.main_returned=main_returned;state.driver_shutdown_status=driver_status;state.final_sync=timestamp();if(driver_status!=CUDA_ERROR_DEINITIALIZED)capture_error("DRIVER_SHUTDOWN_NOT_OBSERVED");}
static int build_index(void){
 if(state.extended_driver_active){error_locked("UNCLOSED_EXTENDED_DRIVER_API");return 0;}
 if(!resources_finalize(state.resources)){error_locked(resources_error(state.resources));return 0;}
 if(!creator_finish(state.creators,0)){error_locked("CAPTURED_CREATOR_CLOSURE_UNPROVED");return 0;}state.creator_complete=1;
 state.authority=source_create((SourceLimits){MAX_GRAPHS,MAX_NODES},state.creators);if(!state.authority){error_locked("SOURCE_AUTHORITY_ALLOCATION_FAILED");return 0;}
 for(unsigned i=0;i<state.graph_count;i++)if(!source_register_graph(state.authority,state.graphs[i].graph,state.graphs[i].sequence)){error_locked(source_error(state.authority));return 0;}
 unsigned nodes=resources_count(state.resources);
 for(unsigned pass=0;pass<2;pass++)for(unsigned j=0;j<nodes;j++){
  const ResourceNode*n=resources_at(state.resources,j);if((n->original_node!=0)!=(pass!=0))continue;
  if(!source_add(state.authority,n)){error_locked(source_error(state.authority));return 0;}
 }
 if(!source_finish(state.authority)){error_locked(source_error(state.authority));return 0;}state.authority_complete=1;
 for(unsigned pass=0;pass<2;pass++)for(unsigned j=0;j<nodes;j++){
  const ResourceNode*n=resources_at(state.resources,j);if((n->original_node!=0)!=(pass!=0))continue;
  const SourceNodeInfo*a=source_find(state.authority,n->graph,n->node);if(!a){error_locked("SOURCE_AUTHORITY_ROW_MISSING");return 0;}if(!a->admitted)continue;
  if(!index_node(state.index,n->graph,n->node,n->original_graph,n->original_node,a->node_type==0)){error_locked(index_error(state.index));return 0;}
  if(!n->original_node){NumericEntry*e=numeric_slot(&state.graph_nodes,n->graph,0,1);if(!e){error_locked("GRAPH_BUDGET_MAP_ERROR");return 0;}e->value+=a->node_type==0;if(n->created_sequence>e->aux)e->aux=n->created_sequence;}
 }
 /* Graph budgets and latest original definition sequence use map values;
  * immutable graphID keys are never changed. */
 for(unsigned j=0;j<state.graph_count;j++){
  Graph*g=&state.graphs[j];NumericEntry*e=numeric_slot(&state.graph_nodes,g->graph,0,0);if(!e||!e->value){error_locked("EMPTY_OR_UNKNOWN_GRAPH");return 0;}if(e->aux>g->sequence){error_locked("GRAPH_MUTATED_AFTER_INSTANTIATION");return 0;}g->nodes=e->value;
 }
 state.expected=0;
 for(unsigned j=0;j<state.launch_count;j++){
  Launch*l=&state.launches[j];if(l->result||!l->driver_correlation||!l->context||l->context!=state.context_id){error_locked("INVALID_LOGICAL_LAUNCH");return 0;}
  if(l->runtime_correlation&&(l->runtime_correlation!=l->driver_correlation||l->runtime_entry>=l->driver_exit||l->driver_exit>=l->runtime_exit)){error_locked("UNCALIBRATED_RUNTIME_ALIAS");return 0;}
  if(l->graph_kind){NumericEntry*e=numeric_slot(&state.graph_nodes,l->graph,0,0);if(!e||!e->value){error_locked("GRAPH_BUDGET_MISSING");return 0;}l->nodes=e->value;}else l->nodes=1;
  if(l->driver_cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx){NumericEntry*e=numeric_slot(&state.extended_map,l->context,l->driver_correlation,1);if(!e||e->flags){error_locked("EXTENDED_ACTIVITY_INDEX_COLLISION_OR_QUOTA");return 0;}e->flags=1;e->value=j;}
  uint32_t id=index_launch(state.index,l->context,l->stream,l->graph_kind?l->graph:0,l->captured);
  if(id==INDEX_FAILURE||!index_alias(state.index,id,l->context,l->driver_correlation,1)||
    (l->runtime_correlation&&!index_alias(state.index,id,l->context,l->runtime_correlation,2))){error_locked(index_error(state.index));return 0;}
  if(!l->captured){if(l->nodes>MAX_KERNELS-state.expected){error_locked("EXECUTION_BUDGET_OVERFLOW");return 0;}state.expected+=l->nodes;}
 }
 /* A captured Ex source binding has exactly the same closed numeric frame as
  * its recorded zero-attribute launch. Native type calibration is external. */
 for(unsigned j=0;j<creator_frame_count(state.creators);j++){
  const CreatorFrame*f=creator_frame_at(state.creators,j);if(f->cbid!=CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx)continue;
  NumericEntry*e=numeric_slot(&state.extended_map,f->context_id,f->correlation_id,0);
  if(!e||e->flags!=1||e->value>=state.launch_count){error_locked("CAPTURED_EXTENDED_CREATOR_LAUNCH_MISSING_OR_REUSED");return 0;}
  Launch*l=&state.launches[e->value];if(!l->captured||l->graph_kind||l->driver_cbid!=f->cbid||l->driver_entry!=f->enter_sequence||l->driver_exit!=f->exit_sequence||l->thread!=f->thread_id||l->stream!=f->stream_id||f->derived_type!=0||!f->closed||f->status||!f->node_id){error_locked("CAPTURED_EXTENDED_CREATOR_LAUNCH_MISMATCH");return 0;}e->flags|=2;
 }
 for(unsigned j=0;j<state.launch_count;j++){Launch*l=&state.launches[j];if(l->driver_cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx&&l->captured){NumericEntry*e=numeric_slot(&state.extended_map,l->context,l->driver_correlation,0);if(!e||e->flags!=3){error_locked("CAPTURED_EXTENDED_SOURCE_FRAME_UNPROVED");return 0;}}}
 for(unsigned j=0;j<state.kernel_count;j++){
  Kernel*k=&state.kernels[j];if(k->grid<=0){error_locked("INVALID_GRID_ID");return 0;}
  NumericEntry*extended=NULL;int source_captured=0;
  if(k->graph){
   const SourceNodeInfo*source=source_find(state.authority,k->graph,k->node);
   if(source&&source->admitted){const CreatorFrame*f=creator_find(state.creators,source->source_graph_id,source->source_node_id);if(f&&f->cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx){extended=numeric_slot(&state.extended_map,f->context_id,f->correlation_id,0);source_captured=1;if(f->context_id!=k->context){error_locked("EXTENDED_GRAPH_ACTIVITY_CONTEXT_MISMATCH");return 0;}}}
  }else extended=numeric_slot(&state.extended_map,k->context,k->correlation,0);
  if(state.extended_map.failed){error_locked("EXTENDED_ACTIVITY_INDEX_LOOKUP_FAILED");return 0;}
  if(source_captured&&!extended){error_locked("EXTENDED_GRAPH_SOURCE_CONFIG_MISSING");return 0;}
  if(extended){if(!(extended->flags&1)||extended->value>=state.launch_count){error_locked("EXTENDED_ACTIVITY_INDEX_INVALID");return 0;}Launch*l=&state.launches[extended->value];
   if(l->captured!=source_captured||l->graph_kind||(source_captured?(!k->graph||!k->node||extended->flags!=3):(k->graph||k->node))||!l->driver_entry||l->driver_entry>=l->driver_exit||k->grid_dims[0]<=0||k->grid_dims[1]<=0||k->grid_dims[2]<=0||k->block_dims[0]<=0||k->block_dims[1]<=0||k->block_dims[2]<=0){error_locked("EXTENDED_KERNEL_ACTIVITY_IDENTITY_OR_CONFIG");return 0;}
   for(unsigned axis=0;axis<3;axis++){if((uint32_t)k->grid_dims[axis]!=l->config.grid[axis]||(uint32_t)k->block_dims[axis]!=l->config.block[axis]){error_locked("EXTENDED_KERNEL_ACTIVITY_CONFIG_MISMATCH");return 0;}}if(k->shared<0||(uint32_t)k->shared!=l->config.shared){error_locked("EXTENDED_KERNEL_ACTIVITY_CONFIG_MISMATCH");return 0;}
  }
  IndexedKernel x={k->start,k->end,k->node,(uint64_t)k->grid,k->context,k->stream,k->correlation,k->graph,k->device};
  if(!index_kernel(state.index,&x)){error_locked(index_error(state.index));return 0;}
 }
 if(!index_finish(state.index,state.first_cuda,state.final_sync,&state.union_ns)){error_locked(index_error(state.index));return 0;}
 if(state.expected!=state.kernel_count){error_locked("EXECUTION_BUDGET_MISMATCH");return 0;}
 return 1;
}
typedef struct{uint64_t start,end;}ModelInterval;
static int model_interval_order(const void*a,const void*b){const ModelInterval*x=a,*y=b;return x->start<y->start?-1:x->start>y->start?1:0;}
static int model_union(void){
 if(state.stage_count!=9||state.value_count!=1){error_locked("MODEL_TAIL_PHASE_UNPROVED");return 0;}
 uint64_t left_seq=state.stages[3].sequence,right_seq=state.stages[4].sequence;Launch*late=NULL;
 for(unsigned j=0;j<state.launch_count;j++){Launch*l=&state.launches[j];if(l->captured||l->driver_exit<=left_seq||l->driver_exit>=right_seq)continue;if(late||l->graph_kind||l->runtime_correlation||l->driver_cbid!=CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||l->driver_exit>=state.values[0].sequence){error_locked("LATE_DIAGNOSTIC_LAUNCH_UNPROVED");return 0;}late=l;}
 if(!late){error_locked("LATE_DIAGNOSTIC_LAUNCH_MISSING");return 0;}
 state.diagnostic_context=late->context;state.diagnostic_correlation=late->correlation;unsigned diagnostic_count=0,count=0;ModelInterval*intervals=calloc(state.kernel_count,sizeof(*intervals));if(!intervals){error_locked("MODEL_UNION_ALLOCATION_FAILED");return 0;}
 for(unsigned j=0;j<state.kernel_count;j++){Kernel*k=&state.kernels[j];if(k->context==late->context&&k->correlation==late->correlation){diagnostic_count++;if(k->graph||k->node||k->start<state.stages[3].timestamp||k->end>state.values[0].timestamp){free(intervals);error_locked("LATE_DIAGNOSTIC_KERNEL_UNPROVED");return 0;}state.diagnostic_union_ns=k->end-k->start;}else intervals[count++]=(ModelInterval){k->start,k->end};}
 if(diagnostic_count!=1||!count){free(intervals);error_locked("MODEL_DIAGNOSTIC_COUNTS_UNPROVED");return 0;}
 qsort(intervals,count,sizeof(*intervals),model_interval_order);uint64_t left=intervals[0].start,right=intervals[0].end,total=0;
 for(unsigned j=1;j<count;j++){ModelInterval*x=&intervals[j];if(x->start<=right){if(x->end>right)right=x->end;}else{if(UINT64_MAX-total<right-left){free(intervals);error_locked("MODEL_UNION_OVERFLOW");return 0;}total+=right-left;left=x->start;right=x->end;}}
 if(UINT64_MAX-total<right-left){free(intervals);error_locked("MODEL_UNION_OVERFLOW");return 0;}state.model_union_ns=total+right-left;free(intervals);
 if(UINT64_MAX-state.model_union_ns<state.diagnostic_union_ns||state.model_union_ns+state.diagnostic_union_ns<state.union_ns){error_locked("MODEL_UNION_OVERLAP_INVALID");return 0;}state.overlap_ns=state.model_union_ns+state.diagnostic_union_ns-state.union_ns;return 1;
}
int capture_finish(void){
 pthread_mutex_lock(&state.mutex);if(state.finished){error_locked("DUPLICATE_FINALIZE");pthread_mutex_unlock(&state.mutex);return 0;}state.finishing=1;state.pre_flush_kernels=state.kernel_count;state.pre_flush_returned=state.returned;pthread_mutex_unlock(&state.mutex);
 if(state.started){
  int normal=ok(cuptiActivityFlushAll(0),"NORMAL_FLUSH_FAILED");state.final_drop_reads[0]=drop_read();
  pthread_mutex_lock(&state.mutex);state.post_normal_kernels=state.kernel_count;state.post_normal_returned=state.returned;pthread_mutex_unlock(&state.mutex);
  int forced=ok(cuptiActivityFlushAll(CUPTI_ACTIVITY_FLAG_FLUSH_FORCED),"FORCED_FLUSH_FAILED");state.final_drop_reads[1]=drop_read();
  ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL),"DISABLE_KERNEL_FAILED");ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_DRIVER),"DISABLE_DRIVER_FAILED");ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_RUNTIME),"DISABLE_RUNTIME_FAILED");
  int terminal=ok(cuptiActivityFlushAll(CUPTI_ACTIVITY_FLAG_FLUSH_FORCED),"TERMINAL_FLUSH_FAILED");state.final_drop_reads[2]=drop_read();state.flush_confirmed=normal&&forced&&terminal;
 }
 pthread_mutex_lock(&state.mutex);
 /* Retain one subscriber as a process-tail guard. Any later host enqueue makes
  * the actual root-observed process exit nonzero, invalidating this receipt. */
 while(state.active_callbacks)pthread_cond_wait(&state.drained,&state.mutex);
 atomic_store(&state.post_close_guard,1);pthread_mutex_unlock(&state.mutex);
 finalizer_logging=1;state.finish=timestamp();finalizer_logging=0;state.mono_finish=monotonic_ns();pthread_mutex_lock(&state.mutex);
 if(!diagnostic_ok())error_locked("DIAGNOSTIC_JOURNAL_INCOMPLETE");
 if(!state.process_scope||state.scope_monotonic>state.mono_start)error_locked("PROCESS_SCOPE_NOT_PROVED_BEFORE_CUDA");
 if(state.outstanding)error_locked("OUTSTANDING_ACTIVITY_BUFFERS");
 if(state.dropped)error_locked("ACTIVITY_RECORDS_DROPPED");
 if(state.driver_shutdown_status!=CUDA_ERROR_DEINITIALIZED||state.reference_count!=4||!state.atexit_registered)error_locked("NATIVE_SHUTDOWN_REFERENCE_CLOSURE_UNPROVED");
 if(state.context_created!=1||state.context_destroyed!=1)error_locked("CONTEXT_RESOURCE_LIFECYCLE_UNPROVED");
 if(state.python_status||!state.main_returned||state.stage_count!=9||state.value_count!=1)error_locked("NATIVE_TAIL_LIFECYCLE_UNPROVED");
 if(state.first_cuda<state.start||!state.first_cuda||state.final_sync<state.first_cuda)error_locked("INVALID_CAPTURE_WINDOW");
 if(state.mono_finish<state.mono_start||state.mono_finish-state.mono_start>900000000000ull)error_locked("COLLECTOR_DEADLINE_EXCEEDED");
 if(state.runtime_entries!=state.runtime_exits||runtime_frame.active||state.runtime_version!=12080)error_locked("RUNTIME_PATH_UNPROVED");
 int indexed=build_index();if(indexed)indexed=model_union();
 if(state.stage_count==9&&state.value_count==1&&state.reference_count==4){
  if(!(state.references[0].sequence<state.stages[0].sequence&&state.stages[0].sequence<state.references[1].sequence&&state.references[1].sequence<state.stages[1].sequence&&state.stages[4].sequence<state.references[2].sequence&&state.references[2].sequence<state.references[3].sequence&&state.references[3].sequence<state.stages[5].sequence))error_locked("OBSERVER_REFERENCE_PHASE_UNPROVED");
  if(!(state.stages[1].sequence<state.registration.sequence&&state.registration.sequence<state.stages[2].sequence))error_locked("ATEXIT_REGISTRATION_PHASE_UNPROVED");
  if(state.final_sync<state.stages[7].timestamp||state.final_sync>state.stages[8].timestamp)error_locked("DRIVER_SHUTDOWN_CLOCK_PHASE_UNPROVED");
  unsigned late_calls=0,late_events=0;Launch*late=NULL;
  for(unsigned i=0;i<state.launch_count;i++){Launch*l=&state.launches[i];if(l->driver_exit>state.stages[3].sequence&&l->driver_exit<state.values[0].sequence){late_calls++;late=l;}}
  if(late_calls==1){
   if(late->graph_kind||late->captured||late->runtime_correlation||late->driver_cbid!=CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel)error_locked("FIXED_LATE_DIAGNOSTIC_ENQUEUE_UNPROVED");
   for(unsigned j=0;j<state.kernel_count;j++){Kernel*k=&state.kernels[j];if(k->context==late->context&&k->correlation==late->driver_correlation){late_events++;if(k->start<state.stages[3].timestamp||k->end>state.values[0].timestamp)error_locked("LATE_DIAGNOSTIC_COMPLETION_UNPROVED");}}
  }
  if(late_calls!=1||late_events!=1)error_locked("ONE_FIXED_LATE_DIAGNOSTIC_REQUIRED");
 }
 state.complete=indexed&&state.started&&state.exclusive&&!state.error_count&&!state.dropped&&!state.outstanding;state.passed=state.complete;state.finished=1;pthread_mutex_unlock(&state.mutex);return state.passed;
}
static void json_bool(FILE*f,int value){fputs(value?"true":"false",f);}
int capture_write(FILE*f){
 if(!diagnostic_ok()){state.write_error=1;state.passed=state.complete=0;return 0;}
 if(!state.finished){capture_error("WRITE_BEFORE_FINALIZE");return 0;}
 fprintf(f,"{\"schema_version\":\"tulshe-cupti-indexed-maya-source-gpu0-extended-v4\",\"mode\":\"%s\",\"build_id\":\"%s\",\"source_sha256\":\"%s\",\"sdk_verified_sha256\":\"%s\",\"crt_supplement_sha256\":\"%s\",\"runtime_image_digest\":\"sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6\",",state.mode,CAPTURE_BUILD_ID,CAPTURE_SOURCE_SHA256,CAPTURE_SDK_SHA256,CAPTURE_CRT_SHA256);
 fprintf(f,"\"process_scope\":{\"tsync_applied\":%s,\"private_pid1_single_tgid_before_cuda\":%s,\"separate_processes_forbidden\":%s,\"exec_forbidden\":%s,\"clone3_fallback_enosys\":%s,\"seccomp_mode\":2,\"no_new_privs\":true,\"applied_monotonic_ns\":%"PRIu64",\"pid_namespace_inode\":%"PRIu64"},",state.process_scope?"true":"false",state.process_scope?"true":"false",state.process_scope?"true":"false",state.process_scope?"true":"false",state.process_scope?"true":"false",state.scope_monotonic,state.pid_namespace_inode);
 fprintf(f,"\"request\":{\"input_sha256\":\"%s\",\"assets_sha256\":\"%s\",\"poison_sha256\":\"%s\",\"input_size_bytes\":%"PRIu64",\"stock_source_adapter_sha256\":\"%s\",\"envelope_fields\":[\"body\",\"gpu_uuid\"],\"input_sealed_before_cuda\":true},",state.input_sha,state.assets_sha,state.poison_sha,state.input_size,CAPTURE_ADAPTER_SHA256);
 fprintf(f,"\"sdk\":{\"cupti_package\":\"12.8.90\",\"runtime_package\":\"12.8.90\",\"header_api_version\":%u,\"loaded_api_version\":%u},",CUPTI_API_VERSION,state.cupti_version);
 fprintf(f,"\"runtime_api\":{\"version\":%d,\"entry_callbacks\":%u,\"exit_callbacks\":%u},",state.runtime_version,state.runtime_entries,state.runtime_exits);
 fprintf(f,"\"hardware\":{\"gpu_uuid\":\"%s\",\"physical_device\":0,\"logical_device\":0,\"device_observed\":%s,\"driver_version\":%d,\"compute_major\":%d,\"compute_minor\":%d},\"process_id\":%ld,",state.uuid,state.driver>0?"true":"false",state.driver,state.major,state.minor,(long)getpid());
 fprintf(f,"\"expected_kernel_executions\":%u,\"observed_kernel_events\":%u,",state.expected,state.kernel_count);
 fprintf(f,"\"lifecycle\":{\"clock\":\"cupti-nanoseconds\",\"collector_start_ns\":%"PRIu64",\"first_cuda_ns\":%"PRIu64",\"driver_shutdown_ns\":%"PRIu64",\"collector_finish_ns\":%"PRIu64",\"monotonic_start_ns\":%"PRIu64",\"monotonic_finish_ns\":%"PRIu64",\"collector_started_before_cuda\":",state.start,state.first_cuda,state.final_sync,state.finish,state.mono_start,state.mono_finish);json_bool(f,state.started&&state.first_cuda>=state.start);fputs(",\"driver_shutdown_observed\":",f);json_bool(f,state.driver_shutdown_status==CUDA_ERROR_DEINITIALIZED);fputs(",\"final_flush_confirmed\":",f);json_bool(f,state.flush_confirmed&&!state.outstanding);fputs(",\"subscriber_exclusive\":",f);json_bool(f,state.exclusive);fputs(",\"cancelled\":",f);json_bool(f,state.cancelled);fputs(",\"write_error\":false},",f);
 unsigned retains=0,releases=0;for(unsigned i=0;i<state.reference_count;i++){retains+=state.references[i].retained!=0;releases+=state.references[i].retained==0;}
 fprintf(f,"\"closing\":{\"python_status\":%d,\"main_returned\":%s,\"observer_primary_retains\":%u,\"observer_primary_releases\":%u,\"observer_references_outstanding\":%u,\"runtime_owned_references_modified\":false,\"primary_reset_attempted\":false,\"driver_probe_api\":\"cuCtxGetCurrent\",\"driver_probe_status\":%d,\"expected_driver_shutdown_status\":4,\"post_close_launch_guard\":%s,\"context_id\":%u,\"contexts_created\":%u,\"contexts_destroyed\":%u},",state.python_status,state.main_returned?"true":"false",retains,releases,retains-releases,state.driver_shutdown_status,atomic_load(&state.post_close_guard)?"true":"false",state.context_id,state.context_created,state.context_destroyed);
 fprintf(f,"\"atexit_registration\":{\"ordinary_registration\":%s,\"after_python_main\":true,\"sequence\":%"PRIu64",\"timestamp_ns\":%"PRIu64"},",state.atexit_registered?"true":"false",state.registration.sequence,state.registration.timestamp);
 fputs("\"observer_references\":[",f);for(unsigned i=0;i<state.reference_count;i++){Reference*x=&state.references[i];fprintf(f,"%s{\"owner_id\":%u,\"operation\":\"%s\",\"status\":%d,\"sequence\":%"PRIu64",\"timestamp_ns\":%"PRIu64"}",i?",":"",x->owner,x->retained?"retain":"release",x->status,x->sequence,x->timestamp);}fputs("],",f);
 fputs("\"stages\":[",f);for(unsigned i=0;i<state.stage_count;i++){Stage*s=&state.stages[i];fprintf(f,"%s{\"stage\":%u,\"sequence\":%"PRIu64",\"timestamp_ns\":%"PRIu64"}",i?",":"",s->stage,s->sequence,s->timestamp);}fputs("],\"values\":[",f);for(unsigned i=0;i<state.value_count;i++){Value*v=&state.values[i];fprintf(f,"%s{\"slot\":%u,\"sequence\":%"PRIu64",\"timestamp_ns\":%"PRIu64",\"expected\":%"PRIu64",\"observed\":%"PRIu64"}",i?",":"",v->slot,v->sequence,v->timestamp,v->expected,v->observed);}fputs("],",f);
 fprintf(f,"\"buffers\":{\"pool_count\":%u,\"buffer_bytes\":%u,\"requested\":%u,\"handed_out\":%u,\"returned\":%u,\"outstanding\":%u,\"denied\":%u,\"completion_callbacks\":%u},",POOL_COUNT,BUFFER_BYTES,state.requests,state.handed,state.returned,state.outstanding,state.denied,state.callbacks);
 fprintf(f,"\"dropped_total\":%"PRIu64",\"drop_reads\":[",state.dropped);for(unsigned i=0;i<state.drop_count;i++)fprintf(f,"%s{\"ordinal\":%u,\"context_id\":0,\"stream_id\":0,\"status\":%d,\"value\":%"PRIu64"}",i?",":"",i,state.drops[i].status,state.drops[i].value);fputs("],",f);
 fputs("\"buffer_completions\":[",f);for(unsigned i=0;i<state.returned&&i<MAX_DROPS;i++)fprintf(f,"%s{\"ordinal\":%u,\"context_id\":0,\"stream_id\":0,\"drop_read_ordinal\":%u,\"valid_bytes\":%"PRIu64"}",i?",":"",i,state.completions[i].drop_read,state.completions[i].valid);fputs("],",f);
 fprintf(f,"\"final_drop_read_ordinals\":[%u,%u,%u],",state.final_drop_reads[0],state.final_drop_reads[1],state.final_drop_reads[2]);
 fprintf(f,"\"tail_flush\":{\"kernel_events_before\":%u,\"returned_before\":%u,\"kernel_events_after_normal\":%u,\"returned_after_normal\":%u},",state.pre_flush_kernels,state.pre_flush_returned,state.post_normal_kernels,state.post_normal_returned);
 fputs("\"api_results\":[",f);for(unsigned i=0;i<state.api_count;i++){ApiResult*a=&state.api[i];fprintf(f,"%s{\"operation\":\"%s\",\"calls\":%"PRIu64",\"failures\":%"PRIu64",\"last_status\":%d}",i?",":"",a->operation,a->calls,a->failures,a->last_status);}fputs("],",f);
 fprintf(f,"\"invalid_records\":%u,\"zero_timestamps\":%u,\"parser_errors\":%u,\"unknown_activity_kinds\":%u,\"late_launches\":%u,\"unsupported_launch_modes\":%u,",state.invalid,state.zero_timestamps,state.parser_errors,state.unknown_kinds,state.late_launches,state.unsupported);
 fputs("\"unknown_activity_kind_values\":[",f);for(unsigned i=0;i<state.unknown_kind_count;i++)fprintf(f,"%s%u",i?",":"",state.unknown_kind_values[i]);fputs("],",f);
 fputs("\"errors\":[",f);for(unsigned i=0;i<state.error_count;i++)fprintf(f,"%s\"%s\"",i?",":"",state.errors[i]);fputs("],\"kernels\":[",f);
 for(unsigned i=0;i<state.kernel_count;i++){Kernel*k=&state.kernels[i];fprintf(f,"%s{\"start_ns\":%"PRIu64",\"end_ns\":%"PRIu64",\"device_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"correlation_id\":%u,\"graph_id\":%u,\"graph_node_id\":%"PRIu64",\"grid_id\":%"PRId64",\"execution_config\":{\"grid\":[%d,%d,%d],\"block\":[%d,%d,%d],\"shared_memory_bytes\":%d}}",i?",":"",k->start,k->end,k->device,k->context,k->stream,k->correlation,k->graph,k->node,k->grid,k->grid_dims[0],k->grid_dims[1],k->grid_dims[2],k->block_dims[0],k->block_dims[1],k->block_dims[2],k->shared);}fputs("],\"launches\":[",f);
 for(unsigned i=0;i<state.launch_count;i++){Launch*l=&state.launches[i];fprintf(f,"%s{\"kind\":\"%s\",\"correlation_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"graph_id\":%u,\"graph_exec_id\":%u,\"expected_nodes\":%u,\"capture_active\":%s,\"result\":%d,\"runtime_correlation_id\":%u,\"driver_correlation_id\":%u,\"runtime_cbid\":%u,\"driver_cbid\":%u,\"runtime_entry_sequence\":%"PRIu64",\"runtime_exit_sequence\":%"PRIu64",\"driver_exit_sequence\":%"PRIu64",\"host_thread_id\":%u,\"driver_entry_sequence\":%"PRIu64",\"runtime_result\":",i?",":"",l->graph_kind?"graph":"kernel",l->correlation,l->context,l->stream,l->graph,l->executable,l->nodes,l->captured?"true":"false",l->result,l->runtime_correlation,l->driver_correlation,l->runtime_cbid,l->driver_cbid,l->runtime_entry,l->runtime_exit,l->driver_exit,l->thread,l->driver_entry);if(l->runtime_correlation)fprintf(f,"%d",l->runtime_result);else fputs("null",f);fputs(",\"launch_config\":",f);if(l->driver_cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx)fprintf(f,"{\"grid\":[%u,%u,%u],\"block\":[%u,%u,%u],\"shared_memory_bytes\":%u,\"attribute_count\":0}",l->config.grid[0],l->config.grid[1],l->config.grid[2],l->config.block[0],l->config.block[1],l->config.block[2],l->config.shared);else fputs("null",f);fputs("}",f);}fputs("],\"graph_nodes\":[",f);
 unsigned count=resources_count(state.resources);for(unsigned i=0;i<count;i++){const ResourceNode*n=resources_at(state.resources,i);const SourceNodeInfo*a=source_find(state.authority,n->graph,n->node);fprintf(f,"%s{\"graph_id\":%u,\"node_id\":%"PRIu64",\"original_graph_id\":%u,\"original_node_id\":%"PRIu64",\"raw_created_node_type\":%u,\"node_type\":",i?",":"",n->graph,n->node,n->original_graph,n->original_node,n->type);if(a&&a->admitted)fprintf(f,"%d",a->node_type);else fputs("null",f);fprintf(f,",\"created_sequence\":%"PRIu64",\"cloned_sequence\":%"PRIu64",\"source_graph_id\":%u,\"source_node_id\":%"PRIu64",\"source_budget_admitted\":%s,\"type_authority\":\"%s\"}",n->created_sequence,n->cloned_sequence,a?a->source_graph_id:0,a?a->source_node_id:0,a&&a->admitted?"true":"false",a&&a->admitted?(n->original_node?"historical_creator_source_clone":"closed_captured_creator"):"unassigned_resource_only");}fputs("],\"graph_instantiations\":[",f);
 for(unsigned i=0;i<state.graph_count;i++){Graph*g=&state.graphs[i];fprintf(f,"%s{\"graph_id\":%u,\"graph_exec_id\":%u,\"flags\":%"PRIu64",\"result\":%d,\"sequence\":%"PRIu64",\"expected_nodes\":%u}",i?",":"",g->graph,g->id,g->flags,g->result,g->sequence,g->nodes);}fputs("],",f);
 fprintf(f,"\"excluded_memcpy_activity_records\":%u,",state.excluded_memcpy_activity_records);
 fputs("\"node_type_policy\":\"closed_captured_driver_creators_plus_historical_source_clones\",\"copy_activity_collected\":false,\"copy_intervals_excluded_from_kernel_union\":true,\"raw_resource_observations\":[",f);
 for(unsigned i=0;i<state.raw_resource_count;i++){RawResource*x=&state.raw_resources[i];fprintf(f,"%s{\"callback_id\":%u,\"graph_id\":%u,\"node_id\":%"PRIu64",\"original_node_id\":%"PRIu64",\"host_thread_id\":%u,\"sequence\":%"PRIu64",\"driver_origin_cbid\":%u,\"driver_origin_correlation_id\":%u,\"raw_node_type\":",i?",":"",x->cbid,x->graph,x->node,x->original,x->thread,x->sequence,x->origin_cbid,x->origin_correlation);if(x->cbid==12||x->cbid==13||x->cbid==20)fprintf(f,"%u}",x->raw_type);else fputs("null}",f);}fputs("],\"creator_provenance\":{\"policy\":\"captured_driver_307_652_kernel_281_memcpy_216_memset\",\"requires_external_native_calibration\":true,\"require_driver_queries\":false,",f);
 fprintf(f,"\"complete\":%s,\"frame_count\":%u,\"binding_count\":%u,\"probes\":%"PRIu64",\"memory_bytes\":%zu,\"error\":",state.creator_complete?"true":"false",creator_frame_count(state.creators),creator_binding_count(state.creators),creator_probes(state.creators),creator_memory(state.creators));const char*ce=creator_error(state.creators);if(ce)fprintf(f,"\"%s\"",ce);else fputs("null",f);fputs(",\"frames\":[",f);
 for(unsigned i=0;i<creator_frame_count(state.creators);i++){const CreatorFrame*x=creator_frame_at(state.creators,i);fprintf(f,"%s{\"host_thread_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"correlation_id\":%u,\"driver_cbid\":%u,\"capture_active\":%u,\"enter_sequence\":%"PRIu64",\"created_sequence\":%"PRIu64",\"exit_sequence\":%"PRIu64",\"graph_id\":%u,\"node_id\":%"PRIu64",\"raw_callback_node_type\":%u,\"derived_node_type\":%u,\"status\":%d,\"closed\":%u,\"query_checks\":%u,\"last_query_sequence\":%"PRIu64"}",i?",":"",x->thread_id,x->context_id,x->stream_id,x->correlation_id,x->cbid,x->capture_active,x->enter_sequence,x->created_sequence,x->exit_sequence,x->graph_id,x->node_id,x->raw_callback_type,x->derived_type,x->status,x->closed,x->query_checks,x->last_query_sequence);}fputs("]},",f);
 fprintf(f,"\"source_authority\":{\"complete\":%s,\"source_graphs\":%u,\"resource_nodes\":%u,\"probes\":%"PRIu64",\"memory_bytes\":%zu,\"error\":",state.authority_complete?"true":"false",source_graph_count(state.authority),source_node_count(state.authority),source_probes(state.authority),source_memory(state.authority));const char*se=source_error(state.authority);if(se)fprintf(f,"\"%s\"",se);else fputs("null",f);fputs("},",f);
 fprintf(f,"\"index\":{\"qualified\":%s,\"kernel_union_ns\":",state.complete?"true":"false");if(state.complete)fprintf(f,"%"PRIu64,state.union_ns);else fputs("null",f);fprintf(f,",\"logical_launches\":%u,\"probes\":%"PRIu64",\"memory_bytes\":%zu,\"error\":",state.launch_count,index_probes(state.index),index_memory(state.index));const char*e=index_error(state.index);if(e)fprintf(f,"\"%s\"",e);else fputs("null",f);fputs("},\"model_attribution\":{\"model_kernel_union_ns\":",f);if(state.complete)fprintf(f,"%"PRIu64,state.model_union_ns);else fputs("null",f);fputs(",\"diagnostic_kernel_union_ns\":",f);if(state.complete)fprintf(f,"%"PRIu64,state.diagnostic_union_ns);else fputs("null",f);fputs(",\"overlap_ns\":",f);if(state.complete)fprintf(f,"%"PRIu64,state.overlap_ns);else fputs("null",f);fprintf(f,",\"diagnostic_context_id\":%u,\"diagnostic_correlation_id\":%u,\"diagnostic_kernel_events\":%u,\"known_model_additions_assumed\":false,\"whole_process_gpu_child_scope_qualified\":false},",state.diagnostic_context,state.diagnostic_correlation,state.complete?1u:0u);fputs("\"supported_host_kernel_trace_complete\":",f);json_bool(f,state.complete);fputs(",\"full_request_kernel_time_established\":false,\"model_request_qualified\":false,\"total_physical_gpu_work_established\":false,\"scope\":\"maya_application_host_kernel_union\"}\n",f);
 if(ferror(f)||fflush(f)){state.write_error=1;state.passed=state.complete=0;return 0;}return 1;
}
