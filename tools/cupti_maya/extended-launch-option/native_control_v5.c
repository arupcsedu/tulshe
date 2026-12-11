#define _GNU_SOURCE
/* Original tiny PTX calibration. Native execution belongs to the root operator.
 * No model, cache, Python, shell, NVCC, process spawning or application data.
 * A raw receipt records observations; it is never a qualification assertion. */
#include <cuda.h>
#include <cuda_runtime_api.h>
#include <cupti.h>
#include <cupti_driver_cbid.h>
#include <cupti_runtime_cbid.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define MAX_CALLBACKS 4096u
#define MAX_KERNELS 64u
#define MAX_API_ACTIVITIES 8192u
#define MAX_RESOURCES 128u
#define MAX_CALLS 128u
#define POOL_COUNT 4u
#define BUFFER_BYTES (1024u*1024u)

typedef struct{uint32_t grid[3],block[3],shared,attributes;}Config;
typedef struct{uint32_t domain,cbid,site,thread,context,stream,correlation,phase;uint64_t sequence;int result,has_config,has_result;Config config;}Callback;
typedef struct{uint64_t start,end,node;int64_t grid;uint32_t device,context,stream,correlation,graph;int32_t gd[3],bd[3],shared;}Kernel;
typedef struct{uint32_t kind,cbid,process,thread,correlation,result;uint64_t start,end;}ApiActivity;
typedef struct{uint32_t cbid,graph,type,thread,phase;uint64_t node,original,sequence;}Resource;
typedef struct{const char*operation;int status;uint64_t sequence;}ApiCall;
typedef struct{uint32_t graph,type;uint64_t node,sequence;int status;}NodeQuery;
typedef struct{uint32_t slot,expected,observed;int status;uint64_t sequence;}Readback;
static struct{
 pthread_mutex_t mutex;pthread_cond_t drained;uint64_t sequence,start,finish,mono_start,mono_finish,dropped;
 atomic_uint errors;unsigned phase,callbacks_count,kernel_count,api_count,resource_count,call_count,node_query_count,readback_count;
 unsigned requested,handed,returned,denied,outstanding,active_callbacks,parser_errors,unknown_count;
 uint32_t unknown[64];Callback callbacks[MAX_CALLBACKS];Kernel kernels[MAX_KERNELS];ApiActivity api[MAX_API_ACTIVITIES];Resource resources[MAX_RESOURCES];ApiCall calls[MAX_CALLS];NodeQuery queries[4];Readback readbacks[4];
 void*pool[POOL_COUNT];unsigned busy[POOL_COUNT];CUpti_SubscriberHandle subscriber;
 int subscribed,normal_flush,forced_flush,disable_kernel,disable_driver,disable_runtime,unsubscribe,initialized,driver_version,runtime_version,major,minor,count;
 uint32_t cupti_version;uint64_t total_memory;char uuid[48],name[128];
}state={.mutex=PTHREAD_MUTEX_INITIALIZER,.drained=PTHREAD_COND_INITIALIZER,.normal_flush=-1,.forced_flush=-1,.disable_kernel=-1,.disable_driver=-1,.disable_runtime=-1,.unsubscribe=-1};
static const char ptx[]=
 ".version 8.0\n.target sm_80\n.address_size 64\n"
 ".visible .entry tulshe_extended_control(.param .u64 destination,.param .u32 value){\n"
 ".reg .pred %p; .reg .b32 %r<3>; .reg .b64 %d;\n"
 "mov.u32 %r0,%tid.x; setp.ne.u32 %p,%r0,0; @%p bra DONE;\n"
 "ld.param.u64 %d,[destination]; ld.param.u32 %r1,[value]; st.global.u32 [%d],%r1; DONE: ret; }\n";
