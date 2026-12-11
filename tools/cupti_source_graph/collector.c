#define _GNU_SOURCE
#include "collector.h"
#include "build_pins.h"
#include "diagnostic.h"
#include "request_index.h"
#include "resource_nodes.h"
#include "numeric_map.h"
#include "creator_provenance.h"
#include <cupti_driver_cbid.h>
#include <cupti_runtime_cbid.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <stdatomic.h>

#define POOL_COUNT 8u
#define BUFFER_BYTES (4u * 1024u * 1024u)
#define MAX_KERNELS 32u
#define MAX_LAUNCHES 32u
#define MAX_NODES 32u
#define MAX_GRAPHS 8u
#define MAX_STREAMS 16u
#define MAX_DROPS 64u
#define MAX_ERRORS 64u
#define MAX_API_RESULTS 128u

typedef struct { uint64_t start,end,node; int64_t grid; uint32_t device,context,stream,correlation,graph; } Kernel;
typedef struct { int graph_kind,captured,result; uint32_t correlation,context,stream,graph,executable,nodes,runtime_correlation,driver_correlation,runtime_cbid,driver_cbid; uint64_t runtime_entry,runtime_exit,driver_exit; } Launch;
typedef struct {uint32_t stage;uint64_t sequence,timestamp;} Stage;
typedef struct {uint64_t start,end,bytes,node,count;uint32_t kind,src,dst,flags,device,context,stream,correlation,runtime_correlation,graph;} Copy;
typedef struct {uint32_t cbid,correlation,context,stream,kind;uint64_t bytes,sequence;int captured,result;} CopyCall;
typedef struct {uint32_t slot;uint64_t sequence,timestamp,expected,observed;} Value;
typedef struct { CUgraphExec executable; uint32_t graph,id,nodes; uint64_t flags,sequence;int result;} Graph;
typedef struct { CUstream stream; int active; } Stream;
typedef struct { uint64_t value; int status; } Drop;
typedef struct { unsigned drop_read; uint64_t valid; } Completion;
typedef struct {const char *operation;uint64_t calls,failures;int last_status;} ApiResult;
typedef struct {CUgraph graph_handle;CUgraphNode handle;uint32_t graph;uint64_t node,original,created,cloned,destroyed;int known,type;uint64_t query_sequence;} TypedNode;
typedef struct {CUgraph graph_handle;CUgraphNode handle;uint32_t cbid,raw_type,graph,thread;uint64_t node,original,sequence;} RawNodeEvent;
typedef struct {uint32_t graph,cbid,snapshot,thread;uint64_t node,sequence,timestamp;int status,type,matched;} TypeQuery;
typedef struct {unsigned ordinal,nodes,queried,derived,unassigned;uint64_t begin_sequence,end_sequence,begin_timestamp,end_timestamp;int complete;} TypeSnapshot;
typedef struct {int active,family,driver_capture_seen;uint32_t cbid,correlation,driver_index;uint64_t entry;} RuntimeFrame;
static _Thread_local RuntimeFrame runtime_frame;
static _Thread_local int finalizer_logging;
static _Thread_local unsigned callback_depth,type_query_origin;
static void runtime_callback(CUpti_CallbackId,const CUpti_CallbackData*,uint64_t);
static struct {
 pthread_mutex_t mutex;pthread_cond_t drained;unsigned active_callbacks;
 const char *mode; unsigned expected,cupti_version;
 CUpti_SubscriberHandle subscriber; int subscribed,exclusive,started,finishing,finished,synchronized;
 int driver,major,minor,write_error,flush_confirmed,cancelled;atomic_int post_close_guard;
 int python_status,main_returned,retained,reset,released,inactive,main_sync,late_sync,driver_shutdown_status;
 unsigned stage_count,value_count,context_created,context_destroyed,context_id;
 unsigned copy_count,copy_call_count,counter_a,counter_b,counters_set,control_graph,control_exec;
 uint64_t node_a,node_copy,node_b,graph_sequence,graph_timestamp,counter_sequence,counter_timestamp;
 Copy copies[32];CopyCall copy_calls[16];
 TypedNode typed_nodes[32];RawNodeEvent node_events[160];TypeQuery type_queries[256];TypeSnapshot type_snapshots[4];
 unsigned typed_count,node_event_count,type_query_count,type_snapshot_count,main_thread;
 CreatorProvenance*creator;int creator_complete;CUgraphNode source_handles[3];
 Stage stages[9];Value values[5];ResourceNodes*resources;RequestIndex*index;NumericMap exec_map,stream_map,graph_nodes;
 unsigned final_drop_reads[3];
 unsigned pre_flush_kernels,pre_flush_returned,post_normal_kernels,post_normal_returned;
 char uuid[64];
 uint64_t start,first_cuda,final_sync,finish,mono_start,mono_finish,dropped;
 unsigned requests,handed,returned,denied,outstanding,callbacks,invalid,zero_timestamps,parser_errors,unknown_kinds;
 unsigned kernel_count,launch_count,graph_count,drop_count,error_count,late_launches,unsupported,api_count;
 void *pool[POOL_COUNT]; unsigned busy[POOL_COUNT];
 Kernel kernels[MAX_KERNELS]; Launch launches[MAX_LAUNCHES];
 Graph graphs[MAX_GRAPHS]; Drop drops[MAX_DROPS]; Completion completions[MAX_DROPS]; const char *errors[MAX_ERRORS];ApiResult api[MAX_API_RESULTS];
 int complete,passed,runtime_version; uint64_t union_ns,callback_sequence; unsigned runtime_entries,runtime_exits;
 unsigned instantiate_calls; unsigned long long instantiate_flags; int instantiate_result;
} state = {.mutex=PTHREAD_MUTEX_INITIALIZER,.drained=PTHREAD_COND_INITIALIZER};

static uint64_t monotonic_ns(void) { struct timespec t; if(clock_gettime(CLOCK_MONOTONIC,&t)) return 0; return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec; }
static void error_locked(const char *code) {
 state.complete=state.passed=0;
 for(unsigned i=0;i<state.error_count;i++) if(!strcmp(state.errors[i],code)) return;
 diagnostic_collector_error(code,state.error_count==0);
 if(state.error_count<MAX_ERRORS) state.errors[state.error_count++]=code;
 else state.unsupported++;
}
void capture_error(const char *code) { pthread_mutex_lock(&state.mutex);if(atomic_load(&state.post_close_guard)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,75,0,0);_exit(75);}if(!strcmp(code,"CALIBRATION_INTERRUPTED")||!strcmp(code,"CONTROL_INTERRUPTED"))state.cancelled=1;error_locked(code);pthread_mutex_unlock(&state.mutex); }
static void api_locked(const char *operation,CUptiResult r){
 if(atomic_load(&state.post_close_guard)&&!finalizer_logging){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}
 unsigned i;for(i=0;i<state.api_count;i++)if(!strcmp(state.api[i].operation,operation))break;
 if(i==state.api_count){if(i==MAX_API_RESULTS){error_locked("API_RESULT_LEDGER_OVERFLOW");return;}state.api_count++;state.api[i].operation=operation;}
 ApiResult*a=&state.api[i];if(a->calls==UINT64_MAX){error_locked("API_COUNT_OVERFLOW");return;}a->calls++;a->last_status=(int)r;if(r!=CUPTI_SUCCESS){a->failures++;diagnostic_api_error(operation,(int)r);}
}
static int ok(CUptiResult r,const char *code) {pthread_mutex_lock(&state.mutex);api_locked(code,r);if(r!=CUPTI_SUCCESS)error_locked(code);pthread_mutex_unlock(&state.mutex);return r==CUPTI_SUCCESS;}
int capture_driver_result(const char*operation,int status){return ok((CUptiResult)status,operation);}
static uint64_t timestamp(void) { uint64_t result=0; if(!ok(cuptiGetTimestamp(&result),"TIMESTAMP_ERROR")) return 0; return result; }
void capture_cuda_error(const char *operation,int status) {if(status){diagnostic_api_error(operation,status);capture_error("CUDA_API_ERROR");}}
void capture_hardware(const char *uuid,int driver,int major,int minor) { snprintf(state.uuid,sizeof(state.uuid),"%s",uuid); state.driver=driver; state.major=major; state.minor=minor; }

