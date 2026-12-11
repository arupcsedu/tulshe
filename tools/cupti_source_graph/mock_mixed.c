#define _GNU_SOURCE
/* CPU-only test double. This file is never part of a GPU build. */
#include "collector.h"
#include <cupti_driver_cbid.h>
#include <cupti_runtime_cbid.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <unistd.h>
static const char *test;
static CUpti_CallbackFunc subscriber;
static CUpti_BuffersCallbackRequestFunc request;
static CUpti_BuffersCallbackCompleteFunc complete;
static CUpti_ActivityKernel9 records[32];
static CUpti_ActivityMemcpy6 memory_records[16];static CUpti_Activity*record_pointers[64];static unsigned kernel_n,memory_n;
static unsigned record_count,record_index,subscribed,flushed,drop_count;
static uint64_t now=100;
static pthread_mutex_t hold_mutex=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t hold_condition=PTHREAD_COND_INITIALIZER;
static int helper_held,helper_release,capturing;
static unsigned type_driver_calls;
static void graph_node(unsigned,unsigned,unsigned);
int __real_posix_memalign(void **,size_t,size_t);
int __wrap_posix_memalign(void **p,size_t alignment,size_t bytes){if(!strcmp(test,"allocator_failure"))return ENOMEM;return __real_posix_memalign(p,alignment,bytes);}
CUptiResult CUPTIAPI cuptiSubscribe(CUpti_SubscriberHandle *handle,CUpti_CallbackFunc callback,void *userdata){(void)userdata;if(subscribed)return CUPTI_ERROR_MULTIPLE_SUBSCRIBERS_NOT_SUPPORTED;subscribed=1;subscriber=callback;*handle=(CUpti_SubscriberHandle)1;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiUnsubscribe(CUpti_SubscriberHandle handle){(void)handle;if(!strcmp(test,"unsubscribe_failure"))return CUPTI_ERROR_UNKNOWN;subscribed=0;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetVersion(uint32_t *version){*version=CUPTI_API_VERSION;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetTimestamp(uint64_t *timestamp){*timestamp=now;now+=10;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityRegisterCallbacks(CUpti_BuffersCallbackRequestFunc r,CUpti_BuffersCallbackCompleteFunc c){request=r;complete=c;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiEnableDomain(uint32_t enable,CUpti_SubscriberHandle handle,CUpti_CallbackDomain domain){(void)enable;(void)handle;(void)domain;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivitySetAttribute(CUpti_ActivityAttribute attribute,size_t *bytes,void *value){(void)attribute;(void)bytes;(void)value;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityEnable(CUpti_ActivityKind kind){(void)kind;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityDisable(CUpti_ActivityKind kind){(void)kind;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetStreamIdEx(CUcontext context,CUstream stream,uint8_t per_thread,uint32_t *id){(void)context;(void)per_thread;*id=(uint32_t)(uintptr_t)stream;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetGraphNodeId(CUgraphNode node,uint64_t *id){
 if(!strcmp(test,"drain_inflight")&&(uintptr_t)node==10000){pthread_mutex_lock(&hold_mutex);helper_held=1;pthread_cond_broadcast(&hold_condition);while(!helper_release)pthread_cond_wait(&hold_condition,&hold_mutex);pthread_mutex_unlock(&hold_mutex);}
 *id=(uint64_t)(uintptr_t)node;if(!strcmp(test,"authoritative_handle_differs")&&*id>=10000)*id-=10000;return CUPTI_SUCCESS;
}
CUptiResult CUPTIAPI cuptiGetGraphId(CUgraph graph,uint32_t *id){*id=(uint32_t)(uintptr_t)graph;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetGraphExecId(CUgraphExec graph,uint32_t *id){*id=(uint32_t)(uintptr_t)graph;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityGetNumDroppedRecords(CUcontext context,uint32_t stream,size_t *value){(void)context;(void)stream;*value=drop_count;drop_count=0;return !strcmp(test,"drop_query_failure")?CUPTI_ERROR_UNKNOWN:CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityGetNextRecord(uint8_t *buffer,size_t valid,CUpti_Activity **record){(void)buffer;(void)valid;if(!strcmp(test,"parser_failure"))return CUPTI_ERROR_INVALID_KIND;if(record_index>=record_count)return CUPTI_ERROR_MAX_LIMIT_REACHED;*record=record_pointers[record_index++];return CUPTI_SUCCESS;}
static void launch(unsigned correlation,unsigned stream){
 CUresult result=CUDA_SUCCESS;cuLaunchKernel_params params={0};params.hStream=(CUstream)(uintptr_t)stream;
 CUpti_CallbackData data={0};data.callbackSite=CUPTI_API_EXIT;data.functionParams=&params;data.functionReturnValue=&result;data.functionName="cuLaunchKernel";data.context=(CUcontext)1;data.contextUid=9;data.correlationId=correlation;
 unsigned id=!strcmp(test,"unqualified_launch_variant")?CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel_ptsz:CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel;
 data.callbackSite=CUPTI_API_ENTER;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,id,&data);
 if(capturing)graph_node(7,correlation,0);
 data.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,id,&data);
}
static void graph_launch(unsigned correlation){
 CUresult result=CUDA_SUCCESS;cuGraphLaunch_params params={0};params.hGraph=(CUgraphExec)20;params.hStream=(CUstream)1;
 CUpti_CallbackData data={0};data.callbackSite=CUPTI_API_EXIT;data.functionParams=&params;data.functionReturnValue=&result;data.functionName="cuGraphLaunch";data.context=(CUcontext)1;data.contextUid=9;data.correlationId=correlation;
 subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch,&data);
}
static void capture_state(int beginning){
 capturing=beginning;
 CUresult result=CUDA_SUCCESS;cuStreamBeginCapture_v2_params begin={0};begin.hStream=(CUstream)1;
 cuStreamEndCapture_params end={0};end.hStream=(CUstream)1;
 CUpti_CallbackData data={0};data.callbackSite=CUPTI_API_EXIT;data.functionParams=beginning?(void*)&begin:(void*)&end;data.functionReturnValue=&result;data.functionName=beginning?"cuStreamBeginCapture_v2":"cuStreamEndCapture";
 subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,beginning?CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_v2:CUPTI_DRIVER_TRACE_CBID_cuStreamEndCapture,&data);
}
static void graph_node(unsigned graph,unsigned node,unsigned original){
 CUpti_GraphData graph_data={0};graph_data.graph=(CUgraph)(uintptr_t)graph;graph_data.node=(CUgraphNode)(uintptr_t)node;graph_data.originalNode=(CUgraphNode)(uintptr_t)original;graph_data.nodeType=0;
 if(!strcmp(test,"authoritative_handle_differs")&&graph==7)graph_data.node=(CUgraphNode)(uintptr_t)(node+10000);
 CUpti_ResourceData data={0};data.resourceDescriptor=&graph_data;
 if(!original){graph_data.nodeType=(node==101||node==201)?CU_GRAPH_NODE_TYPE_MEMCPY:CU_GRAPH_NODE_TYPE_KERNEL;subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,CUPTI_CBID_RESOURCE_GRAPHNODE_CREATE_STARTING,&data);graph_data.nodeType=0;}
 subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,original?CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED:CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED,&data);
}
CUptiResult CUPTIAPI cuptiActivityFlushAll(uint32_t flags){
 (void)flags;if(!strcmp(test,"flush_failure"))return CUPTI_ERROR_UNKNOWN;
 if(!flushed++&&record_count){
  uint8_t *buffer=NULL;size_t size=0,maximum=0;request(&buffer,&size,&maximum);
  if(!buffer)drop_count+=record_count;
  else if(strcmp(test,"outstanding_buffer")){record_index=0;complete(NULL,0,buffer,size,record_count*sizeof(records[0]));}
  if(!strcmp(test,"late_launch"))launch(888,1);
 }
 return CUPTI_SUCCESS;
}

CUptiResult CUPTIAPI cuptiGetContextId(CUcontext context,uint32_t*id){if(!context)return CUPTI_ERROR_INVALID_CONTEXT;*id=9;return CUPTI_SUCCESS;}
static void runtime_call(unsigned cbid,void*params,unsigned correlation,int entering,const char*name){
 cudaError_t result=cudaSuccess;CUpti_CallbackData data={0};data.callbackSite=entering?CUPTI_API_ENTER:CUPTI_API_EXIT;data.functionParams=params;data.functionReturnValue=&result;data.functionName=name;data.context=(CUcontext)1;data.contextUid=!strcmp(test,"runtime_context_helper")?0:9;data.correlationId=correlation;
 subscriber(NULL,CUPTI_CB_DOMAIN_RUNTIME_API,cbid,&data);
}
static void runtime_kernel(unsigned runtime_corr,unsigned driver_corr,unsigned stream){
 cudaLaunchKernel_v7000_params p={0};p.stream=(cudaStream_t)(uintptr_t)stream;
 runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernel_v7000,&p,runtime_corr,1,"cudaLaunchKernel");
 if(driver_corr&&strcmp(test,"runtime_only_alias"))launch(!strcmp(test,"different_runtime_correlation")?driver_corr+100000:driver_corr,!strcmp(test,"runtime_wrong_stream")?2:stream);
 if(!strcmp(test,"runtime_multiple_drivers"))launch(driver_corr+10000,stream);
 if(strcmp(test,"runtime_missing_exit"))runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernel_v7000,&p,runtime_corr,0,"cudaLaunchKernel");
}
static void runtime_capture(int beginning){
 cudaStreamBeginCapture_v10000_params p={0};p.stream=(cudaStream_t)1;p.mode=cudaStreamCaptureModeGlobal;
 cudaGraph_t graph=(cudaGraph_t)7;cudaStreamEndCapture_v10000_params e={0};e.stream=(cudaStream_t)1;e.pGraph=&graph;
 unsigned id=beginning?CUPTI_RUNTIME_TRACE_CBID_cudaStreamBeginCapture_v10000:CUPTI_RUNTIME_TRACE_CBID_cudaStreamEndCapture_v10000;
 void*params=beginning?(void*)&p:(void*)&e;const char*name=beginning?"cudaStreamBeginCapture":"cudaStreamEndCapture";
 runtime_call(id,params,300+beginning,1,name);if(strcmp(test,"runtime_only"))capture_state(beginning);runtime_call(id,params,300+beginning,0,name);
}
static void runtime_instantiate(void){
 cudaGraphExec_t executable=(cudaGraphExec_t)20;cudaGraphInstantiateWithFlags_v11040_params p={&executable,(cudaGraph_t)7,cudaGraphInstantiateFlagAutoFreeOnLaunch};
 runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaGraphInstantiateWithFlags_v11040,&p,400,1,"cudaGraphInstantiateWithFlags");
 if(strcmp(test,"runtime_only")){
  CUresult result=CUDA_SUCCESS;CUgraphExec out=(CUgraphExec)20;cuGraphInstantiateWithFlags_params dp={&out,(CUgraph)7,CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH};CUpti_CallbackData d={0};d.callbackSite=CUPTI_API_EXIT;d.functionParams=&dp;d.functionReturnValue=&result;d.functionName="cuGraphInstantiateWithFlags";
  subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags,&d);
 }
 runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaGraphInstantiateWithFlags_v11040,&p,400,0,"cudaGraphInstantiateWithFlags");
}
static void runtime_graph(unsigned rc,unsigned dc){
 cudaGraphLaunch_v10000_params p={(cudaGraphExec_t)20,(cudaStream_t)1};runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaGraphLaunch_v10000,&p,rc,1,"cudaGraphLaunch");if(dc)graph_launch(dc);runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaGraphLaunch_v10000,&p,rc,0,"cudaGraphLaunch");
}