static uint64_t mono(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))return 0;return(uint64_t)t.tv_sec*UINT64_C(1000000000)+(uint64_t)t.tv_nsec;}
static void bad(void){atomic_fetch_add(&state.errors,1);}
static int record_call(const char*operation,int status){pthread_mutex_lock(&state.mutex);if(state.call_count<MAX_CALLS)state.calls[state.call_count++]=(ApiCall){operation,status,++state.sequence};else bad();if(status)bad();pthread_mutex_unlock(&state.mutex);return status==0;}
static void phase(unsigned value){pthread_mutex_lock(&state.mutex);state.phase=value;pthread_mutex_unlock(&state.mutex);}
static void enter_callback(void){pthread_mutex_lock(&state.mutex);state.active_callbacks++;pthread_mutex_unlock(&state.mutex);}
static void leave_callback(void){pthread_mutex_lock(&state.mutex);if(!state.active_callbacks)bad();else state.active_callbacks--;if(!state.active_callbacks)pthread_cond_broadcast(&state.drained);pthread_mutex_unlock(&state.mutex);}
static int config_driver(const cuLaunchKernelEx_params*p,Config*out,CUstream*stream){if(!p||!p->config)return 0;const CUlaunchConfig*c=p->config;*out=(Config){{c->gridDimX,c->gridDimY,c->gridDimZ},{c->blockDimX,c->blockDimY,c->blockDimZ},c->sharedMemBytes,c->numAttrs};*stream=c->hStream;return 1;}
static int config_runtime(const cudaLaunchKernelExC_v11060_params*p,Config*out,CUstream*stream){if(!p||!p->config||p->config->dynamicSmemBytes>UINT32_MAX)return 0;const cudaLaunchConfig_t*c=p->config;*out=(Config){{c->gridDim.x,c->gridDim.y,c->gridDim.z},{c->blockDim.x,c->blockDim.y,c->blockDim.z},(uint32_t)c->dynamicSmemBytes,c->numAttrs};*stream=(CUstream)c->stream;return 1;}
static void CUPTIAPI callback(void*userdata,CUpti_CallbackDomain domain,CUpti_CallbackId cbid,const void*data){
 (void)userdata;enter_callback();
 if(domain==CUPTI_CB_DOMAIN_DRIVER_API||domain==CUPTI_CB_DOMAIN_RUNTIME_API){
  const CUpti_CallbackData*d=data;Callback row={0};CUstream stream=NULL;int needs_stream=0;
  row.domain=(uint32_t)domain;row.cbid=(uint32_t)cbid;row.thread=(uint32_t)syscall(SYS_gettid);
  if(!d||(d->callbackSite!=CUPTI_API_ENTER&&d->callbackSite!=CUPTI_API_EXIT)){pthread_mutex_lock(&state.mutex);bad();pthread_mutex_unlock(&state.mutex);leave_callback();return;}
  row.site=(uint32_t)d->callbackSite;row.context=d->contextUid;row.correlation=d->correlationId;
  if(domain==CUPTI_CB_DOMAIN_DRIVER_API&&cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx){row.has_config=config_driver(d->functionParams,&row.config,&stream);needs_stream=1;}
  else if(domain==CUPTI_CB_DOMAIN_DRIVER_API&&cbid==CUPTI_DRIVER_TRACE_CBID_cuLaunchKernel&&d->functionParams){const cuLaunchKernel_params*p=d->functionParams;row.config=(Config){{p->gridDimX,p->gridDimY,p->gridDimZ},{p->blockDimX,p->blockDimY,p->blockDimZ},p->sharedMemBytes,0};stream=p->hStream;row.has_config=1;needs_stream=1;}
  else if(domain==CUPTI_CB_DOMAIN_RUNTIME_API&&cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernel_v7000&&d->functionParams){const cudaLaunchKernel_v7000_params*p=d->functionParams;if(p->sharedMem<=UINT32_MAX){row.config=(Config){{p->gridDim.x,p->gridDim.y,p->gridDim.z},{p->blockDim.x,p->blockDim.y,p->blockDim.z},(uint32_t)p->sharedMem,0};stream=(CUstream)p->stream;row.has_config=1;needs_stream=1;}}
  else if(domain==CUPTI_CB_DOMAIN_RUNTIME_API&&cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernelExC_v11060){row.has_config=config_runtime(d->functionParams,&row.config,&stream);needs_stream=1;}
  else if(domain==CUPTI_CB_DOMAIN_DRIVER_API&&cbid==CUPTI_DRIVER_TRACE_CBID_cuMemsetD8Async&&d->functionParams){stream=((const cuMemsetD8Async_params*)d->functionParams)->hStream;needs_stream=1;}
  else if(domain==CUPTI_CB_DOMAIN_DRIVER_API&&cbid==CUPTI_DRIVER_TRACE_CBID_cuGraphLaunch&&d->functionParams){stream=((const cuGraphLaunch_params*)d->functionParams)->hStream;needs_stream=1;}
  if(needs_stream){if(!d->context||cuptiGetStreamIdEx(d->context,stream,0,&row.stream)!=CUPTI_SUCCESS){pthread_mutex_lock(&state.mutex);bad();pthread_mutex_unlock(&state.mutex);}if(!row.context&&d->context&&cuptiGetContextId(d->context,&row.context)!=CUPTI_SUCCESS){pthread_mutex_lock(&state.mutex);bad();pthread_mutex_unlock(&state.mutex);}}
  if(d->callbackSite==CUPTI_API_EXIT&&(domain==CUPTI_CB_DOMAIN_DRIVER_API||cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernelExC_v11060||cbid==CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernel_v7000)){row.has_result=1;row.result=d->functionReturnValue?(domain==CUPTI_CB_DOMAIN_DRIVER_API?(int)*(const CUresult*)d->functionReturnValue:(int)*(const cudaError_t*)d->functionReturnValue):-1;}
  pthread_mutex_lock(&state.mutex);row.sequence=++state.sequence;row.phase=state.phase;if(state.callbacks_count==MAX_CALLBACKS)bad();else state.callbacks[state.callbacks_count++]=row;pthread_mutex_unlock(&state.mutex);
 }else if(domain==CUPTI_CB_DOMAIN_RESOURCE&&(cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CREATED||cbid==CUPTI_CBID_RESOURCE_GRAPHNODE_CLONED)){
  const CUpti_ResourceData*r=data;const CUpti_GraphData*g=r?r->resourceDescriptor:NULL;Resource row={0};row.cbid=cbid;row.thread=(uint32_t)syscall(SYS_gettid);
  int good=g&&cuptiGetGraphId(g->graph,&row.graph)==CUPTI_SUCCESS&&cuptiGetGraphNodeId(g->node,&row.node)==CUPTI_SUCCESS;if(g){row.type=(uint32_t)g->nodeType;if(g->originalNode&&cuptiGetGraphNodeId(g->originalNode,&row.original)!=CUPTI_SUCCESS)good=0;}
  pthread_mutex_lock(&state.mutex);if(!good)bad();row.sequence=++state.sequence;row.phase=state.phase;if(state.resource_count==MAX_RESOURCES)bad();else state.resources[state.resource_count++]=row;pthread_mutex_unlock(&state.mutex);
 }
 leave_callback();
}
static void CUPTIAPI request_buffer(uint8_t**buffer,size_t*size,size_t*maximum){
 enter_callback();*buffer=NULL;*size=*maximum=0;pthread_mutex_lock(&state.mutex);state.requested++;unsigned i;for(i=0;i<POOL_COUNT;i++)if(!state.busy[i])break;if(i==POOL_COUNT){state.denied++;bad();}else{state.busy[i]=1;state.handed++;state.outstanding++;*buffer=state.pool[i];*size=BUFFER_BYTES;}pthread_mutex_unlock(&state.mutex);leave_callback();
}
static void CUPTIAPI complete_buffer(CUcontext context,uint32_t stream,uint8_t*buffer,size_t size,size_t valid){
 enter_callback();pthread_mutex_lock(&state.mutex);if(context||stream||size!=BUFFER_BYTES||valid>size)bad();pthread_mutex_unlock(&state.mutex);
 if(!context&&!stream&&size==BUFFER_BYTES&&valid<=size){CUpti_Activity*r=NULL;CUptiResult rc;while((rc=cuptiActivityGetNextRecord(buffer,valid,&r))==CUPTI_SUCCESS){pthread_mutex_lock(&state.mutex);
   if(r->kind==CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL){const CUpti_ActivityKernel9*k=(const CUpti_ActivityKernel9*)r;if(k->dynamicSharedMemory<0)bad();if(state.kernel_count==MAX_KERNELS)bad();else state.kernels[state.kernel_count++]=(Kernel){k->start,k->end,k->graphNodeId,k->gridId,k->deviceId,k->contextId,k->streamId,k->correlationId,k->graphId,{k->gridX,k->gridY,k->gridZ},{k->blockX,k->blockY,k->blockZ},k->dynamicSharedMemory};}
   else if(r->kind==CUPTI_ACTIVITY_KIND_DRIVER||r->kind==CUPTI_ACTIVITY_KIND_RUNTIME||r->kind==CUPTI_ACTIVITY_KIND_INTERNAL_LAUNCH_API){const CUpti_ActivityAPI*x=(const CUpti_ActivityAPI*)r;if(state.api_count==MAX_API_ACTIVITIES)bad();else state.api[state.api_count++]=(ApiActivity){(uint32_t)x->kind,(uint32_t)x->cbid,x->processId,x->threadId,x->correlationId,x->returnValue,x->start,x->end};}
   else if(r->kind!=CUPTI_ACTIVITY_KIND_CONTEXT&&r->kind!=CUPTI_ACTIVITY_KIND_DEVICE&&r->kind!=CUPTI_ACTIVITY_KIND_DEVICE_ATTRIBUTE&&r->kind!=CUPTI_ACTIVITY_KIND_OVERHEAD){unsigned found=0;for(unsigned i=0;i<state.unknown_count;i++)found|=state.unknown[i]==(uint32_t)r->kind;if(!found){if(state.unknown_count==64)bad();else state.unknown[state.unknown_count++]=(uint32_t)r->kind;}bad();}
   pthread_mutex_unlock(&state.mutex);
  }if(rc!=CUPTI_ERROR_MAX_LIMIT_REACHED){pthread_mutex_lock(&state.mutex);state.parser_errors++;bad();pthread_mutex_unlock(&state.mutex);}}
 size_t dropped=0;CUptiResult drop=cuptiActivityGetNumDroppedRecords(NULL,0,&dropped);pthread_mutex_lock(&state.mutex);if(drop!=CUPTI_SUCCESS||UINT64_MAX-state.dropped<dropped)bad();else state.dropped+=dropped;unsigned i;for(i=0;i<POOL_COUNT;i++)if(state.pool[i]==buffer)break;if(i==POOL_COUNT||!state.busy[i]||!state.outstanding)bad();else{state.busy[i]=0;state.returned++;state.outstanding--;}pthread_mutex_unlock(&state.mutex);leave_callback();
}
static int start(void){
 for(unsigned i=0;i<POOL_COUNT;i++)if(posix_memalign(&state.pool[i],64,BUFFER_BYTES))return 0;
 if(!record_call("CUPTI_SUBSCRIBE",cuptiSubscribe(&state.subscriber,callback,NULL)))return 0;
 state.subscribed=1;
 if(!record_call("CUPTI_VERSION",cuptiGetVersion(&state.cupti_version))||state.cupti_version!=CUPTI_API_VERSION)return 0;
 if(!record_call("CUPTI_CALLBACKS",cuptiActivityRegisterCallbacks(request_buffer,complete_buffer))||!record_call("CUPTI_DRIVER_DOMAIN",cuptiEnableDomain(1,state.subscriber,CUPTI_CB_DOMAIN_DRIVER_API))||!record_call("CUPTI_RUNTIME_DOMAIN",cuptiEnableDomain(1,state.subscriber,CUPTI_CB_DOMAIN_RUNTIME_API))||!record_call("CUPTI_RESOURCE_DOMAIN",cuptiEnableDomain(1,state.subscriber,CUPTI_CB_DOMAIN_RESOURCE)))return 0;
 if(!record_call("CUPTI_KERNEL_ENABLE",cuptiActivityEnable(CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL))||!record_call("CUPTI_DRIVER_ENABLE",cuptiActivityEnable(CUPTI_ACTIVITY_KIND_DRIVER))||!record_call("CUPTI_RUNTIME_ENABLE",cuptiActivityEnable(CUPTI_ACTIVITY_KIND_RUNTIME)))return 0;
 if(!record_call("CUPTI_START_TIMESTAMP",cuptiGetTimestamp(&state.start)))return 0;
 state.mono_start=mono();return state.mono_start!=0;
}
static int uuid_expected(const char*input){if(!input||strlen(input)!=40||strncmp(input,"GPU-",4))return 0;for(unsigned i=4;i<40;i++){if(i==12||i==17||i==22||i==27){if(input[i]!='-')return 0;}else if(!((input[i]>='0'&&input[i]<='9')||(input[i]>='a'&&input[i]<='f')))return 0;}return 1;}
static void format_uuid(const CUuuid*u,char out[48]){const unsigned char*b=(const unsigned char*)u->bytes;snprintf(out,48,"GPU-%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",b[0],b[1],b[2],b[3],b[4],b[5],b[6],b[7],b[8],b[9],b[10],b[11],b[12],b[13],b[14],b[15]);}
static void readback(CUdeviceptr output,unsigned slot,unsigned expected){unsigned observed=0;int status=(int)cuMemcpyDtoH(&observed,output,sizeof(observed));record_call("DRIVER_READBACK",status);pthread_mutex_lock(&state.mutex);if(state.readback_count==4)bad();else state.readbacks[state.readback_count++]=(Readback){slot,expected,observed,status,++state.sequence};if(status||observed!=expected)bad();pthread_mutex_unlock(&state.mutex);}
/* The additional route obtains a documented Runtime kernel handle before
 * capture. Both routes keep one original PTX source node and one replay. */