void capture_first_cuda(void) { state.first_cuda=timestamp(); }
void capture_final_sync(int confirmed) { state.synchronized=confirmed; state.final_sync=timestamp(); if(!confirmed) capture_error("CUDA_SYNC_UNCONFIRMED"); }
static TypedNode*typed_id(uint32_t graph,uint64_t node){for(unsigned i=0;i<state.typed_count;i++)if(state.typed_nodes[i].graph==graph&&state.typed_nodes[i].node==node)return &state.typed_nodes[i];return NULL;}
static TypedNode*typed_any_handle(CUgraphNode handle){TypedNode*found=NULL;for(unsigned i=0;i<state.typed_count;i++)if(state.typed_nodes[i].handle==handle){if(found)return NULL;found=&state.typed_nodes[i];}return found;}
static TypedNode*typed_source(TypedNode*n){if(!n)return NULL;if(!n->original)return n;TypedNode*root=NULL;for(unsigned i=0;i<state.typed_count;i++)if(state.typed_nodes[i].node==n->original){if(root)return NULL;root=&state.typed_nodes[i];}return root&&!root->original?root:NULL;}
static int source_member(const TypedNode*n){return n&&!n->original&&n->graph==state.control_graph&&(n->node==state.node_a||n->node==state.node_copy||n->node==state.node_b);}
static int typed_value(TypedNode*n){TypedNode*root=typed_source(n);return source_member(root)&&root->known?root->type:-1;}
static int canonical_type(const ResourceNode*n){return typed_value(typed_id(n->graph,n->node));}
int capture_query_live_nodes(void){
 if(callback_depth){capture_error("TYPE_QUERY_FROM_CALLBACK_FORBIDDEN");return 0;}
 if((uint32_t)gettid()!=state.main_thread){capture_error("TYPE_SNAPSHOT_NOT_MAIN_THREAD");return 0;}
 uint64_t begin=timestamp();TypedNode retained[3];CUgraphNode handles[3];unsigned count=0,ordinal=0;
 pthread_mutex_lock(&state.mutex);
 if(state.finishing||state.type_snapshot_count==4||!state.control_graph||state.context_destroyed){error_locked("TYPE_SNAPSHOT_PHASE_INVALID");pthread_mutex_unlock(&state.mutex);return 0;}
 uint64_t roles[3]={state.node_a,state.node_copy,state.node_b};
 for(unsigned i=0;i<3;i++){TypedNode*n=typed_id(state.control_graph,roles[i]);if(!source_member(n)||!state.source_handles[i]){error_locked("ENUMERATED_SOURCE_ROLE_IDENTITY_UNPROVED");pthread_mutex_unlock(&state.mutex);return 0;}retained[i]=*n;handles[i]=state.source_handles[i];}
 ordinal=++state.type_snapshot_count;count=state.typed_count;
 TypeSnapshot*s=&state.type_snapshots[ordinal-1];*s=(TypeSnapshot){.ordinal=ordinal,.nodes=count,.begin_sequence=++state.callback_sequence,.begin_timestamp=begin};pthread_mutex_unlock(&state.mutex);
 unsigned queried=0,derived=0,unassigned=0;int valid=begin!=0;
 type_query_origin=ordinal;
 for(unsigned i=0;i<3;i++){
  pthread_mutex_lock(&state.mutex);TypedNode*current=typed_id(retained[i].graph,retained[i].node);uint64_t before=state.callback_sequence;unsigned before_queries=state.type_query_count;
  int live=current&&!current->destroyed&&source_member(current);pthread_mutex_unlock(&state.mutex);
  if(!live){capture_error("EXPIRED_SOURCE_GRAPH_HANDLE");valid=0;continue;}
  /* These exact handles came from main's enumerated source graph roles.
   * No CUPTI-retained clone/administrative handle is passed to CUDA. */
  CUgraphNodeType value=(CUgraphNodeType)-1;CUresult status=cuGraphNodeGetType(handles[i],&value);queried++;
  pthread_mutex_lock(&state.mutex);current=typed_id(retained[i].graph,retained[i].node);
  unsigned matches=0;for(unsigned q=before_queries;q<state.type_query_count;q++){TypeQuery*x=&state.type_queries[q];if(x->graph==retained[i].graph&&x->node==retained[i].node&&x->snapshot==ordinal&&x->thread==state.main_thread&&x->status==0&&x->matched&&x->type==(int)value&&current&&x->sequence==current->query_sequence)matches++;}
  if(status!=CUDA_SUCCESS||!current||!current->known||current->query_sequence<=before||current->type!=(int)value||matches!=1){error_locked("DRIVER_TYPE_EXIT_EVIDENCE_UNPROVED");valid=0;}
  pthread_mutex_unlock(&state.mutex);
 }
 type_query_origin=0;uint64_t end=timestamp();pthread_mutex_lock(&state.mutex);
 if(state.typed_count!=count){error_locked("TYPE_SNAPSHOT_REGISTRY_CHANGED");valid=0;}
 unsigned source_count=0;
 for(unsigned i=0;i<state.typed_count;i++){
  TypedNode*n=&state.typed_nodes[i];TypedNode*root=typed_source(n);int type=typed_value(n);
  if(source_member(n)){source_count++;if(n->destroyed||type<0||type>1){error_locked("UNQUALIFIED_LIVE_SOURCE_NODE_TYPE");valid=0;}}
  else if(n->original&&source_member(root)){derived++;if(type<0||type>1){error_locked("UNPROVED_HISTORICAL_CLONE_TYPE");valid=0;}}
  else{unassigned++;if(n->graph==state.control_graph){error_locked("UNASSIGNED_SOURCE_GRAPH_RESOURCE");valid=0;}}
 }
 if(source_count!=3){error_locked("EXACT_ENUMERATED_SOURCE_GRAPH_REQUIRED");valid=0;}
 s=&state.type_snapshots[ordinal-1];s->queried=queried;s->derived=derived;s->unassigned=unassigned;s->end_sequence=++state.callback_sequence;s->end_timestamp=end;s->complete=valid&&!state.error_count;
 int passed=s->complete;pthread_mutex_unlock(&state.mutex);return passed;
}
static void raw_node_locked(uint32_t cbid,const CUpti_GraphData*g,uint32_t graph,uint64_t node,uint64_t original,uint64_t sequence){
 if(state.node_event_count==160){error_locked("RAW_NODE_EVENT_LIMIT");return;}
 state.node_events[state.node_event_count++]=(RawNodeEvent){g->graph,g->node,cbid,(uint32_t)g->nodeType,graph,(uint32_t)gettid(),node,original,sequence};
}
static void retain_node_locked(uint32_t cbid,const CUpti_GraphData*g,uint32_t graph,uint64_t node,uint64_t original,uint64_t sequence){
 TypedNode*n=typed_id(graph,node);
 if(!n){if(state.typed_count==32){error_locked("RETAINED_NODE_LIMIT");return;}n=&state.typed_nodes[state.typed_count++];*n=(TypedNode){.graph_handle=g->graph,.handle=g->node,.graph=graph,.node=node};}
 if(n->handle!=g->node||n->graph_handle!=g->graph||n->destroyed){error_locked("RETAINED_NODE_IDENTITY_CHANGED");return;}
 if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED)n->created=sequence;else{n->cloned=sequence;n->original=original;}
 raw_node_locked(cbid,g,graph,node,original,sequence);

}
static void observe_type_query(const cuGraphNodeGetType_params*p,int status,uint64_t sequence){
 uint64_t queried_id=0;int identity=status==0&&p&&p->type&&ok(cuptiGetGraphNodeId(p->hNode,&queried_id),"DRIVER_TYPE_NODE_ID_ERROR");
 uint64_t ts=timestamp();pthread_mutex_lock(&state.mutex);
 if(state.type_query_count==256){error_locked("DRIVER_TYPE_QUERY_LIMIT");pthread_mutex_unlock(&state.mutex);return;}
 TypedNode*n=NULL;if(identity)for(unsigned j=0;j<state.typed_count;j++)if(state.typed_nodes[j].node==queried_id&&!state.typed_nodes[j].destroyed){if(n){n=NULL;break;}n=&state.typed_nodes[j];}
 if(status&&p)n=typed_any_handle(p->hNode);
 int type=status==0&&p&&p->type?(int)*p->type:-1;
 state.type_queries[state.type_query_count++]=(TypeQuery){n?n->graph:0,CUPTI_DRIVER_TRACE_CBID_cuGraphNodeGetType,type_query_origin,(uint32_t)gettid(),n?n->node:0,sequence,ts,status,type,n!=NULL};
 if(!n||!ts||(status==0&&(!p||!p->type))){error_locked("DRIVER_TYPE_QUERY_IDENTITY_UNPROVED");}
 else if(status){n->known=0;error_locked("DRIVER_TYPE_QUERY_FAILED");}
 else if(n->known&&n->type!=type){error_locked("DRIVER_NODE_TYPE_CHANGED");}
 else{n->known=1;n->type=type;n->query_sequence=sequence;}
 if(n&&creator_find(state.creator,n->graph,n->node)&&!creator_validate_query(state.creator,n->graph,n->node,sequence,status,(uint32_t)type))error_locked("CREATOR_QUERY_VALIDATION_FAILED");
 pthread_mutex_unlock(&state.mutex);
}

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
    else state.kernels[state.kernel_count++]=(Kernel){k->start,k->end,k->graphNodeId,k->gridId,k->deviceId,k->contextId,k->streamId,k->correlationId,k->graphId};
    if(!k->start||!k->end) {state.zero_timestamps++; error_locked("ZERO_KERNEL_TIMESTAMP");}
    if(k->end<k->start) error_locked("REVERSED_KERNEL_INTERVAL");
   } else if(record->kind==CUPTI_ACTIVITY_KIND_MEMCPY){
    const CUpti_ActivityMemcpy6*x=(const CUpti_ActivityMemcpy6*)record;
    if(state.copy_count>=32)error_locked("COPY_ACTIVITY_LIMIT");else state.copies[state.copy_count++]=(Copy){x->start,x->end,x->bytes,x->graphNodeId,x->copyCount,x->copyKind,x->srcKind,x->dstKind,x->flags,x->deviceId,x->contextId,x->streamId,x->correlationId,x->runtimeCorrelationId,x->graphId};
    if(!x->start||x->end<=x->start){state.zero_timestamps++;error_locked("INVALID_COPY_INTERVAL");}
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
static void CUPTIAPI request_buffer(uint8_t**buffer,size_t*size,size_t*maximum){callback_depth++;if(!callback_admit(NULL)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}request_buffer_body(buffer,size,maximum);callback_leave();callback_depth--;}
static void CUPTIAPI complete_buffer(CUcontext context,uint32_t stream,uint8_t*buffer,size_t size,size_t valid){callback_depth++;if(!callback_admit(NULL)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}complete_buffer_body(context,stream,buffer,size,valid);callback_leave();callback_depth--;}
static void callback_body(CUpti_CallbackDomain domain,CUpti_CallbackId cbid,const void*data,uint64_t sequence){
 if(domain==CUPTI_CB_DOMAIN_RUNTIME_API){runtime_callback(cbid,(const CUpti_CallbackData*)data,sequence);return;}
 if(domain==CUPTI_CB_DOMAIN_RESOURCE){
  const CUpti_ResourceData*r=(const CUpti_ResourceData*)data;
  if(cbid==CUPTI_CBID_RESOURCE_CONTEXT_CREATED||cbid==CUPTI_CBID_RESOURCE_CONTEXT_DESTROY_STARTING){uint32_t id=0;if(!r||!r->context||!ok(cuptiGetContextId(r->context,&id),"RESOURCE_CONTEXT_ID_ERROR"))return;pthread_mutex_lock(&state.mutex);if(!id||(state.context_id&&state.context_id!=id))error_locked("MULTIPLE_OR_UNKNOWN_CONTEXT");state.context_id=id;if(cbid==CUPTI_CBID_RESOURCE_CONTEXT_CREATED)state.context_created++;else state.context_destroyed++;pthread_mutex_unlock(&state.mutex);return;}
  if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATE_STARTING||cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_DESTROY_STARTING||cbid==CUPTI_CBID_RESOURCE_GRAPH_DESTROY_STARTING){
   const CUpti_GraphData*g=r?(const CUpti_GraphData*)r->resourceDescriptor:NULL;if(!g){capture_error("GRAPH_LIFETIME_DATA_MISSING");return;}
   CUpti_GraphData safe=*g;if(cbid==CUPTI_CBID_RESOURCE_GRAPH_DESTROY_STARTING){safe.node=NULL;safe.originalNode=NULL;safe.nodeType=0;}g=&safe;
   pthread_mutex_lock(&state.mutex);TypedNode*n=cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATE_STARTING?NULL:g->node?typed_any_handle(g->node):NULL;
   if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_DESTROY_STARTING&&n)n->destroyed=sequence;
   uint32_t raw_graph=n?n->graph:0;
   if(cbid==CUPTI_CBID_RESOURCE_GRAPH_DESTROY_STARTING)for(unsigned i=0;i<state.typed_count;i++)if(state.typed_nodes[i].graph_handle==g->graph){if(raw_graph&&raw_graph!=state.typed_nodes[i].graph)error_locked("DESTROYED_GRAPH_IDENTITY_AMBIGUOUS");raw_graph=state.typed_nodes[i].graph;if(!state.typed_nodes[i].destroyed)state.typed_nodes[i].destroyed=sequence;}
   if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATE_STARTING)raw_graph=0;
   raw_node_locked(cbid,g,raw_graph,n?n->node:0,n?n->original:0,sequence);pthread_mutex_unlock(&state.mutex);return;
  }
  if(cbid!=CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED&&cbid!=CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED)return;
  const CUpti_GraphData*g=r?(const CUpti_GraphData*)r->resourceDescriptor:NULL;
  if(!g){capture_error("GRAPH_RESOURCE_DATA_MISSING");return;}
  uint32_t graph=0;uint64_t node=0,original=0;
  if(!ok(cuptiGetGraphId(g->graph,&graph),"GRAPH_ID_ERROR")||!ok(cuptiGetGraphNodeId(g->node,&node),"GRAPH_NODE_ID_ERROR"))return;
  if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED&&g->originalNode&&!ok(cuptiGetGraphNodeId(g->originalNode,&original),"GRAPH_ORIGINAL_NODE_ID_ERROR"))return;
  pthread_mutex_lock(&state.mutex);if(!resources_add(state.resources,graph,node,(uint32_t)g->nodeType,cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED,original,sequence))error_locked(resources_error(state.resources));retain_node_locked(cbid,g,graph,node,original,sequence);
  if(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED&&!creator_created(state.creator,(uint32_t)gettid(),state.context_id,graph,node,sequence,(uint32_t)g->nodeType))error_locked("CREATOR_NODE_BINDING_FAILED");
  pthread_mutex_unlock(&state.mutex);return;
 }
 if(domain!=CUPTI_CB_DOMAIN_DRIVER_API)return;
 const CUpti_CallbackData *d=(const CUpti_CallbackData*)data;
 if(d->callbackSite!=CUPTI_API_ENTER&&d->callbackSite!=CUPTI_API_EXIT){capture_error("UNKNOWN_DRIVER_CALLBACK_SITE");return;}
 CUstream creator_stream=NULL;uint32_t creator_stream_id=0,creator_context=d->contextUid;
 int selected=cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoDAsync_v2;
 if(selected){
  if(!d->functionParams){capture_error("CREATOR_PARAMS_MISSING");return;}
  creator_stream=cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel?((const cuLaunchKernel_params*)d->functionParams)->hStream:((const cuMemcpyDtoDAsync_v2_params*)d->functionParams)->hStream;
  if(!creator_context&&!ok(cuptiGetContextId(d->context,&creator_context),"CREATOR_CONTEXT_ID_ERROR"))return;
  if(!ok(cuptiGetStreamIdEx(d->context,creator_stream,0,&creator_stream_id),"CREATOR_STREAM_ID_ERROR"))return;
 }
 pthread_mutex_lock(&state.mutex);int captured=selected?active_stream(creator_stream):0;
 int creator_ok=d->callbackSite==CUPTI_API_ENTER?creator_enter(state.creator,(uint32_t)gettid(),creator_context,creator_stream_id,d->correlationId,cbid,sequence,captured):creator_exit(state.creator,(uint32_t)gettid(),creator_context,creator_stream_id,d->correlationId,cbid,sequence,captured,d->functionReturnValue?(int)*(const CUresult*)d->functionReturnValue:-1);
 if(!creator_ok)error_locked("CREATOR_DRIVER_FRAME_FAILED");
 pthread_mutex_unlock(&state.mutex);
 if(d->callbackSite!=CUPTI_API_EXIT)return;
 int result=d->functionReturnValue?(int)*(const CUresult*)d->functionReturnValue:-1;
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphNodeGetType)observe_type_query((const cuGraphNodeGetType_params*)d->functionParams,result,sequence);
 CUstream callback_stream=NULL;uint32_t callback_stream_id=0;
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch){
  if(!d->functionParams){capture_error("LAUNCH_PARAMS_MISSING");return;}
  callback_stream=cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch?((const cuGraphLaunch_params*)d->functionParams)->hStream:((const cuLaunchKernel_params*)d->functionParams)->hStream;
  ok(cuptiGetStreamIdEx(d->context,callback_stream,0,&callback_stream_id),"STREAM_ID_ERROR");
 }
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyHtoD_v2||cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoH_v2||cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoDAsync_v2){
  if(!d->functionParams){capture_error("COPY_PARAMS_MISSING");return;}
  CUstream stream=NULL;uint64_t bytes=0;uint32_t kind=0,id=0,context=d->contextUid;
  if(cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyHtoD_v2){bytes=((const cuMemcpyHtoD_v2_params*)d->functionParams)->ByteCount;kind=CUPTI_ACTIVITY_MEMCPY_KIND_HTOD;}
  else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoH_v2){bytes=((const cuMemcpyDtoH_v2_params*)d->functionParams)->ByteCount;kind=CUPTI_ACTIVITY_MEMCPY_KIND_DTOH;}
  else{const cuMemcpyDtoDAsync_v2_params*x=d->functionParams;bytes=x->ByteCount;stream=x->hStream;kind=CUPTI_ACTIVITY_MEMCPY_KIND_DTOD;}
  if(!context&&!ok(cuptiGetContextId(d->context,&context),"COPY_CONTEXT_ID_ERROR"))return;
  if(!ok(cuptiGetStreamIdEx(d->context,stream,0,&id),"COPY_STREAM_ID_ERROR"))return;
  pthread_mutex_lock(&state.mutex);
  if(state.copy_call_count>=16)error_locked("COPY_API_LIMIT");else state.copy_calls[state.copy_call_count++]=(CopyCall){cbid,d->correlationId,context,id,kind,bytes,sequence,active_stream(stream),result};
  if(result)error_locked("COPY_API_FAILED");
  pthread_mutex_unlock(&state.mutex);
 }
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags){const cuGraphInstantiateWithFlags_params*p=(const cuGraphInstantiateWithFlags_params*)d->functionParams;if(!p||!p->phGraphExec){capture_error("GRAPH_INSTANTIATION_PARAMS_MISSING");return;}capture_graph(p->hGraph,*p->phGraphExec,p->flags,result,sequence);}
 pthread_mutex_lock(&state.mutex);
 if(cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_v2) {if(!result){if(runtime_frame.active&&runtime_frame.family==3)runtime_frame.driver_capture_seen++;else set_stream(((const cuStreamBeginCapture_v2_params*)d->functionParams)->hStream,1);}}
 else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuStreamEndCapture) {if(!result){if(runtime_frame.active&&runtime_frame.family==4)runtime_frame.driver_capture_seen++;else set_stream(((const cuStreamEndCapture_params*)d->functionParams)->hStream,0);}}
 else if(cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel||cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch) {
  Launch launch={0}; CUstream stream=callback_stream;launch.nodes=1;
  launch.graph_kind=cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch;launch.correlation=d->correlationId;launch.context=d->contextUid;launch.result=result;
  if(launch.graph_kind) {
   const cuGraphLaunch_params *p=(const cuGraphLaunch_params*)d->functionParams;stream=p->hStream;
   Graph*g=graph_lookup(p->hGraph);if(!g)error_locked("UNKNOWN_GRAPH_EXECUTABLE");else{launch.graph=g->graph;launch.executable=g->id;launch.nodes=0;}
  } else stream=((const cuLaunchKernel_params*)d->functionParams)->hStream;
  launch.stream=callback_stream_id;launch.captured=active_stream(stream);
  if(state.finishing){state.late_launches++;error_locked("LATE_CUDA_LAUNCH");}
  if(result){error_locked("LAUNCH_API_FAILED");diagnostic_api_error("LAUNCH_API_FAILED",result);}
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
     strcmp(name,"cuGraphDestroy")&&strcmp(name,"cuGraphExecDestroy")&&strcmp(name,"cuGraphGetNodes")&&strcmp(name,"cuGraphNodeGetType")&&strcmp(name,"cuGraphGetEdges")&&strcmp(name,"cuGraphMemcpyNodeGetParams")) {
   state.unsupported++;error_locked("UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE");
  }
  if(cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags){const cuGraphInstantiateWithFlags_params*p=(const cuGraphInstantiateWithFlags_params*)d->functionParams;state.instantiate_calls++;state.instantiate_flags=p->flags;state.instantiate_result=result;if(p->flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH||result){state.unsupported++;error_locked("UNSUPPORTED_GRAPH_INSTANTIATION_FLAGS");}}
 }
 pthread_mutex_unlock(&state.mutex);
}
static void CUPTIAPI callback(void*userdata,CUpti_CallbackDomain domain,CUpti_CallbackId cbid,const void*data){
 (void)userdata;callback_depth++;DiagnosticContext saved=diagnostic_context_get();diagnostic_context_set((DiagnosticContext){(uint32_t)domain,(uint32_t)cbid,0});uint64_t sequence=0;if(!callback_admit(&sequence)){
  if(domain==CUPTI_CB_DOMAIN_RESOURCE&&(cbid==CUPTI_CBID_RESOURCE_CONTEXT_CREATED||cbid==CUPTI_CBID_RESOURCE_CONTEXT_DESTROY_STARTING||cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED||cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED)){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}
  if(domain==CUPTI_CB_DOMAIN_DRIVER_API||domain==CUPTI_CB_DOMAIN_RUNTIME_API){const CUpti_CallbackData*d=data;if(d&&d->functionName&&(!strncmp(d->functionName,"cuMemcpy",8)||!strncmp(d->functionName,"cuLaunch",8)||!strncmp(d->functionName,"cuGraphLaunch",13)||!strncmp(d->functionName,"cudaLaunch",10)||!strncmp(d->functionName,"cudaGraphLaunch",15))){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,78,0,0);_exit(78);}}
  diagnostic_context_set(saved);callback_depth--;return;
 }
 diagnostic_context_set((DiagnosticContext){(uint32_t)domain,(uint32_t)cbid,sequence});callback_body(domain,cbid,data,sequence);callback_leave();diagnostic_context_set(saved);callback_depth--;
}
void capture_runtime_version(int version){state.runtime_version=version;}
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
  else{l=&state.launches[frame.driver_index];if(l->runtime_correlation||l->context!=context_id||l->stream!=stream_id||l->graph_kind!=(family==2)||l->result!=result)error_locked("RUNTIME_DRIVER_LAUNCH_MISMATCH");}
 }else if(state.launch_count<MAX_LAUNCHES){
  l=&state.launches[state.launch_count++];memset(l,0,sizeof(*l));l->graph_kind=family==2;l->correlation=d->correlationId;l->context=context_id;l->stream=stream_id;l->captured=active_stream(stream);l->result=result;l->nodes=1;
  if(family==2){const cudaGraphLaunch_v10000_params*p=(const cudaGraphLaunch_v10000_params*)d->functionParams;Graph*g=graph_lookup((CUgraphExec)p->graphExec);if(!g)error_locked("UNKNOWN_RUNTIME_GRAPH_EXECUTABLE");else{l->graph=g->graph;l->executable=g->id;l->nodes=0;}}
 }else error_locked("LAUNCH_LEDGER_OVERFLOW");
 if(frame.driver_index==UINT32_MAX)error_locked("UNCALIBRATED_RUNTIME_ONLY_ALIAS");
 if(l&&l->driver_correlation!=d->correlationId)error_locked("UNCALIBRATED_RUNTIME_CORRELATION_ALIAS");
 if(l){l->runtime_correlation=d->correlationId;l->runtime_cbid=cbid;l->runtime_entry=frame.entry;l->runtime_exit=sequence;if(state.finishing){state.late_launches++;error_locked("LATE_RUNTIME_LAUNCH");}}
 pthread_mutex_unlock(&state.mutex);
}

