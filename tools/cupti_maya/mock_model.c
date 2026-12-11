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
static unsigned record_count,record_index,subscribed,flushed,drop_count;
static uint64_t now=100;
static pthread_mutex_t hold_mutex=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t hold_condition=PTHREAD_COND_INITIALIZER;
static int helper_held,helper_release,capturing;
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
 *id=(uint64_t)(uintptr_t)node;return CUPTI_SUCCESS;
}
CUptiResult CUPTIAPI cuptiGetGraphId(CUgraph graph,uint32_t *id){*id=(uint32_t)(uintptr_t)graph;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetGraphExecId(CUgraphExec graph,uint32_t *id){*id=(uint32_t)(uintptr_t)graph;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityGetNumDroppedRecords(CUcontext context,uint32_t stream,size_t *value){(void)context;(void)stream;*value=drop_count;drop_count=0;return !strcmp(test,"drop_query_failure")?CUPTI_ERROR_UNKNOWN:CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityGetNextRecord(uint8_t *buffer,size_t valid,CUpti_Activity **record){(void)buffer;(void)valid;if(!strcmp(test,"parser_failure"))return CUPTI_ERROR_INVALID_KIND;if(record_index>=record_count)return CUPTI_ERROR_MAX_LIMIT_REACHED;*record=(CUpti_Activity*)&records[record_index++];return CUPTI_SUCCESS;}
static void launch(unsigned correlation,unsigned stream){
 CUresult result=CUDA_SUCCESS;cuLaunchKernel_params params={0};params.hStream=(CUstream)(uintptr_t)stream;
 CUpti_CallbackData data={0};data.callbackSite=CUPTI_API_EXIT;data.functionParams=&params;data.functionReturnValue=&result;data.functionName="cuLaunchKernel";data.context=(CUcontext)1;data.contextUid=9;data.correlationId=correlation;
 unsigned cbid=!strcmp(test,"unqualified_launch_variant")?CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel_ptsz:CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel;data.callbackSite=CUPTI_API_ENTER;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&data);
 if(capturing&&(!strcmp(test,"node_type_unknown")?correlation!=500:1))graph_node(7,correlation-500+100,0);
 data.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&data);
}
static void graph_launch(unsigned correlation){
 CUresult result=CUDA_SUCCESS;cuGraphLaunch_params params={0};params.hGraph=(CUgraphExec)20;params.hStream=(CUstream)1;
 CUpti_CallbackData data={0};data.callbackSite=CUPTI_API_EXIT;data.functionParams=&params;data.functionReturnValue=&result;data.functionName="cuGraphLaunch";data.context=(CUcontext)1;data.contextUid=9;data.correlationId=correlation;
 data.callbackSite=CUPTI_API_ENTER;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch,&data);data.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch,&data);
}
static void capture_state(int beginning){
 capturing=beginning;
 CUresult result=CUDA_SUCCESS;cuStreamBeginCapture_v2_params begin={0};begin.hStream=(CUstream)1;
 cuStreamEndCapture_params end={0};end.hStream=(CUstream)1;
 CUpti_CallbackData data={0};data.callbackSite=CUPTI_API_EXIT;data.functionParams=beginning?(void*)&begin:(void*)&end;data.functionReturnValue=&result;data.functionName=beginning?"cuStreamBeginCapture_v2":"cuStreamEndCapture";
 unsigned cbid=beginning?CUPTI_DRIVER_TRACE_CBID_cuStreamBeginCapture_v2:CUPTI_DRIVER_TRACE_CBID_cuStreamEndCapture;data.callbackSite=CUPTI_API_ENTER;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&data);data.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&data);
}
static void graph_node(unsigned graph,unsigned node,unsigned original){
 CUpti_GraphData graph_data={0};graph_data.graph=(CUgraph)(uintptr_t)graph;graph_data.node=(CUgraphNode)(uintptr_t)node;graph_data.originalNode=(CUgraphNode)(uintptr_t)original;graph_data.nodeType=!strcmp(test,"raw_type_disagreement")?CU_GRAPH_NODE_TYPE_MEMCPY:CU_GRAPH_NODE_TYPE_KERNEL;
 CUpti_ResourceData data={0};data.resourceDescriptor=&graph_data;
 if(!original){subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,CUPTI_CBID_RESOURCE_GRAPHNODE_CREATE_STARTING,&data);}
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
  d.callbackSite=CUPTI_API_ENTER;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags,&d);d.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuGraphInstantiateWithFlags,&d);
 }
 runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaGraphInstantiateWithFlags_v11040,&p,400,0,"cudaGraphInstantiateWithFlags");
}
static void runtime_graph(unsigned rc,unsigned dc){
 cudaGraphLaunch_v10000_params p={(cudaGraphExec_t)20,(cudaStream_t)1};runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaGraphLaunch_v10000,&p,rc,1,"cudaGraphLaunch");if(dc)graph_launch(dc);runtime_call(CUPTI_RUNTIME_TRACE_CBID_cudaGraphLaunch_v10000,&p,rc,0,"cudaGraphLaunch");
}

