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
CUptiResult CUPTIAPI cuptiGetGraphNodeId(CUgraphNode node,uint64_t *id){*id=(uint64_t)(uintptr_t)node;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetGraphId(CUgraph graph,uint32_t *id){*id=(uint32_t)(uintptr_t)graph;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetGraphExecId(CUgraphExec graph,uint32_t *id){*id=(uint32_t)(uintptr_t)graph;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityGetNumDroppedRecords(CUcontext context,uint32_t stream,size_t *value){(void)context;(void)stream;*value=drop_count;drop_count=0;return !strcmp(test,"drop_query_failure")?CUPTI_ERROR_UNKNOWN:CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiActivityGetNextRecord(uint8_t *buffer,size_t valid,CUpti_Activity **record){(void)buffer;(void)valid;if(!strcmp(test,"parser_failure"))return CUPTI_ERROR_INVALID_KIND;if(record_index>=record_count)return CUPTI_ERROR_MAX_LIMIT_REACHED;*record=(CUpti_Activity*)&records[record_index++];return CUPTI_SUCCESS;}
static void launch(unsigned correlation,unsigned stream){
 CUresult result=CUDA_SUCCESS;cuLaunchKernel_params params={0};params.hStream=(CUstream)(uintptr_t)stream;
 CUpti_CallbackData data={0};data.callbackSite=CUPTI_API_EXIT;data.functionParams=&params;data.functionReturnValue=&result;data.functionName="cuLaunchKernel";data.context=(CUcontext)1;data.contextUid=9;data.correlationId=correlation;
 subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,!strcmp(test,"unqualified_launch_variant")?CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel_ptsz:CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel,&data);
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
static void context_event(int created){CUpti_ResourceData r={0};r.context=(CUcontext)1;subscriber(NULL,CUPTI_CB_DOMAIN_RESOURCE,created?CUPTI_CBID_RESOURCE_CONTEXT_CREATED:CUPTI_CBID_RESOURCE_CONTEXT_DESTROY_STARTING,&r);}
static void event(unsigned correlation,unsigned stream,unsigned graph,unsigned node,unsigned grid){CUpti_ActivityKernel9*k=&records[record_count++];k->kind=CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL;k->deviceId=0;k->contextId=9;k->streamId=stream;k->start=now+1;k->end=now+3;now+=5;k->gridId=grid;k->correlationId=correlation;k->graphId=graph;k->graphNodeId=node;}
int main(int argc,char**argv){
 if(argc!=2)return 64;
 test=argv[1];
 if(!request_capture_diagnostic_start_v1())return 64;
 capture_hardware("GPU-00000000-0000-0000-0000-000000000004",13000,8,0);
 if(!capture_start("main_plus_atexit"))return 65;
 capture_first_cuda();
 const char*setup_ops[]={"DRIVER_INIT_ERROR","DRIVER_VERSION_ERROR","DRIVER_DEVICE_COUNT_ERROR","DRIVER_DEVICE_ERROR","DRIVER_DEVICE_NAME_ERROR","DRIVER_COMPUTE_MAJOR_ERROR","DRIVER_COMPUTE_MINOR_ERROR","DRIVER_UUID_ERROR","DRIVER_PRIMARY_RETAIN_ERROR"};for(unsigned i=0;i<9;i++)capture_driver_result(setup_ops[i],0);
 context_event(1);capture_mark(10);
 launch(101,1);event(101,1,0,0,1);capture_known_sync(1,!strcmp(test,"main_sync_failed")?1:0);capture_value(1,1,1);
 capture_mark(20);capture_mark(30);capture_mark(40);
 launch(102,1);event(102,1,0,0,2);capture_known_sync(2,!strcmp(test,"atexit_sync_failed")?1:0);capture_value(2,2,!strcmp(test,"wrong_value")?3:2);
 capture_mark(50);capture_driver_result("DRIVER_PRIMARY_RELEASE_ERROR",0);
 if(strcmp(test,"missing_context_destroy"))context_event(0);
 capture_mark(60);capture_mark(70);capture_mark(80);
 capture_shutdown_closing(1,strcmp(test,"primary_not_released")!=0,!strcmp(test,"driver_not_shutdown")?0:4);capture_mark(90);
 if(!strcmp(test,"unmatched_kernel"))records[0].correlationId=999;
 if(!strcmp(test,"duplicate_kernel"))records[1]=records[0];
 if(!strcmp(test,"main_kernel_after_readback"))records[0].end=now-1;
 if(!strcmp(test,"late_kernel_before_atexit"))records[1].start=100;
 if(!strcmp(test,"kernel_past_shutdown"))records[1].end=now+100;
 if(!strcmp(test,"missing_kernel"))record_count=1;
 if(!strcmp(test,"drop_positive"))drop_count=1;
 int passed=capture_finish();
 if(!strcmp(test,"post_guard_kernel"))launch(999,1);
 if(!strcmp(test,"post_guard_context"))context_event(1);
 if(!strcmp(test,"post_guard_buffer")){uint8_t*b=NULL;size_t z=0,m=0;request(&b,&z,&m);}
 if(!strcmp(test,"post_guard_completion"))complete(NULL,0,NULL,0,0);
 if(!strcmp(test,"post_guard_api"))capture_driver_result("TEST_DRIVER_OPERATION",0);
 int written=capture_write(stderr);return written?(passed?0:2):1;
}