int capture_start(const char *mode) {
 if(!mode||strcmp(mode,"mixed_source_graph_gpu0")||!request_capture_diagnostic_start_v1())return 0;
 if(state.started||state.subscribed)return 0;
 state.mode=mode;state.python_status=-1;state.mono_start=monotonic_ns();state.main_thread=(unsigned)gettid();
 state.resources=resources_create(MAX_NODES);state.index=index_create((IndexLimits){MAX_LAUNCHES,MAX_NODES,MAX_KERNELS,MAX_GRAPHS});
 state.creator=creator_create((CreatorLimits){32,16});
 if(!state.creator||!state.resources||!state.index||!numeric_init(&state.exec_map,MAX_GRAPHS)||!numeric_init(&state.stream_map,MAX_STREAMS)||!numeric_init(&state.graph_nodes,MAX_GRAPHS)){capture_error("PREALLOCATION_FAILED");return 0;}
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
    !ok(cuptiActivityEnable(CUPTI_ACTIVITY_KIND_MEMCPY),"ENABLE_MEMCPY_FAILED")||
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
 if(slot<1||slot>2||slot!=state.value_count+1||expected!=slot||observed!=slot||!ts||(slot==1&&state.stage_count!=1)||(slot==2&&state.stage_count!=4)){error_locked("VALUE_SEQUENCE_OR_COUNTER_ERROR");pthread_mutex_unlock(&state.mutex);return 0;}
 state.values[state.value_count++]=(Value){slot,++state.callback_sequence,ts,expected,observed};int valid=!state.error_count;pthread_mutex_unlock(&state.mutex);return valid;
}
void capture_closing(int python_status,int main_returned,int retained,int synchronized,int reset,int released,int inactive){state.python_status=python_status;state.main_returned=main_returned;state.retained=retained;state.synchronized=synchronized;state.reset=reset;state.released=released;state.inactive=inactive;}
void capture_known_sync(uint32_t slot,int status){if(slot==1)state.main_sync=status==0;else if(slot==2)state.late_sync=status==0;else capture_error("UNKNOWN_CONTROL_SYNC_SLOT");if(status){diagnostic_api_error("CONTROL_STREAM_SYNC_FAILED",status);capture_error("CONTROL_STREAM_SYNC_FAILED");}}
void capture_shutdown_closing(int main_returned,int primary_released,int driver_status){state.main_returned=main_returned;state.released=primary_released;state.driver_shutdown_status=driver_status;state.synchronized=state.main_sync&&state.late_sync&&driver_status==CUDA_ERROR_DEINITIALIZED;state.final_sync=timestamp();if(driver_status!=CUDA_ERROR_DEINITIALIZED)capture_error("DRIVER_SHUTDOWN_NOT_OBSERVED");}
int capture_control_graph(CUgraph graph,CUgraphExec executable,CUgraphNode a,CUgraphNode copy,CUgraphNode b){
 uint32_t gid=0,eid=0;uint64_t aid=0,cid=0,bid=0;
 if(!ok(cuptiGetGraphId(graph,&gid),"CONTROL_GRAPH_ID_ERROR")||!ok(cuptiGetGraphExecId(executable,&eid),"CONTROL_GRAPH_EXEC_ID_ERROR")||
    !ok(cuptiGetGraphNodeId(a,&aid),"CONTROL_NODE_ID_ERROR")||!ok(cuptiGetGraphNodeId(copy,&cid),"CONTROL_NODE_ID_ERROR")||!ok(cuptiGetGraphNodeId(b,&bid),"CONTROL_NODE_ID_ERROR"))return 0;
 uint64_t ts=timestamp();pthread_mutex_lock(&state.mutex);
 if(state.control_graph||!gid||!eid||!aid||!cid||!bid||aid==cid||aid==bid||cid==bid||!ts){error_locked("CONTROL_GRAPH_ROLES_INVALID");pthread_mutex_unlock(&state.mutex);return 0;}
 state.control_graph=gid;state.control_exec=eid;state.node_a=aid;state.node_copy=cid;state.node_b=bid;state.source_handles[0]=a;state.source_handles[1]=copy;state.source_handles[2]=b;state.graph_timestamp=ts;state.graph_sequence=++state.callback_sequence;
 int valid=!state.error_count;pthread_mutex_unlock(&state.mutex);return valid;
}
int capture_counters(uint32_t a,uint32_t b){
 uint64_t ts=timestamp();pthread_mutex_lock(&state.mutex);
 if(state.counters_set||a!=4||b!=5||!ts){error_locked("MIXED_CONTROL_COUNTERS_INVALID");pthread_mutex_unlock(&state.mutex);return 0;}
 state.counters_set=1;state.counter_a=a;state.counter_b=b;state.counter_timestamp=ts;state.counter_sequence=++state.callback_sequence;
 int valid=!state.error_count;pthread_mutex_unlock(&state.mutex);return valid;
}
static const ResourceNode*root_node(uint32_t graph,uint64_t node){
 const ResourceNode*found=NULL;unsigned count=resources_count(state.resources);
 for(unsigned j=0;j<count;j++){const ResourceNode*x=resources_at(state.resources,j);if(x->graph==graph&&x->node==node)found=x;}
 if(found&&found->original_node){uint32_t g=found->original_graph;uint64_t n=found->original_node;found=NULL;for(unsigned j=0;j<count;j++){const ResourceNode*x=resources_at(state.resources,j);if(x->graph==g&&x->node==n)found=x;}}
 return found;
}
static int validate_mixed(void){
 if(!creator_finish(state.creator,1)){error_locked("CREATOR_QUERY_AUTHORITY_UNPROVED");return 0;}
 state.creator_complete=1;
 if(state.type_snapshot_count!=4||state.graph_count!=1||state.instantiate_calls!=1||state.instantiate_flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH||state.instantiate_result||state.graphs[0].graph!=state.control_graph||state.graphs[0].id!=state.control_exec||state.graphs[0].nodes!=2){error_locked("ONE_EXACT_MIXED_GRAPH_REQUIRED");return 0;}
 if(creator_frame_count(state.creator)!=3||creator_binding_count(state.creator)!=3){error_locked("EXACT_THREE_CREATOR_BINDINGS_REQUIRED");return 0;}
 unsigned snapshot_replay=0;uint64_t prior_replay=state.graph_sequence;
 for(unsigned j=0;j<state.launch_count;j++){Launch*l=&state.launches[j];if(!l->graph_kind||l->captured)continue;if(snapshot_replay>=4){error_locked("EXTRA_GRAPH_REPLAY");return 0;}TypeSnapshot*s=&state.type_snapshots[snapshot_replay++];if(!s->complete||s->ordinal!=snapshot_replay||s->nodes!=state.typed_count||s->queried!=3||s->queried+s->derived+s->unassigned!=s->nodes||s->begin_sequence<=prior_replay||s->end_sequence<=s->begin_sequence||s->end_sequence>=l->driver_exit||!s->begin_timestamp||s->end_timestamp<s->begin_timestamp){error_locked("PRE_REPLAY_QUERY_SNAPSHOT_UNPROVED");return 0;}prior_replay=l->driver_exit;}
 if(snapshot_replay!=4){error_locked("FOUR_TYPED_REPLAYS_REQUIRED");return 0;}
 unsigned definitions=0,kernels=0,copies=0;
 for(unsigned j=0;j<resources_count(state.resources);j++){const ResourceNode*n=resources_at(state.resources,j);if(n->graph==state.control_graph&&!n->original_node){definitions++;kernels+=canonical_type(n)==CU_GRAPH_NODE_TYPE_KERNEL;copies+=canonical_type(n)==CU_GRAPH_NODE_TYPE_MEMCPY;}}
 const ResourceNode*a=root_node(state.control_graph,state.node_a),*c=root_node(state.control_graph,state.node_copy),*b=root_node(state.control_graph,state.node_b);
 uint32_t ca=99,cc=99,cb=99;
 if(creator_type(state.creator,state.control_graph,state.node_a,&ca)!=CREATOR_OK||creator_type(state.creator,state.control_graph,state.node_copy,&cc)!=CREATOR_OK||creator_type(state.creator,state.control_graph,state.node_b,&cb)!=CREATOR_OK||ca!=0||cc!=1||cb!=0){error_locked("SOURCE_GRAPH_CREATOR_TYPES_UNPROVED");return 0;}
 if(definitions!=3||kernels!=2||copies!=1||!a||!c||!b||canonical_type(a)!=CU_GRAPH_NODE_TYPE_KERNEL||canonical_type(c)!=CU_GRAPH_NODE_TYPE_MEMCPY||canonical_type(b)!=CU_GRAPH_NODE_TYPE_KERNEL){error_locked("EXACT_TWO_KERNEL_ONE_COPY_RESOURCES_REQUIRED");return 0;}
 unsigned captured=0,replays=0;
 for(unsigned j=0;j<state.launch_count;j++){Launch*l=&state.launches[j];if(l->runtime_correlation||l->result){error_locked("UNEXPECTED_RUNTIME_OR_FAILED_ENQUEUE");return 0;}if(l->captured){if(l->graph_kind) return 0;captured++;}else{if(!l->graph_kind||l->graph!=state.control_graph||l->executable!=state.control_exec||l->nodes!=2||l->driver_exit<=state.graph_sequence||l->driver_exit>=state.counter_sequence){error_locked("INVALID_MIXED_REPLAY_PHASE");return 0;}replays++;}}
 if(captured!=2||replays!=4||state.kernel_count!=8||state.expected!=8||state.copy_count!=8||state.copy_call_count!=5){error_locked("EXACT_CONTROL_KERNEL_AND_COPY_COUNTS_REQUIRED");return 0;}
 static const uint32_t kinds[]={CUPTI_ACTIVITY_MEMCPY_KIND_HTOD,CUPTI_ACTIVITY_MEMCPY_KIND_HTOD,CUPTI_ACTIVITY_MEMCPY_KIND_DTOD,CUPTI_ACTIVITY_MEMCPY_KIND_DTOH,CUPTI_ACTIVITY_MEMCPY_KIND_DTOH};
 for(unsigned j=0;j<5;j++){CopyCall*x=&state.copy_calls[j];if(x->result||x->bytes!=4||x->context!=state.context_id||!x->correlation||x->kind!=kinds[j]||x->captured!=(j==2)||!x->sequence||(j&&x->sequence<=state.copy_calls[j-1].sequence)){error_locked("EXACT_MEMCPY_API_SEQUENCE_UNPROVED");return 0;}}
 unsigned replay_copies[32]={0},plain_copies[16]={0};
 for(unsigned j=0;j<state.copy_count;j++){
  Copy*x=&state.copies[j];if(!x->start||x->end<=x->start||x->start<state.first_cuda||x->end>state.counter_timestamp||x->bytes!=4||x->count!=1||x->device||x->context!=state.context_id||x->runtime_correlation){error_locked("INVALID_KNOWN_COPY_ACTIVITY");return 0;}
  if(x->graph||x->node){
   const ResourceNode*n=root_node(x->graph,x->node);if(!n||n->graph!=state.control_graph||n->node!=state.node_copy||canonical_type(n)!=CU_GRAPH_NODE_TYPE_MEMCPY||x->kind!=CUPTI_ACTIVITY_MEMCPY_KIND_DTOD||x->src!=CUPTI_ACTIVITY_MEMORY_KIND_DEVICE||x->dst!=CUPTI_ACTIVITY_MEMORY_KIND_DEVICE){error_locked("GRAPH_COPY_RESOURCE_UNPROVED");return 0;}
   unsigned matches=0;for(unsigned k=0;k<state.launch_count;k++){Launch*l=&state.launches[k];if(l->graph_kind&&!l->captured&&l->context==x->context&&l->correlation==x->correlation){matches++;replay_copies[k]++;}}
   if(matches!=1){error_locked("GRAPH_COPY_REPLAY_CORRELATION_UNPROVED");return 0;}
  }else{
   if((x->kind==CUPTI_ACTIVITY_MEMCPY_KIND_HTOD&&(x->dst!=CUPTI_ACTIVITY_MEMORY_KIND_DEVICE||(x->src!=CUPTI_ACTIVITY_MEMORY_KIND_PAGEABLE&&x->src!=CUPTI_ACTIVITY_MEMORY_KIND_PINNED)))||
      (x->kind==CUPTI_ACTIVITY_MEMCPY_KIND_DTOH&&(x->src!=CUPTI_ACTIVITY_MEMORY_KIND_DEVICE||(x->dst!=CUPTI_ACTIVITY_MEMORY_KIND_PAGEABLE&&x->dst!=CUPTI_ACTIVITY_MEMORY_KIND_PINNED)))){error_locked("KNOWN_HOST_COPY_MEMORY_KINDS_UNPROVED");return 0;}
   unsigned matches=0;for(unsigned k=0;k<state.copy_call_count;k++){CopyCall*l=&state.copy_calls[k];if(!l->captured&&l->context==x->context&&l->correlation==x->correlation&&l->kind==x->kind&&l->stream==x->stream){matches++;plain_copies[k]++;}}
   if(matches!=1){error_locked("PLAIN_COPY_API_CORRELATION_UNPROVED");return 0;}
  }
 }
 for(unsigned j=0;j<state.launch_count;j++)if(state.launches[j].graph_kind&&replay_copies[j]!=1){error_locked("ONE_COPY_PER_GRAPH_REPLAY_REQUIRED");return 0;}
 for(unsigned j=0;j<state.copy_call_count;j++)if(plain_copies[j]!=(state.copy_calls[j].captured?0u:1u)){error_locked("ONE_ACTIVITY_PER_ORDINARY_COPY_REQUIRED");return 0;}
 return 1;
}
static int build_index(void){
 if(!resources_finalize(state.resources)){error_locked(resources_error(state.resources));return 0;}
 unsigned nodes=resources_count(state.resources);
 for(unsigned pass=0;pass<2;pass++)for(unsigned j=0;j<nodes;j++){
  const ResourceNode*n=resources_at(state.resources,j);if((n->original_node!=0)!=(pass!=0))continue;
  /* Only the explicit live Driver query policy may classify this closed
   * two-kernel/one-copy control; raw resource nodeType is never authority. */
  if(canonical_type(n)<0){if(n->graph==state.control_graph){error_locked("UNPROVED_SOURCE_TYPE");return 0;}continue;}
  if(canonical_type(n)!=CU_GRAPH_NODE_TYPE_KERNEL&&canonical_type(n)!=CU_GRAPH_NODE_TYPE_MEMCPY){error_locked("UNCALIBRATED_GRAPH_NODE_TYPE");return 0;}
  if(!index_node(state.index,n->graph,n->node,n->original_graph,n->original_node,canonical_type(n)==CU_GRAPH_NODE_TYPE_KERNEL)){error_locked(index_error(state.index));return 0;}
  if(!n->original_node){NumericEntry*e=numeric_slot(&state.graph_nodes,n->graph,0,1);if(!e){error_locked("GRAPH_BUDGET_MAP_ERROR");return 0;}e->value+=canonical_type(n)==CU_GRAPH_NODE_TYPE_KERNEL;if(n->created_sequence>e->aux)e->aux=n->created_sequence;}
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
  uint32_t id=index_launch(state.index,l->context,l->stream,l->graph_kind?l->graph:0,l->captured);
  if(id==INDEX_FAILURE||!index_alias(state.index,id,l->context,l->driver_correlation,1)||
    (l->runtime_correlation&&!index_alias(state.index,id,l->context,l->runtime_correlation,2))){error_locked(index_error(state.index));return 0;}
  if(!l->captured){if(l->nodes>MAX_KERNELS-state.expected){error_locked("EXECUTION_BUDGET_OVERFLOW");return 0;}state.expected+=l->nodes;}
 }
 for(unsigned j=0;j<state.kernel_count;j++){
  Kernel*k=&state.kernels[j];if(k->grid<=0){error_locked("INVALID_GRID_ID");return 0;}
  IndexedKernel x={k->start,k->end,k->node,(uint64_t)k->grid,k->context,k->stream,k->correlation,k->graph,k->device};
  if(!index_kernel(state.index,&x)){error_locked(index_error(state.index));return 0;}
 }
 if(!index_finish(state.index,state.first_cuda,state.final_sync,&state.union_ns)){error_locked(index_error(state.index));return 0;}
 if(state.expected!=state.kernel_count){error_locked("EXECUTION_BUDGET_MISMATCH");return 0;}
 return 1;
}
int capture_finish(void){
 pthread_mutex_lock(&state.mutex);if(state.finished){error_locked("DUPLICATE_FINALIZE");pthread_mutex_unlock(&state.mutex);return 0;}state.finishing=1;state.pre_flush_kernels=state.kernel_count;state.pre_flush_returned=state.returned;pthread_mutex_unlock(&state.mutex);
 if(state.started){
  int normal=ok(cuptiActivityFlushAll(0),"NORMAL_FLUSH_FAILED");state.final_drop_reads[0]=drop_read();
  pthread_mutex_lock(&state.mutex);state.post_normal_kernels=state.kernel_count;state.post_normal_returned=state.returned;pthread_mutex_unlock(&state.mutex);
  int forced=ok(cuptiActivityFlushAll(CUPTI_ACTIVITY_FLAG_FLUSH_FORCED),"FORCED_FLUSH_FAILED");state.final_drop_reads[1]=drop_read();
  ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL),"DISABLE_KERNEL_FAILED");ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_MEMCPY),"DISABLE_MEMCPY_FAILED");ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_DRIVER),"DISABLE_DRIVER_FAILED");ok(cuptiActivityDisable(CUPTI_ACTIVITY_KIND_RUNTIME),"DISABLE_RUNTIME_FAILED");
  int terminal=ok(cuptiActivityFlushAll(CUPTI_ACTIVITY_FLAG_FLUSH_FORCED),"TERMINAL_FLUSH_FAILED");state.final_drop_reads[2]=drop_read();state.flush_confirmed=normal&&forced&&terminal;
 }
 pthread_mutex_lock(&state.mutex);
 /* Retain one subscriber as a process-tail guard. Any later host enqueue makes
  * the actual root-observed process exit nonzero, invalidating this receipt. */
 while(state.active_callbacks)pthread_cond_wait(&state.drained,&state.mutex);
 atomic_store(&state.post_close_guard,1);pthread_mutex_unlock(&state.mutex);
 finalizer_logging=1;state.finish=timestamp();finalizer_logging=0;state.mono_finish=monotonic_ns();pthread_mutex_lock(&state.mutex);
 if(!diagnostic_ok())error_locked("DIAGNOSTIC_JOURNAL_INCOMPLETE");
 if(state.outstanding)error_locked("OUTSTANDING_ACTIVITY_BUFFERS");
 if(state.dropped)error_locked("ACTIVITY_RECORDS_DROPPED");
 if(!state.synchronized||!state.counters_set||state.counter_a!=4||state.counter_b!=5)error_locked("MIXED_CONTROL_READBACK_OR_SYNC_UNPROVED");
 if(state.context_created!=1||state.context_destroyed!=1)error_locked("CONTEXT_RESOURCE_LIFECYCLE_UNPROVED");
 if(state.first_cuda<state.start||!state.first_cuda||state.final_sync<state.first_cuda)error_locked("INVALID_CAPTURE_WINDOW");
 if(state.mono_finish<state.mono_start||state.mono_finish-state.mono_start>180000000000ull)error_locked("COLLECTOR_DEADLINE_EXCEEDED");
 if(state.runtime_entries||state.runtime_exits||runtime_frame.active)error_locked("RUNTIME_NOT_ALLOWED_IN_DRIVER_CONTROL");
 int indexed=build_index();if(indexed)indexed=validate_mixed();
 state.complete=indexed&&state.started&&state.exclusive&&!state.error_count&&!state.dropped&&!state.outstanding;state.passed=state.complete;state.finished=1;pthread_mutex_unlock(&state.mutex);return state.passed;
}
static void json_bool(FILE*f,int value){fputs(value?"true":"false",f);}
int capture_write(FILE*f){
 if(!diagnostic_ok()){state.write_error=1;state.passed=state.complete=0;return 0;}
 if(!state.finished){capture_error("WRITE_BEFORE_FINALIZE");return 0;}
 fprintf(f,"{\"schema_version\":\"tulshe-cupti-source-typed-graph-gpu0-control-v1\",\"mode\":\"%s\",\"build_id\":\"%s\",\"source_sha256\":\"%s\",\"sdk_verified_sha256\":\"%s\",\"crt_supplement_sha256\":\"%s\",\"runtime_image_digest\":\"sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6\",",state.mode,CAPTURE_BUILD_ID,CAPTURE_SOURCE_SHA256,CAPTURE_SDK_SHA256,CAPTURE_CRT_SHA256);
 fprintf(f,"\"sdk\":{\"cupti_package\":\"12.8.90\",\"runtime_package_headers\":\"12.8.90\",\"header_api_version\":%u,\"loaded_api_version\":%u},\"runtime_or_python_used\":false,",CUPTI_API_VERSION,state.cupti_version);
 fprintf(f,"\"hardware\":{\"gpu_uuid\":\"%s\",\"physical_device\":0,\"logical_device\":0,\"device_observed\":%s,\"driver_version\":%d,\"compute_major\":%d,\"compute_minor\":%d},\"process_id\":%ld,",state.uuid,state.driver>0?"true":"false",state.driver,state.major,state.minor,(long)getpid());
 fprintf(f,"\"expected_kernel_executions\":%u,\"observed_kernel_events\":%u,",state.expected,state.kernel_count);
 #define N(key,value) fprintf(f,"\"" key "\":%"PRIu64",",(uint64_t)(value))
 #define B(key,value) fprintf(f,"\"" key "\":%s,",(value)?"true":"false")
 N("expected_graph_copy_executions",4);N("observed_copy_events",state.copy_count);
 fputs("\"lifecycle\":{\"clock\":\"cupti-nanoseconds\",",f);
 N("collector_start_ns",state.start);N("first_cuda_ns",state.first_cuda);N("final_sync_ns",state.final_sync);N("collector_finish_ns",state.finish);
 N("monotonic_start_ns",state.mono_start);N("monotonic_finish_ns",state.mono_finish);
 B("collector_started_before_cuda",state.started&&state.first_cuda>=state.start);B("live_sync_confirmed",state.synchronized);
 B("final_flush_confirmed",state.flush_confirmed&&!state.outstanding);B("subscriber_exclusive",state.exclusive);B("cancelled",state.cancelled);fputs("\"write_error\":false},",f);
 fputs("\"context_lifecycle\":{",f);N("context_id",state.context_id);N("contexts_created",state.context_created);N("contexts_destroyed",state.context_destroyed);
 fprintf(f,"\"post_close_launch_guard\":%s},",atomic_load(&state.post_close_guard)?"true":"false");
 fputs("\"control_graph\":{",f);N("graph_id",state.control_graph);N("graph_exec_id",state.control_exec);
 N("kernel_a_node_id",state.node_a);N("memcpy_node_id",state.node_copy);N("kernel_b_node_id",state.node_b);
 N("source_node_count",3);N("kernel_nodes",2);N("memcpy_nodes",1);N("replays",4);N("sequence",state.graph_sequence);N("timestamp_ns",state.graph_timestamp);fputs("\"flags\":1},",f);
 fputs("\"readbacks\":{",f);N("a",state.counter_a);N("b",state.counter_b);N("sequence",state.counter_sequence);fprintf(f,"\"timestamp_ns\":%"PRIu64"},",state.counter_timestamp);
 #undef N
 #undef B
 fprintf(f,"\"buffers\":{\"pool_count\":%u,\"buffer_bytes\":%u,\"requested\":%u,\"handed_out\":%u,\"returned\":%u,\"outstanding\":%u,\"denied\":%u,\"completion_callbacks\":%u},",POOL_COUNT,BUFFER_BYTES,state.requests,state.handed,state.returned,state.outstanding,state.denied,state.callbacks);
 fprintf(f,"\"dropped_total\":%"PRIu64",\"drop_reads\":[",state.dropped);for(unsigned i=0;i<state.drop_count;i++)fprintf(f,"%s{\"ordinal\":%u,\"context_id\":0,\"stream_id\":0,\"status\":%d,\"value\":%"PRIu64"}",i?",":"",i,state.drops[i].status,state.drops[i].value);fputs("],",f);
 fputs("\"buffer_completions\":[",f);for(unsigned i=0;i<state.returned&&i<MAX_DROPS;i++)fprintf(f,"%s{\"ordinal\":%u,\"context_id\":0,\"stream_id\":0,\"drop_read_ordinal\":%u,\"valid_bytes\":%"PRIu64"}",i?",":"",i,state.completions[i].drop_read,state.completions[i].valid);fputs("],",f);
 fprintf(f,"\"final_drop_read_ordinals\":[%u,%u,%u],",state.final_drop_reads[0],state.final_drop_reads[1],state.final_drop_reads[2]);
 fprintf(f,"\"tail_flush\":{\"kernel_events_before\":%u,\"returned_before\":%u,\"kernel_events_after_normal\":%u,\"returned_after_normal\":%u},",state.pre_flush_kernels,state.pre_flush_returned,state.post_normal_kernels,state.post_normal_returned);
 fputs("\"api_results\":[",f);for(unsigned i=0;i<state.api_count;i++){ApiResult*a=&state.api[i];fprintf(f,"%s{\"operation\":\"%s\",\"calls\":%"PRIu64",\"failures\":%"PRIu64",\"last_status\":%d}",i?",":"",a->operation,a->calls,a->failures,a->last_status);}fputs("],",f);
 fprintf(f,"\"invalid_records\":%u,\"zero_timestamps\":%u,\"parser_errors\":%u,\"unknown_activity_kinds\":%u,\"late_launches\":%u,\"unsupported_launch_modes\":%u,",state.invalid,state.zero_timestamps,state.parser_errors,state.unknown_kinds,state.late_launches,state.unsupported);
 fputs("\"errors\":[",f);for(unsigned i=0;i<state.error_count;i++)fprintf(f,"%s\"%s\"",i?",":"",state.errors[i]);fputs("],\"kernels\":[",f);
 for(unsigned i=0;i<state.kernel_count;i++){Kernel*k=&state.kernels[i];fprintf(f,"%s{\"start_ns\":%"PRIu64",\"end_ns\":%"PRIu64",\"device_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"correlation_id\":%u,\"graph_id\":%u,\"graph_node_id\":%"PRIu64",\"grid_id\":%"PRId64"}",i?",":"",k->start,k->end,k->device,k->context,k->stream,k->correlation,k->graph,k->node,k->grid);}fputs("],\"launches\":[",f);
 for(unsigned i=0;i<state.launch_count;i++){Launch*l=&state.launches[i];fprintf(f,"%s{\"kind\":\"%s\",\"correlation_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"graph_id\":%u,\"graph_exec_id\":%u,\"expected_nodes\":%u,\"capture_active\":%s,\"result\":%d,\"runtime_correlation_id\":%u,\"driver_correlation_id\":%u,\"runtime_cbid\":%u,\"driver_cbid\":%u,\"runtime_entry_sequence\":%"PRIu64",\"runtime_exit_sequence\":%"PRIu64",\"driver_exit_sequence\":%"PRIu64"}",i?",":"",l->graph_kind?"graph":"kernel",l->correlation,l->context,l->stream,l->graph,l->executable,l->nodes,l->captured?"true":"false",l->result,l->runtime_correlation,l->driver_correlation,l->runtime_cbid,l->driver_cbid,l->runtime_entry,l->runtime_exit,l->driver_exit);}fputs("],\"graph_nodes\":[",f);
 unsigned count=resources_count(state.resources);for(unsigned i=0;i<count;i++){
  const ResourceNode*n=resources_at(state.resources,i);TypedNode*t=typed_id(n->graph,n->node),*source=typed_source(t);int type=typed_value(t);
  fprintf(f,"%s{\"graph_id\":%u,\"node_id\":%"PRIu64",\"original_graph_id\":%u,\"original_node_id\":%"PRIu64",\"node_type\":",i?",":"",n->graph,n->node,n->original_graph,n->original_node);
  if(type>=0)fprintf(f,"%d",type);else fputs("null",f);
  fprintf(f,",\"raw_created_node_type\":%u,\"created_sequence\":%"PRIu64",\"cloned_sequence\":%"PRIu64",\"destroyed_sequence\":%"PRIu64",\"type_source_node_id\":%"PRIu64",\"type_query_sequence\":%"PRIu64",\"type_authority\":\"%s\",\"source_budget_admitted\":%s}",n->type,n->created_sequence,n->cloned_sequence,t?t->destroyed:0,type>=0&&source?source->node:0,type>=0&&source?source->query_sequence:0,type<0?"unassigned_resource_only":t&&t->original?"historical_source_clone":"enumerated_source_driver_api_exit",type>=0?"true":"false");
 }fputs("],\"graph_instantiations\":[",f);
 for(unsigned i=0;i<state.graph_count;i++){Graph*g=&state.graphs[i];fprintf(f,"%s{\"graph_id\":%u,\"graph_exec_id\":%u,\"flags\":%"PRIu64",\"result\":%d,\"sequence\":%"PRIu64",\"expected_nodes\":%u}",i?",":"",g->graph,g->id,g->flags,g->result,g->sequence,g->nodes);}fputs("],",f);
 #define N(key,value) fprintf(f,"\"" key "\":%"PRIu64",",(uint64_t)(value))
 fputs("\"copy_activities\":[",f);
 for(unsigned i=0;i<state.copy_count;i++){Copy*x=&state.copies[i];fputs(i?",{":"{",f);
  N("start_ns",x->start);N("end_ns",x->end);N("bytes",x->bytes);N("graph_node_id",x->node);N("copy_count",x->count);
  N("copy_kind",x->kind);N("src_kind",x->src);N("dst_kind",x->dst);N("flags",x->flags);N("device_id",x->device);N("context_id",x->context);
  N("stream_id",x->stream);N("correlation_id",x->correlation);N("runtime_correlation_id",x->runtime_correlation);fprintf(f,"\"graph_id\":%u}",x->graph);
 }fputs("],\"copy_calls\":[",f);
 for(unsigned i=0;i<state.copy_call_count;i++){CopyCall*x=&state.copy_calls[i];fputs(i?",{":"{",f);
  N("cbid",x->cbid);N("correlation_id",x->correlation);N("context_id",x->context);N("stream_id",x->stream);N("copy_kind",x->kind);N("bytes",x->bytes);N("sequence",x->sequence);
  fprintf(f,"\"capture_active\":%s,\"result\":%d}",x->captured?"true":"false",x->result);
 }fputs("],\"memory_record_version\":6,\"copy_intervals_excluded_from_kernel_union\":true,",f);
 #undef N
 #define N(key,value) fprintf(f,"\"" key "\":%"PRIu64",",(uint64_t)(value))
 fputs("\"node_type_policy\":\"enumerated_source_driver_query_plus_historical_clone_activity\",\"raw_resource_observations\":[",f);
 for(unsigned i=0;i<state.node_event_count;i++){RawNodeEvent*x=&state.node_events[i];fputs(i?",{":"{",f);N("callback_id",x->cbid);N("graph_id",x->graph);N("node_id",x->node);N("original_node_id",x->original);fputs("\"raw_node_type\":",f);if(x->cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATE_STARTING||x->cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED||x->cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED)fprintf(f,"%u,",x->raw_type);else fputs("null,",f);N("host_thread_id",x->thread);N("sequence",x->sequence);fprintf(f,"\"identity_bound\":%s}",x->node?"true":"false");}fputs("],\"driver_node_type_queries\":[",f);
 for(unsigned i=0;i<state.type_query_count;i++){TypeQuery*x=&state.type_queries[i];fputs(i?",{":"{",f);N("graph_id",x->graph);N("node_id",x->node);N("driver_cbid",x->cbid);N("snapshot_ordinal",x->snapshot);N("host_thread_id",x->thread);N("sequence",x->sequence);N("timestamp_ns",x->timestamp);fprintf(f,"\"status\":%d,\"queried_type\":",x->status);if(x->status==0&&x->matched)fprintf(f,"%d",x->type);else fputs("null",f);fprintf(f,",\"handle_matched\":%s}",x->matched?"true":"false");}fputs("],\"pre_replay_type_snapshots\":[",f);
 for(unsigned i=0;i<state.type_snapshot_count;i++){TypeSnapshot*x=&state.type_snapshots[i];fputs(i?",{":"{",f);N("ordinal",x->ordinal);N("node_count",x->nodes);N("queried_nodes",x->queried);N("clone_derived_nodes",x->derived);N("unassigned_nodes",x->unassigned);N("begin_sequence",x->begin_sequence);N("end_sequence",x->end_sequence);N("begin_timestamp_ns",x->begin_timestamp);N("end_timestamp_ns",x->end_timestamp);fprintf(f,"\"complete\":%s}",x->complete?"true":"false");}fputs("],",f);
 N("type_query_main_thread_id",state.main_thread);
 fputs("\"creator_provenance\":{\"policy\":\"captured_driver_307_kernel_281_memcpy_crosschecked_by_driver_query\",\"require_driver_queries\":true,",f);N("frame_count",creator_frame_count(state.creator));N("binding_count",creator_binding_count(state.creator));N("probes",creator_probes(state.creator));N("memory_bytes",creator_memory(state.creator));fprintf(f,"\"complete\":%s,\"error\":",state.creator_complete?"true":"false");const char*ce=creator_error(state.creator);if(ce)fprintf(f,"\"%s\"",ce);else fputs("null",f);fputs(",\"frames\":[",f);
 for(unsigned i=0;i<creator_frame_count(state.creator);i++){const CreatorFrame*x=creator_frame_at(state.creator,i);fputs(i?",{":"{",f);N("host_thread_id",x->thread_id);N("context_id",x->context_id);N("stream_id",x->stream_id);N("correlation_id",x->correlation_id);N("driver_cbid",x->cbid);N("capture_active",x->capture_active);N("enter_sequence",x->enter_sequence);N("created_sequence",x->created_sequence);N("exit_sequence",x->exit_sequence);N("graph_id",x->graph_id);N("node_id",x->node_id);N("raw_callback_node_type",x->raw_callback_type);N("derived_node_type",x->derived_type);N("closed",x->closed);N("query_checks",x->query_checks);N("last_query_sequence",x->last_query_sequence);fprintf(f,"\"status\":%d}",x->status);}fputs("]},",f);
 #undef N
 fprintf(f,"\"index\":{\"qualified\":%s,\"kernel_union_ns\":",state.complete?"true":"false");if(state.complete)fprintf(f,"%"PRIu64,state.union_ns);else fputs("null",f);fprintf(f,",\"logical_launches\":%u,\"probes\":%"PRIu64",\"memory_bytes\":%zu,\"error\":",state.launch_count,index_probes(state.index),index_memory(state.index));const char*e=index_error(state.index);if(e)fprintf(f,"\"%s\"",e);else fputs("null",f);fputs("},\"supported_control_kernel_trace_complete\":",f);json_bool(f,state.complete);fputs(",\"full_request_kernel_time_established\":false,\"model_request_qualified\":false,\"total_physical_gpu_work_established\":false,\"scope\":\"fixed_source_graph_application_host_enqueued_kernels\"}\n",f);
 if(ferror(f)||fflush(f)){state.write_error=1;state.passed=state.complete=0;return 0;}return 1;
}