static void context_event(int created){CUpti_ResourceData r={0};r.context=(CUcontext)1;subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,created?CUPTI_CBID_RESOURCE_CONTEXT_CREATED:CUPTI_CBID_RESOURCE_CONTEXT_DESTROY_STARTING,&r);}
static void event(unsigned correlation,unsigned stream,unsigned graph,unsigned node,unsigned grid){CUpti_ActivityKernel9*k=&records[kernel_n++];record_pointers[record_count++]=(CUpti_Activity*)k;k->kind=CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL;k->deviceId=0;k->contextId=9;k->streamId=stream;k->start=now+1;k->end=now+3;now+=5;k->gridId=grid;k->correlationId=correlation;k->graphId=graph;k->graphNodeId=node;}
static void*held_resource(void*unused){(void)unused;graph_node(9,10000,0);return NULL;}
static void*release_resource(void*unused){(void)unused;struct timespec pause={0,30000000};nanosleep(&pause,NULL);pthread_mutex_lock(&hold_mutex);helper_release=1;pthread_cond_broadcast(&hold_condition);pthread_mutex_unlock(&hold_mutex);return NULL;}
static void copy_api(unsigned kind,unsigned correlation){
 CUresult result=CUDA_SUCCESS;cuMemcpyHtoD_v2_params h={0};cuMemcpyDtoH_v2_params d={0};cuMemcpyDtoDAsync_v2_params g={0};h.ByteCount=d.ByteCount=g.ByteCount=4;g.hStream=(CUstream)1;
 CUpti_CallbackData x={0};x.callbackSite=CUPTI_API_EXIT;x.functionReturnValue=&result;x.context=(CUcontext)1;x.contextUid=9;x.correlationId=correlation;
 unsigned cbid=kind==1?CUPTI_DRIVER_TRACE_CBID_cuMemcpyHtoD_v2:kind==2?CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoH_v2:CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoDAsync_v2;
 x.functionParams=kind==1?(void*)&h:kind==2?(void*)&d:(void*)&g;x.functionName=kind==1?"cuMemcpyHtoD_v2":kind==2?"cuMemcpyDtoH_v2":"cuMemcpyDtoDAsync_v2";
 x.callbackSite=CUPTI_API_ENTER;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&x);
 if(capturing&&kind==8)graph_node(7,101,0);
 x.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&x);
}
static void copy_event(unsigned kind,unsigned correlation,unsigned graph,unsigned node){
 CUpti_ActivityMemcpy6*x=&memory_records[memory_n++];record_pointers[record_count++]=(CUpti_Activity*)x;
 x->kind=CUPTI_ACTIVITY_KIND_MEMCPY;x->copyKind=kind;x->srcKind=kind==1?1:3;x->dstKind=kind==2?1:3;x->flags=kind==8?1:0;x->bytes=4;x->copyCount=1;
 x->start=now+1;x->end=now+3;now+=5;x->deviceId=0;x->contextId=9;x->streamId=kind==8?1:0;x->correlationId=correlation;x->graphId=graph;x->graphNodeId=node;
}
static void instantiate_driver(void){
 CUresult result=CUDA_SUCCESS;CUgraphExec out=(CUgraphExec)20;cuGraphInstantiateWithFlags_params p={&out,(CUgraph)7,CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH};CUpti_CallbackData d={0};d.callbackSite=CUPTI_API_EXIT;d.functionParams=&p;d.functionReturnValue=&result;d.functionName="cuGraphInstantiateWithFlags";
 subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags,&d);
}
static void*other_type_exit(void*data){subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphNodeGetType,data);return NULL;}
CUresult CUDAAPI cuGraphNodeGetType(CUgraphNode node,CUgraphNodeType*type){
 type_driver_calls++;
 if((uintptr_t)node<100||(uintptr_t)node>102)_exit(97);
 *type=((uintptr_t)node==101||(uintptr_t)node==201)?CU_GRAPH_NODE_TYPE_MEMCPY:CU_GRAPH_NODE_TYPE_KERNEL;
 if(!strcmp(test,"unsupported_extra")&&(uintptr_t)node==203)*type=CU_GRAPH_NODE_TYPE_EMPTY;
 if(!strcmp(test,"node_type_unknown")&&(uintptr_t)node==100)*type=CU_GRAPH_NODE_TYPE_MEMSET;
 if(!strcmp(test,"creator_query_type_mismatch")&&(uintptr_t)node==101)*type=CU_GRAPH_NODE_TYPE_KERNEL;
 CUresult result=CUDA_SUCCESS;cuGraphNodeGetType_params p={node,type};CUpti_CallbackData d={0};d.callbackSite=CUPTI_API_EXIT;d.functionParams=&p;d.functionReturnValue=&result;d.functionName="cuGraphNodeGetType";d.context=(CUcontext)1;d.contextUid=9;
 d.callbackSite=CUPTI_API_ENTER;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphNodeGetType,&d);
 d.callbackSite=CUPTI_API_EXIT;if(!strcmp(test,"other_thread_type_exit")){pthread_t t;pthread_create(&t,NULL,other_type_exit,&d);pthread_join(t,NULL);}else if(strcmp(test,"missing_type_exit"))subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphNodeGetType,&d);
 return result;
}
int main(int argc,char**argv){
 if(argc!=2)return 64;
 test=argv[1];if(!capture_start("mixed_source_graph_gpu0"))return 65;capture_first_cuda();capture_hardware("GPU-00000000-0000-0000-0000-000000000000",13000,8,0);
 const char*setup[]={"DRIVER_INIT_ERROR","DRIVER_VERSION_ERROR","DRIVER_DEVICE_COUNT_ERROR","DRIVER_DEVICE_ERROR","DRIVER_DEVICE_NAME_ERROR","DRIVER_COMPUTE_MAJOR_ERROR","DRIVER_COMPUTE_MINOR_ERROR","DRIVER_UUID_ERROR"};for(unsigned i=0;i<8;i++)capture_driver_result(setup[i],0);
 context_event(1);copy_api(1,11);copy_event(1,11,0,0);copy_api(1,12);copy_event(1,12,0,0);
 capture_state(1);launch(100,1);copy_api(8,101);launch(102,1);capture_state(0);
 for(unsigned n=0;n<3;n++){graph_node(8,200+n,0);graph_node(8,200+n,100+n);}graph_node(8,203,0);graph_node(8,204,0);
 if(!strcmp(test,"source_extra"))graph_node(7,103,0);
 for(unsigned n=0;n<3;n++){CUgraphNodeType type;cuGraphNodeGetType((CUgraphNode)(uintptr_t)(100+n),&type);}
 if(!strcmp(test,"destroyed_clone")||!strcmp(test,"representative")){CUpti_GraphData g={0};g.graph=(CUgraph)8;g.node=(CUgraphNode)201;CUpti_ResourceData r={0};r.resourceDescriptor=&g;subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,CUPTI_CBID_RESOURCE_GRAPHNODE_DESTROY_STARTING,&r);}
 instantiate_driver();if(!strcmp(test,"expired_extra")||!strcmp(test,"expired_source")){CUpti_GraphData g={0};g.graph=(CUgraph)8;g.node=(CUgraphNode)(uintptr_t)(!strcmp(test,"expired_source")?100:203);if(!strcmp(test,"expired_source"))g.graph=(CUgraph)7;CUpti_ResourceData r={0};r.resourceDescriptor=&g;subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,CUPTI_CBID_RESOURCE_GRAPHNODE_DESTROY_STARTING,&r);}
 capture_control_graph((CUgraph)7,(CUgraphExec)20,(CUgraphNode)100,(CUgraphNode)101,(CUgraphNode)102);
 int query_failed=0;for(unsigned r=0;r<4;r++){if(!capture_query_live_nodes()){query_failed=1;break;}graph_launch(2000+r);event(2000+r,17,8,200,2);copy_event(8,2000+r,8,201);event(2000+r,17,8,202,4);if(!strcmp(test,"source_late_mutation")&&r==0)graph_node(7,103,0);}
 if(!query_failed){copy_api(2,21);copy_event(2,21,0,0);copy_api(2,22);copy_event(2,22,0,0);capture_counters(4,5);}
 if(!strcmp(test,"positive_lifetime")||!strcmp(test,"representative")){for(unsigned graph=7;graph<=8;graph++){CUpti_GraphData g={0};g.graph=(CUgraph)(uintptr_t)graph;CUpti_ResourceData r={0};r.resourceDescriptor=&g;subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,CUPTI_CBID_RESOURCE_GRAPH_DESTROY_STARTING,&r);}}
 capture_final_sync(1);context_event(0);
 if(!strcmp(test,"unmatched_copy"))memory_records[2].correlationId=999;
 if(!strcmp(test,"wrong_copy_node"))memory_records[2].graphNodeId=200;
 if(!strcmp(test,"extra_copy"))memory_records[2].graphNodeId=203;
 if(!strcmp(test,"extra_kernel"))records[0].graphNodeId=203;
 if(!strcmp(test,"copy_wrong_bytes"))memory_records[2].bytes=8;
 if(!strcmp(test,"copy_wrong_count"))memory_records[2].copyCount=2;
 if(!strcmp(test,"duplicate_copy"))memory_records[3]=memory_records[2];
 if(!strcmp(test,"copy_after_readback"))memory_records[2].end=now+100;
 if(!strcmp(test,"copy_runtime_alias"))memory_records[2].runtimeCorrelationId=7;
 if(!strcmp(test,"kernel_for_copy"))records[0].graphNodeId=201;
 if(!strcmp(test,"unmatched_kernel"))records[0].correlationId=999;
 if(!strcmp(test,"drop_positive"))drop_count=1;
 if(!strcmp(test,"wrong_host_memory_kind"))memory_records[0].dstKind=1;
 if(!strcmp(test,"wrong_graph_copy_memory_kind"))memory_records[2].srcKind=1;
 if(!strcmp(test,"handled_interrupt"))capture_error("CONTROL_INTERRUPTED");
 int passed=capture_finish();
 if(!strcmp(test,"post_guard_copy"))copy_api(1,999);
 if(!strcmp(test,"post_guard_kernel"))launch(999,1);
 if(!strcmp(test,"post_guard_context"))context_event(1);
 if(!strcmp(test,"post_guard_buffer")){uint8_t*b=NULL;size_t z=0,m=0;request(&b,&z,&m);}
 if(!strcmp(test,"missing_type_exit")||!strcmp(test,"other_thread_type_exit")||!strcmp(test,"expired_source")||!strcmp(test,"source_extra")||!strcmp(test,"creator_query_type_mismatch")){if(kernel_n||memory_n!=2)return 96;}
 int written=capture_write(stderr);return written?(passed?0:2):1;
}