static int route_supported(const char*route){return route&&(!strcmp(route,"paired")||!strcmp(route,"captured_driver")||!strcmp(route,"captured_runtime")||!strcmp(route,"captured_memset_kernel"));}
static int captured_source(int runtime_capture,CUstream stream,const CUlaunchConfig*config,CUfunction function,void**arguments,CUgraph*graph,cudaLibrary_t*library){
 if(runtime_capture!=0&&runtime_capture!=1){bad();return 0;}
 cudaKernel_t runtime_kernel=NULL;cudaLaunchConfig_t runtime_config={0};
 if(runtime_capture){
  phase(0);if(!record_call("RUNTIME_LIBRARY_LOAD",cudaLibraryLoadData(library,ptx,NULL,NULL,0,NULL,NULL,0))||!record_call("RUNTIME_LIBRARY_KERNEL",cudaLibraryGetKernel(&runtime_kernel,*library,"tulshe_extended_control")))return 0;
  runtime_config.gridDim=(struct dim3){1,1,1};runtime_config.blockDim=(struct dim3){32,1,1};runtime_config.stream=(cudaStream_t)stream;
 }
 phase(3);if(!record_call("DRIVER_CAPTURE_BEGIN",cuStreamBeginCapture(stream,CU_STREAM_CAPTURE_MODE_GLOBAL)))return 0;
 if(runtime_capture){
  /* cudaKernel_t is the documented CUDA12.8 Runtime launch handle. */
  if(!record_call("RUNTIME_CAPTURED_EXTENDED_LAUNCH",cudaLaunchKernelExC(&runtime_config,(const void*)runtime_kernel,arguments)))return 0;
 }else if(!record_call("DRIVER_CAPTURED_EXTENDED_LAUNCH",cuLaunchKernelEx(config,function,arguments,NULL)))return 0;
 return record_call("DRIVER_CAPTURE_END",cuStreamEndCapture(stream,graph));
}
/* Source type is established by postcapture Driver queries below, never by
 * the untrusted raw type attached to a Created resource notification. */