static void captured_copy(int unsupported){
 CUresult result=CUDA_SUCCESS;cuMemcpyDtoDAsync_v2_params p={0};p.hStream=(CUstream)1;p.ByteCount=4;cuMemcpyAsync_params generic={0};generic.hStream=(CUstream)1;generic.ByteCount=4;
 unsigned cbid=unsupported?CUPTI_DRIVER_TRACE_CBID_cuMemcpyAsync:CUPTI_DRIVER_TRACE_CBID_cuMemcpyDtoDAsync_v2;
 CUpti_CallbackData d={0};d.functionParams=unsupported?(void*)&generic:(void*)&p;d.functionReturnValue=&result;d.functionName=unsupported?"cuMemcpyAsync":"cuMemcpyDtoDAsync_v2";d.context=(CUcontext)1;d.contextUid=9;d.correlationId=501;
 d.callbackSite=CUPTI_API_ENTER;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&d);graph_node(7,101,0);d.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&d);
}

static void context_event(int created){CUpti_ResourceData r={0};r.context=(CUcontext)1;subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,created?CUPTI_CBID_RESOURCE_CONTEXT_CREATED:CUPTI_CBID_RESOURCE_CONTEXT_DESTROY_STARTING,&r);}
static void event(unsigned correlation,unsigned stream,unsigned graph,unsigned node,unsigned grid){CUpti_ActivityKernel9*k=&records[record_count++];k->kind=CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL;k->deviceId=0;k->contextId=9;k->streamId=stream;k->start=now+1;k->end=now+3;now+=5;k->gridId=grid;k->correlationId=correlation;k->graphId=graph;k->graphNodeId=node;}
static void*held_resource(void*unused){(void)unused;graph_node(9,10000,0);return NULL;}
static void*release_resource(void*unused){(void)unused;struct timespec pause={0,30000000};nanosleep(&pause,NULL);pthread_mutex_lock(&hold_mutex);helper_release=1;pthread_cond_broadcast(&hold_condition);pthread_mutex_unlock(&hold_mutex);return NULL;}
int main(int argc,char**argv){
 if(argc!=2)return 64;
 test=argv[1];
 if(!request_capture_diagnostic_start_v1())return 64;
 capture_hardware("GPU-00000000-0000-0000-0000-000000000000",13000,8,0);capture_runtime_version(12080);
 capture_process_scope();capture_input_pins("1111111111111111111111111111111111111111111111111111111111111111","2222222222222222222222222222222222222222222222222222222222222222","3333333333333333333333333333333333333333333333333333333333333333",64);
 if(!capture_start(!strcmp(test,"mode4")?"maya_atexit_probe":"maya_creator_gpu0_probe"))return 65;
 capture_first_cuda();
 const char*setup_ops[]={"DRIVER_INIT_ERROR","DRIVER_VERSION_ERROR","DRIVER_DEVICE_COUNT_ERROR","DRIVER_DEVICE_ERROR","DRIVER_DEVICE_NAME_ERROR","DRIVER_COMPUTE_MAJOR_ERROR","DRIVER_COMPUTE_MINOR_ERROR","DRIVER_UUID_ERROR","DRIVER_PRIMARY_RETAIN_ERROR"};for(unsigned i=0;i<9;i++)capture_driver_result(setup_ops[i],0);
 context_event(1);capture_reference(1,1,0);capture_mark(10);capture_reference(2,1,0);
 for(unsigned n=0;n<16;n++){runtime_kernel(1000+n,1000+n,1);event(1000+n,1,0,0,n+1);}
 runtime_kernel(1016,1016,2);event(1016,2,0,0,17);
 runtime_capture(1);for(unsigned n=0;n<3;n++){if(n==1&&(!strcmp(test,"mixed_copy")||!strcmp(test,"unknown_captured_copy")))captured_copy(!strcmp(test,"unknown_captured_copy"));else runtime_kernel(500+n,500+n,1);}runtime_capture(0);
 for(unsigned n=0;n<3;n++){graph_node(8,200+n,0);graph_node(8,200+n,100+n);}graph_node(8,203,0);runtime_instantiate();
 if(!strcmp(test,"late_graph_node"))graph_node(7,999,0);
 for(unsigned r=0;r<4;r++){runtime_graph(2000+r,2000+r);for(unsigned n=0;n<3;n++)if(n!=1||strcmp(test,"mixed_copy"))event(2000+r,17,8,200+n,n+2);}
 capture_mark(20);capture_atexit_registration();if(!strcmp(test,"extra_model")){launch(8080,3);event(8080,3,0,0,8080);}capture_mark(30);capture_mark(40);if(!strcmp(test,"diagnostic_runtime"))runtime_kernel(9999,9999,2);else launch(9999,2);event(9999,2,0,0,100);if(!strcmp(test,"diagnostic_extra")){launch(9998,2);event(9998,2,0,0,101);}capture_value(5,1,1);capture_mark(50);capture_reference(2,0,0);if(strcmp(test,"reference_missing_release"))capture_reference(1,0,0);capture_mark(60);capture_mark(70);
 capture_driver_result("DRIVER_PRIMARY_RELEASE_ERROR",0);
 context_event(0);capture_mark(80);capture_shutdown_closing(!strcmp(test,"python_error")?1:0,1,!strcmp(test,"driver_not_shutdown")?0:4);capture_mark(90);
 if(!strcmp(test,"model_overlap"))records[0].end=records[record_count-1].start+1;
 if(!strcmp(test,"diagnostic_early"))records[record_count-1].start=records[0].start;
 if(!strcmp(test,"unmatched_kernel"))records[0].correlationId=999;
 if(!strcmp(test,"duplicate_kernel"))records[1]=records[0];
 if(!strcmp(test,"wrong_graph"))records[17].graphId=55;
 if(!strcmp(test,"kernel_past_final_sync"))records[0].end=now+1000000;
 if(!strcmp(test,"drop_positive"))drop_count=1;

 pthread_t held,releaser;int draining=!strcmp(test,"drain_inflight");
 if(draining){pthread_create(&held,NULL,held_resource,NULL);pthread_mutex_lock(&hold_mutex);while(!helper_held)pthread_cond_wait(&hold_condition,&hold_mutex);pthread_mutex_unlock(&hold_mutex);pthread_create(&releaser,NULL,release_resource,NULL);}
 int passed=capture_finish();
 if(draining){pthread_join(held,NULL);pthread_join(releaser,NULL);}
 if(!strcmp(test,"post_guard_kernel"))launch(999,1);
 if(!strcmp(test,"post_guard_copy"))captured_copy(1);
 if(!strcmp(test,"post_guard_context"))context_event(1);
 if(!strcmp(test,"post_guard_node"))graph_node(99,9999,0);
 if(!strcmp(test,"post_guard_buffer")){uint8_t*b=NULL;size_t z=0,m=0;request(&b,&z,&m);}
 if(!strcmp(test,"post_guard_completion"))complete(NULL,0,NULL,0,0);
 if(!strcmp(test,"post_guard_api"))capture_driver_result("TEST_DRIVER_OPERATION",0);
 int written=capture_write(stderr);return written?(passed?0:2):1;
}

pid_t __wrap_getpid(void){return 1;}