static int captured_memset_source(CUstream stream,const CUlaunchConfig*config,CUfunction function,void**arguments,CUdeviceptr memset_destination,CUgraph*graph){
 phase(3);if(!record_call("DRIVER_CAPTURE_BEGIN",cuStreamBeginCapture(stream,CU_STREAM_CAPTURE_MODE_GLOBAL))||!record_call("DRIVER_CAPTURED_MEMSET_D8_ASYNC",cuMemsetD8Async(memset_destination,0x21,4,stream))||!record_call("DRIVER_CAPTURED_EXTENDED_LAUNCH",cuLaunchKernelEx(config,function,arguments,NULL)))return 0;
 return record_call("DRIVER_CAPTURE_END",cuStreamEndCapture(stream,graph));
}
static int query_source_nodes(CUgraph graph,int with_memset){
 CUgraphNode nodes[4];size_t count=4;if(!record_call("DRIVER_GRAPH_NODES",cuGraphGetNodes(graph,nodes,&count))||count!=(with_memset?2u:1u)){bad();return 0;}
 unsigned kernels=0,memsets=0;
 for(size_t i=0;i<count;i++){
  CUgraphNodeType type=(CUgraphNodeType)UINT32_MAX;NodeQuery query={0};query.status=(int)cuGraphNodeGetType(nodes[i],&type);record_call("DRIVER_GRAPH_NODE_TYPE",query.status);if(!record_call("CUPTI_QUERY_GRAPH_ID",cuptiGetGraphId(graph,&query.graph))||!record_call("CUPTI_QUERY_NODE_ID",cuptiGetGraphNodeId(nodes[i],&query.node)))return 0;query.type=(uint32_t)type;
  pthread_mutex_lock(&state.mutex);query.sequence=++state.sequence;if(state.node_query_count==4)bad();else state.queries[state.node_query_count++]=query;pthread_mutex_unlock(&state.mutex);
  if(query.status){bad();return 0;}if(query.type==CU_GRAPH_NODE_TYPE_KERNEL)kernels++;else if(with_memset&&query.type==CU_GRAPH_NODE_TYPE_MEMSET)memsets++;else{bad();return 0;}
 }
 if(kernels!=1||memsets!=(with_memset?1u:0u)){bad();return 0;}return 1;
}
static void json_config(FILE*f,const Config*c){fprintf(f,"{\"grid\":[%u,%u,%u],\"block\":[%u,%u,%u],\"shared_memory_bytes\":%u,\"attribute_count\":%u}",c->grid[0],c->grid[1],c->grid[2],c->block[0],c->block[1],c->block[2],c->shared,c->attributes);}
static int write_receipt(const char*filename,const char*route){
 const char*slash=strrchr(filename,'/');if(!slash||slash==filename||!slash[1]||!strcmp(slash+1,".")||!strcmp(slash+1,".."))return 0;size_t n=(size_t)(slash-filename);if(n>=4096)return 0;char parent[4096];memcpy(parent,filename,n);parent[n]=0;int directory=open(parent,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);struct stat st;if(directory<0||fstat(directory,&st)||st.st_uid!=geteuid()||(st.st_mode&0777)!=0700){if(directory>=0)close(directory);return 0;}
 int fd=openat(directory,slash+1,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);if(fd<0){close(directory);return 0;}FILE*f=fdopen(fd,"w");if(!f){close(fd);close(directory);return 0;}
 fprintf(f,"{\"schema_version\":\"tulshe-cupti-extended-launch-control-raw-v1\",\"route\":\"%s\",\"hardware\":{\"physical_device\":0,\"logical_device\":0,\"uuid\":\"%s\",\"driver_version\":%d,\"compute_major\":%d,\"compute_minor\":%d,\"device_count\":%d,\"total_memory_bytes\":%"PRIu64"},\"cupti_version\":%u,\"runtime_version\":%d,\"process_id\":%ld,\"monotonic_start_ns\":%"PRIu64",\"monotonic_finish_ns\":%"PRIu64",\"start_ns\":%"PRIu64",\"finish_ns\":%"PRIu64",\"errors\":%u,\"callbacks\":[",route,state.uuid,state.driver_version,state.major,state.minor,state.count,state.total_memory,state.cupti_version,state.runtime_version,(long)getpid(),state.mono_start,state.mono_finish,state.start,state.finish,atomic_load(&state.errors));
 for(unsigned i=0;i<state.callbacks_count;i++){Callback*x=&state.callbacks[i];fprintf(f,"%s{\"domain\":%u,\"cbid\":%u,\"site\":%u,\"sequence\":%"PRIu64",\"host_thread_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"correlation_id\":%u,\"phase\":%u,\"result\":",i?",":"",x->domain,x->cbid,x->site,x->sequence,x->thread,x->context,x->stream,x->correlation,x->phase);if(x->has_result)fprintf(f,"%d",x->result);else fputs("null",f);fputs(",\"config\":",f);if(x->has_config)json_config(f,&x->config);else fputs("null",f);fputs("}",f);}fputs("],\"kernels\":[",f);
 for(unsigned i=0;i<state.kernel_count;i++){Kernel*x=&state.kernels[i];fprintf(f,"%s{\"start_ns\":%"PRIu64",\"end_ns\":%"PRIu64",\"device_id\":%u,\"context_id\":%u,\"stream_id\":%u,\"correlation_id\":%u,\"graph_id\":%u,\"graph_node_id\":%"PRIu64",\"grid_id\":%"PRId64",\"execution_config\":{\"grid\":[%d,%d,%d],\"block\":[%d,%d,%d],\"shared_memory_bytes\":%d}}",i?",":"",x->start,x->end,x->device,x->context,x->stream,x->correlation,x->graph,x->node,x->grid,x->gd[0],x->gd[1],x->gd[2],x->bd[0],x->bd[1],x->bd[2],x->shared);}fputs("],\"api_activities\":[",f);
 for(unsigned i=0;i<state.api_count;i++){ApiActivity*x=&state.api[i];fprintf(f,"%s{\"kind\":%u,\"cbid\":%u,\"process_id\":%u,\"host_thread_id\":%u,\"correlation_id\":%u,\"result\":%u,\"start_ns\":%"PRIu64",\"end_ns\":%"PRIu64"}",i?",":"",x->kind,x->cbid,x->process,x->thread,x->correlation,x->result,x->start,x->end);}fputs("],\"resource_observations\":[",f);
 for(unsigned i=0;i<state.resource_count;i++){Resource*x=&state.resources[i];fprintf(f,"%s{\"cbid\":%u,\"graph_id\":%u,\"node_id\":%"PRIu64",\"original_node_id\":%"PRIu64",\"raw_node_type\":%u,\"host_thread_id\":%u,\"sequence\":%"PRIu64",\"phase\":%u}",i?",":"",x->cbid,x->graph,x->node,x->original,x->type,x->thread,x->sequence,x->phase);}fputs("],\"node_queries\":[",f);
 for(unsigned i=0;i<state.node_query_count;i++){NodeQuery*x=&state.queries[i];fprintf(f,"%s{\"graph_id\":%u,\"node_id\":%"PRIu64",\"node_type\":%u,\"result\":%d,\"sequence\":%"PRIu64"}",i?",":"",x->graph,x->node,x->type,x->status,x->sequence);}fputs("],\"readbacks\":[",f);
 for(unsigned i=0;i<state.readback_count;i++){Readback*x=&state.readbacks[i];fprintf(f,"%s{\"slot\":%u,\"expected\":%u,\"observed\":%u,\"result\":%d,\"sequence\":%"PRIu64"}",i?",":"",x->slot,x->expected,x->observed,x->status,x->sequence);}fputs("],\"api_results\":[",f);
 for(unsigned i=0;i<state.call_count;i++){ApiCall*x=&state.calls[i];fprintf(f,"%s{\"operation\":\"%s\",\"result\":%d,\"sequence\":%"PRIu64"}",i?",":"",x->operation,x->status,x->sequence);}fputs("],\"unknown_activity_kinds\":[",f);for(unsigned i=0;i<state.unknown_count;i++)fprintf(f,"%s%u",i?",":"",state.unknown[i]);
 fprintf(f,"],\"dropped_records\":%"PRIu64",\"parser_errors\":%u,\"buffer_stats\":{\"requested\":%u,\"handed\":%u,\"returned\":%u,\"denied\":%u,\"outstanding\":%u,\"active_callbacks\":%u,\"pool_count\":%u,\"buffer_bytes\":%u},\"finalization\":{\"normal_flush_result\":%d,\"forced_flush_result\":%d,\"disable_kernel_result\":%d,\"disable_driver_result\":%d,\"disable_runtime_result\":%d,\"unsubscribe_result\":%d,\"full_process_measurement\":false}}\n",state.dropped,state.parser_errors,state.requested,state.handed,state.returned,state.denied,state.outstanding,state.active_callbacks,POOL_COUNT,BUFFER_BYTES,state.normal_flush,state.forced_flush,state.disable_kernel,state.disable_driver,state.disable_runtime,state.unsubscribe);
 int good=!ferror(f)&&fflush(f)==0&&ftell(f)<=8*1024*1024&&fsync(fd)==0;if(fclose(f))good=0;if(fsync(directory))good=0;close(directory);return good;
}
int main(int argc,char**argv){
 const char*route=NULL,*expected=NULL,*output=NULL;
 if(argc!=7)return 64;
 for(int i=1;i<argc;i+=2){if(!strcmp(argv[i],"--route")&&!route)route=argv[i+1];else if(!strcmp(argv[i],"--expected-uuid")&&!expected)expected=argv[i+1];else if(!strcmp(argv[i],"--output")&&!output)output=argv[i+1];else return 64;}
 if(!route_supported(route)||!uuid_expected(expected)||!output||output[0]!='/'||getpid()!=1||!getenv("TULSHE_EXTENDED_CALIBRATION_GPU0")||strcmp(getenv("TULSHE_EXTENDED_CALIBRATION_GPU0"),"1")||!getenv("CUDA_VISIBLE_DEVICES")||strcmp(getenv("CUDA_VISIBLE_DEVICES"),"0"))return 64;
 CUdevice device=0;CUcontext context=NULL;CUmodule module=NULL;CUfunction function=NULL;CUstream stream=NULL;CUdeviceptr destination=0,memset_destination=0;CUgraph graph=NULL;CUgraphExec executable=NULL;cudaLibrary_t library=NULL;cudaKernel_t runtime_kernel=NULL;int own_reference=0;unsigned value=0;void*arguments[]={&destination,&value};
 if(!start())return 65;
 if(!record_call("DRIVER_INIT",cuInit(0))||!record_call("DRIVER_VERSION",cuDriverGetVersion(&state.driver_version))||!record_call("DRIVER_DEVICE_COUNT",cuDeviceGetCount(&state.count))||state.count!=1||!record_call("DRIVER_DEVICE_ZERO",cuDeviceGet(&device,0))||!record_call("DRIVER_NAME",cuDeviceGetName(state.name,sizeof(state.name),device))||!record_call("DRIVER_COMPUTE_MAJOR",cuDeviceGetAttribute(&state.major,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR,device))||!record_call("DRIVER_COMPUTE_MINOR",cuDeviceGetAttribute(&state.minor,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MINOR,device)))goto cleanup;
 CUuuid uuid;size_t memory=0;if(!record_call("DRIVER_UUID",cuDeviceGetUuid(&uuid,device))||!record_call("DRIVER_MEMORY",cuDeviceTotalMem(&memory,device)))goto cleanup;format_uuid(&uuid,state.uuid);state.total_memory=memory;
 if(strcmp(state.uuid,expected)||state.major!=8||state.minor!=0||!strstr(state.name,"A100")||state.total_memory<UINT64_C(75)*1024*1024*1024){bad();goto cleanup;}
 if(!record_call("DRIVER_PRIMARY_RETAIN",cuDevicePrimaryCtxRetain(&context,device)))goto cleanup;
 own_reference=1;
 if(!record_call("DRIVER_CONTEXT_CURRENT",cuCtxSetCurrent(context))||!record_call("RUNTIME_VERSION",cudaRuntimeGetVersion(&state.runtime_version))||state.runtime_version!=12080||!record_call("DRIVER_MODULE_LOAD",cuModuleLoadData(&module,ptx))||!record_call("DRIVER_FUNCTION",cuModuleGetFunction(&function,module,"tulshe_extended_control"))||!record_call("DRIVER_STREAM_CREATE",cuStreamCreate(&stream,CU_STREAM_NON_BLOCKING))||!record_call("DRIVER_ALLOCATE",cuMemAlloc(&destination,sizeof(unsigned))))goto cleanup;
 if(!strcmp(route,"captured_memset_kernel")&&!record_call("DRIVER_MEMSET_ALLOCATE",cuMemAlloc(&memset_destination,sizeof(unsigned))))goto cleanup;
 CUlaunchConfig config={0};config.gridDimX=config.gridDimY=config.gridDimZ=1;config.blockDimX=32;config.blockDimY=config.blockDimZ=1;config.hStream=stream;
 if(!strcmp(route,"paired")){
  phase(1);value=11;if(!record_call("DRIVER_EXTENDED_LAUNCH",cuLaunchKernelEx(&config,function,arguments,NULL))||!record_call("DRIVER_SYNCHRONIZE_ONE",cuCtxSynchronize()))goto cleanup;readback(destination,1,11);
  phase(0);if(!record_call("RUNTIME_LIBRARY_LOAD",cudaLibraryLoadData(&library,ptx,NULL,NULL,0,NULL,NULL,0))||!record_call("RUNTIME_LIBRARY_KERNEL",cudaLibraryGetKernel(&runtime_kernel,library,"tulshe_extended_control")))goto cleanup;
  cudaLaunchConfig_t runtime_config={0};runtime_config.gridDim=(struct dim3){1,1,1};runtime_config.blockDim=(struct dim3){32,1,1};runtime_config.stream=(cudaStream_t)stream;
  /* CUDA12.8 documents cudaKernel_t from cudaLibraryGetKernel as an admissible
   * cudaLaunchKernelExC function argument via this void-pointer conversion. */
  phase(2);value=22;if(!record_call("RUNTIME_EXTENDED_LAUNCH",cudaLaunchKernelExC(&runtime_config,(const void*)runtime_kernel,arguments))||!record_call("DRIVER_SYNCHRONIZE_TWO",cuCtxSynchronize()))goto cleanup;readback(destination,2,22);
 }else{
  int with_memset=!strcmp(route,"captured_memset_kernel");value=33;
  if(with_memset){if(!captured_memset_source(stream,&config,function,arguments,memset_destination,&graph))goto cleanup;}
  else if(!captured_source(!strcmp(route,"captured_runtime"),stream,&config,function,arguments,&graph,&library))goto cleanup;
  if(!query_source_nodes(graph,with_memset))goto cleanup;
  if(!record_call("DRIVER_GRAPH_INSTANTIATE",cuGraphInstantiateWithFlags(&executable,graph,CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH)))goto cleanup;
  phase(4);if(!record_call("DRIVER_GRAPH_LAUNCH",cuGraphLaunch(executable,stream))||!record_call("DRIVER_SYNCHRONIZE_GRAPH",cuCtxSynchronize()))goto cleanup;readback(destination,3,33);if(with_memset)readback(memset_destination,4,UINT32_C(0x21212121));
 }
cleanup:
 phase(5);if(context)record_call("DRIVER_FINAL_SYNCHRONIZE",cuCtxSynchronize());if(executable)record_call("DRIVER_GRAPH_EXEC_DESTROY",cuGraphExecDestroy(executable));if(graph)record_call("DRIVER_GRAPH_DESTROY",cuGraphDestroy(graph));if(library)record_call("RUNTIME_LIBRARY_UNLOAD",cudaLibraryUnload(library));if(memset_destination)record_call("DRIVER_MEMSET_FREE",cuMemFree(memset_destination));if(destination)record_call("DRIVER_FREE",cuMemFree(destination));if(stream)record_call("DRIVER_STREAM_DESTROY",cuStreamDestroy(stream));if(module)record_call("DRIVER_MODULE_UNLOAD",cuModuleUnload(module));if(own_reference)record_call("DRIVER_PRIMARY_RELEASE_OWN",cuDevicePrimaryCtxRelease(device));
 state.normal_flush=(int)cuptiActivityFlushAll(0);record_call("CUPTI_NORMAL_FLUSH",state.normal_flush);state.forced_flush=(int)cuptiActivityFlushAll(CUPTI_ACTIVITY_FLAG_FLUSH_FORCED);record_call("CUPTI_FORCED_FLUSH",state.forced_flush);
 state.disable_kernel=(int)cuptiActivityDisable(CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL);record_call("CUPTI_KERNEL_DISABLE",state.disable_kernel);state.disable_driver=(int)cuptiActivityDisable(CUPTI_ACTIVITY_KIND_DRIVER);record_call("CUPTI_DRIVER_DISABLE",state.disable_driver);state.disable_runtime=(int)cuptiActivityDisable(CUPTI_ACTIVITY_KIND_RUNTIME);record_call("CUPTI_RUNTIME_DISABLE",state.disable_runtime);
 if(state.subscribed){state.unsubscribe=(int)cuptiUnsubscribe(state.subscriber);record_call("CUPTI_UNSUBSCRIBE",state.unsubscribe);state.subscribed=0;}pthread_mutex_lock(&state.mutex);while(state.active_callbacks)pthread_cond_wait(&state.drained,&state.mutex);pthread_mutex_unlock(&state.mutex);
 size_t dropped=0;CUptiResult drop=cuptiActivityGetNumDroppedRecords(NULL,0,&dropped);record_call("CUPTI_FINAL_DROP_READ",drop);if(UINT64_MAX-state.dropped<dropped)bad();else state.dropped+=dropped;if(state.dropped||state.outstanding)bad();record_call("CUPTI_FINISH_TIMESTAMP",cuptiGetTimestamp(&state.finish));state.mono_finish=mono();
 if(state.readback_count!=((!strcmp(route,"paired")||!strcmp(route,"captured_memset_kernel"))?2u:1u))bad();
 if(!write_receipt(output,route))return 74;
 for(unsigned i=0;i<POOL_COUNT;i++)free(state.pool[i]);
 return atomic_load(&state.errors)?2:0;
}
