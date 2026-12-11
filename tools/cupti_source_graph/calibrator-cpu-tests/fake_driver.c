#define _GNU_SOURCE
#include "collector.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

/* CPU fake only. No CUDA/CUPTI implementation or dynamic loader dependency. */
static struct{
 unsigned values[2],allocated[2],allocation_calls,freed,kernel_definitions,copy_definitions,replays,kernels,copies,htod,dtoh;
 unsigned syncs,context_syncs,contexts_created,contexts_destroyed,errors,setup_calls,first_cuda,graph_registered,readbacks,live_queries;
 unsigned enumerated_mask,typed_mask,source_registration,snapshot_source_queries,query_before_replay_mask;
 CUgraph source_graph;CUgraphNode source_handles[3];
 int context,module,function,stream,graph,executable,capturing,finished,final_sync,passed;
} state;
static int fault(const char*name){const char*v=getenv("MIXED_CPU_FAULT");return v&&!strcmp(v,name);}
static CUresult result(const char*name){return fault(name)?CUDA_ERROR_INVALID_VALUE:CUDA_SUCCESS;}
static CUgraphNode node(unsigned n){return(CUgraphNode)(uintptr_t)(0x100+n);}
static int index_of(CUdeviceptr pointer){for(unsigned i=0;i<2;i++)if(pointer==(CUdeviceptr)(uintptr_t)&state.values[i]&&state.allocated[i])return(int)i;return -1;}
int capture_start(const char*mode){if(strcmp(mode,"mixed_source_graph_gpu0")||fault("capture_start")){state.errors++;return 0;}return 1;}
void capture_first_cuda(void){state.first_cuda++;}
void capture_hardware(const char*uuid,int driver,int major,int minor){if(strcmp(uuid,"GPU-00000000-0000-0000-0000-000000000000")||driver!=13000||major!=8||minor!=0)state.errors++;}
int capture_driver_result(const char*op,int status){(void)op;state.setup_calls++;if(status||fault("setup_log")){state.errors++;return 0;}return 1;}
void capture_error(const char*code){(void)code;state.errors++;}
void capture_cuda_error(const char*op,int status){(void)op;(void)status;state.errors++;}
void capture_final_sync(int confirmed){state.final_sync=confirmed;}
int capture_control_graph(CUgraph graph,CUgraphExec executable,CUgraphNode a,CUgraphNode copy,CUgraphNode b){
 if(graph!=(CUgraph)(uintptr_t)5||executable!=(CUgraphExec)(uintptr_t)6||a!=node(0)||copy!=node(1)||b!=node(2)||state.enumerated_mask!=7||state.typed_mask!=7||fault("register_graph")){state.errors++;return 0;}
 state.source_graph=graph;state.source_handles[0]=a;state.source_handles[1]=copy;state.source_handles[2]=b;state.source_registration++;
 state.graph_registered++;return 1;
}
int capture_query_live_nodes(void){
 state.live_queries++;
 if(!state.context||!state.graph||!state.executable||state.capturing||state.graph_registered!=1||state.live_queries!=state.replays+1){state.errors++;return 0;}
 const char*failed=getenv("MIXED_CPU_QUERY_FAILURE_AT");
 if(failed&&strtoul(failed,NULL,10)==state.live_queries){state.errors++;return 0;}
 for(unsigned i=0;i<3;i++){
  CUgraphNodeType type;
  if(state.source_graph!=(CUgraph)(uintptr_t)5||state.source_handles[i]!=node(i)||cuGraphNodeGetType(state.source_handles[i],&type)!=CUDA_SUCCESS||type!=(i==1?CU_GRAPH_NODE_TYPE_MEMCPY:CU_GRAPH_NODE_TYPE_KERNEL)){state.errors++;return 0;}
  state.snapshot_source_queries++;
 }
 state.query_before_replay_mask|=1U<<(state.live_queries-1);
 if(fault("query_signal"))raise(SIGTERM);
 return 1;
}
int capture_counters(uint32_t a,uint32_t b){state.readbacks++;if(a!=4||b!=5||fault("counters")){state.errors++;return 0;}return 1;}
int capture_finish(void){
 state.finished++;
 state.passed=!state.errors&&state.first_cuda==1&&state.setup_calls==8&&state.contexts_created==1&&state.contexts_destroyed==1&&
  !state.context&&!state.module&&!state.stream&&!state.graph&&!state.executable&&state.freed==2&&state.kernel_definitions==2&&state.copy_definitions==1&&
  state.live_queries==4&&state.replays==4&&state.kernels==8&&state.copies==8&&state.htod==2&&state.dtoh==2&&state.final_sync&&state.syncs==1&&state.context_syncs==1&&state.graph_registered==1&&state.readbacks==1&&state.source_registration==1&&state.snapshot_source_queries==12&&state.query_before_replay_mask==15;
 return state.passed;
}
int capture_write(FILE*output){
 if(fault("write"))return 0;
 return fprintf(output,"{\"passed\":%s,\"a\":%u,\"b\":%u,\"kernel_definitions\":%u,\"copy_definitions\":%u,\"live_queries\":%u,\"replays\":%u,\"kernel_executions\":%u,\"copy_records\":%u,\"htod\":%u,\"dtoh\":%u,\"final_sync\":%s,\"context_destroyed\":%u,\"owned_resources\":%u,\"source_registration\":%u,\"enumerated_mask\":%u,\"typed_mask\":%u,\"snapshot_source_queries\":%u,\"query_before_replay_mask\":%u,\"full_request_kernel_time_established\":false}\n",
  state.passed?"true":"false",state.values[0],state.values[1],state.kernel_definitions,state.copy_definitions,state.live_queries,state.replays,state.kernels,state.copies,state.htod,state.dtoh,state.final_sync?"true":"false",state.contexts_destroyed,
  state.allocated[0]+state.allocated[1]+(unsigned)state.context+(unsigned)state.module+(unsigned)state.stream+(unsigned)state.graph+(unsigned)state.executable,state.source_registration,state.enumerated_mask,state.typed_mask,state.snapshot_source_queries,state.query_before_replay_mask)>0;
}
CUresult CUDAAPI cuInit(unsigned flags){(void)flags;return result("init");}
CUresult CUDAAPI cuDriverGetVersion(int*value){*value=13000;return result("version");}
CUresult CUDAAPI cuDeviceGetCount(int*value){*value=fault("device_count")?2:1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGet(CUdevice*device,int ordinal){*device=ordinal;return result("device");}
CUresult CUDAAPI cuDeviceGetName(char*name,int size,CUdevice device){(void)device;snprintf(name,(size_t)size,"%s",fault("not_a100")?"Other device":"NVIDIA A100-SXM4-80GB");return result("device_name");}
CUresult CUDAAPI cuDeviceGetAttribute(int*value,CUdevice_attribute attribute,CUdevice device){(void)device;*value=attribute==CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR?8:0;return result("attribute");}
CUresult CUDAAPI cuDeviceGetUuid_v2(CUuuid*uuid,CUdevice device){(void)device;memset(uuid,0,sizeof(*uuid));uuid->bytes[15]=fault("uuid")?5:0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxCreate(CUcontext*context,unsigned flags,CUdevice device){(void)flags;(void)device;if(fault("context_create"))return CUDA_ERROR_INVALID_VALUE;state.context=1;state.contexts_created++;*context=(CUcontext)(uintptr_t)1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxDestroy(CUcontext context){(void)context;if(fault("context_destroy"))return CUDA_ERROR_INVALID_VALUE;if(state.allocated[0]||state.allocated[1]||state.module||state.stream||state.graph||state.executable)state.errors++;state.context=0;state.contexts_destroyed++;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxSynchronize(void){state.context_syncs++;return result("context_sync");}
CUresult CUDAAPI cuMemAlloc(CUdeviceptr*pointer,size_t size){
 if(size!=4||state.allocation_calls>=2)return CUDA_ERROR_INVALID_VALUE;
 unsigned i=state.allocation_calls++;if(fault(i?"allocate_b":"allocate_a"))return CUDA_ERROR_OUT_OF_MEMORY;
 state.allocated[i]=1;*pointer=(CUdeviceptr)(uintptr_t)&state.values[i];return CUDA_SUCCESS;
}
CUresult CUDAAPI cuMemFree(CUdeviceptr pointer){int i=index_of(pointer);if(i<0||fault(i?"free_b":"free_a"))return CUDA_ERROR_INVALID_VALUE;state.allocated[i]=0;state.freed++;return CUDA_SUCCESS;}
CUresult CUDAAPI cuMemcpyHtoD(CUdeviceptr pointer,const void*source,size_t size){int i=index_of(pointer);if(i<0||size!=4||fault(i?"initialize_b":"initialize_a"))return CUDA_ERROR_INVALID_VALUE;memcpy(&state.values[i],source,4);state.htod++;state.copies++;return CUDA_SUCCESS;}
CUresult CUDAAPI cuMemcpyDtoH(void*destination,CUdeviceptr pointer,size_t size){int i=index_of(pointer);if(i<0||size!=4||fault(i?"readback_b":"readback_a"))return CUDA_ERROR_INVALID_VALUE;memcpy(destination,&state.values[i],4);if(fault(i?"wrong_b":"wrong_a"))(*(unsigned*)destination)++;state.dtoh++;state.copies++;return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleLoadData(CUmodule*module,const void*ptx){if(!strstr(ptx,".version 7.0")||!strstr(ptx,".target sm_80")||fault("module"))return CUDA_ERROR_INVALID_VALUE;state.module=1;*module=(CUmodule)(uintptr_t)2;return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleGetFunction(CUfunction*function,CUmodule module,const char*name){if(!module||strcmp(name,"tick")||fault("function"))return CUDA_ERROR_INVALID_VALUE;state.function=1;*function=(CUfunction)(uintptr_t)3;return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleUnload(CUmodule module){(void)module;if(fault("unload"))return CUDA_ERROR_INVALID_VALUE;state.module=state.function=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamCreate(CUstream*stream,unsigned flags){if(flags!=CU_STREAM_NON_BLOCKING||fault("stream"))return CUDA_ERROR_INVALID_VALUE;state.stream=1;*stream=(CUstream)(uintptr_t)4;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamDestroy(CUstream stream){(void)stream;if(fault("stream_destroy"))return CUDA_ERROR_INVALID_VALUE;state.stream=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamSynchronize(CUstream stream){(void)stream;state.syncs++;return result("stream_sync");}
CUresult CUDAAPI cuStreamBeginCapture(CUstream stream,CUstreamCaptureMode mode){if(!stream||mode!=CU_STREAM_CAPTURE_MODE_GLOBAL||fault("capture_begin"))return CUDA_ERROR_INVALID_VALUE;state.capturing=1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuLaunchKernel(CUfunction function,unsigned gx,unsigned gy,unsigned gz,unsigned bx,unsigned by,unsigned bz,unsigned shared,CUstream stream,void**params,void**extra){
 (void)extra;if(!function||!stream||gx!=1||gy!=1||gz!=1||bx!=1||by!=1||bz!=1||shared||!state.capturing)return CUDA_ERROR_INVALID_VALUE;
 unsigned n=state.kernel_definitions;if(n>=2||fault(n?"capture_kernel_b":"capture_kernel_a")||index_of(*(CUdeviceptr*)params[0])!=(int)n||*(unsigned*)params[1]!=100000)return CUDA_ERROR_INVALID_VALUE;
 state.kernel_definitions++;return CUDA_SUCCESS;
}
CUresult CUDAAPI cuMemcpyDtoDAsync(CUdeviceptr destination,CUdeviceptr source,size_t size,CUstream stream){
 if(!state.capturing||!stream||size!=4||index_of(source)!=0||index_of(destination)!=1||state.kernel_definitions!=1||fault("capture_copy"))return CUDA_ERROR_INVALID_VALUE;
 state.copy_definitions++;return CUDA_SUCCESS;
}
CUresult CUDAAPI cuStreamEndCapture(CUstream stream,CUgraph*graph){(void)stream;if(fault("capture_end"))return CUDA_ERROR_INVALID_VALUE;state.capturing=0;state.graph=1;*graph=(CUgraph)(uintptr_t)5;return CUDA_SUCCESS;}
CUresult CUDAAPI cuGraphGetNodes(CUgraph graph,CUgraphNode*nodes,size_t*count){if(!graph||*count<3||fault("nodes"))return CUDA_ERROR_INVALID_VALUE;*count=fault("node_count")?2:3;for(unsigned i=0;i<3;i++){nodes[i]=node(fault("permuted_nodes")?2-i:i);state.enumerated_mask|=1U<<(fault("permuted_nodes")?2-i:i);}return CUDA_SUCCESS;}
CUresult CUDAAPI cuGraphNodeGetType(CUgraphNode n,CUgraphNodeType*type){if(fault("node_type"))return CUDA_ERROR_INVALID_VALUE;unsigned i;for(i=0;i<3&&n!=node(i);i++){}if(i==3)return CUDA_ERROR_INVALID_VALUE;state.typed_mask|=1U<<i;*type=n==node(1)?CU_GRAPH_NODE_TYPE_MEMCPY:CU_GRAPH_NODE_TYPE_KERNEL;if(fault("unsupported_node"))*type=CU_GRAPH_NODE_TYPE_HOST;return CUDA_SUCCESS;}
CUresult CUDAAPI cuGraphGetEdges(CUgraph graph,CUgraphNode*from,CUgraphNode*to,size_t*count){if(!graph||*count<2||fault("edges"))return CUDA_ERROR_INVALID_VALUE;*count=fault("edge_count")?1:2;from[0]=node(0);to[0]=node(1);from[1]=node(1);to[1]=fault("wrong_topology")?node(0):node(2);return CUDA_SUCCESS;}
CUresult CUDAAPI cuGraphMemcpyNodeGetParams(CUgraphNode n,CUDA_MEMCPY3D*params){
 if(n!=node(1)||fault("copy_params"))return CUDA_ERROR_INVALID_VALUE;
 memset(params,0,sizeof(*params));params->srcMemoryType=params->dstMemoryType=CU_MEMORYTYPE_DEVICE;params->srcDevice=(CUdeviceptr)(uintptr_t)&state.values[0];params->dstDevice=(CUdeviceptr)(uintptr_t)&state.values[1];params->WidthInBytes=fault("wrong_copy_size")?8:4;params->Height=params->Depth=1;return CUDA_SUCCESS;
}
CUresult CUDAAPI cuGraphInstantiateWithFlags(CUgraphExec*executable,CUgraph graph,unsigned long long flags){if(!graph||flags!=CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH||fault("instantiate"))return CUDA_ERROR_INVALID_VALUE;state.executable=1;*executable=(CUgraphExec)(uintptr_t)6;return CUDA_SUCCESS;}
CUresult CUDAAPI cuGraphLaunch(CUgraphExec executable,CUstream stream){
 if(!executable||!stream||state.kernel_definitions!=2||state.copy_definitions!=1||state.live_queries!=state.replays+1||fault("replay"))return CUDA_ERROR_INVALID_VALUE;
 state.values[0]++;state.kernels++;state.values[1]=state.values[0];state.copies++;state.values[1]++;state.kernels++;state.replays++;
 if(fault("signal"))raise(SIGTERM);
 return CUDA_SUCCESS;
}
CUresult CUDAAPI cuGraphExecDestroy(CUgraphExec executable){(void)executable;if(fault("exec_destroy"))return CUDA_ERROR_INVALID_VALUE;state.executable=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuGraphDestroy(CUgraph graph){(void)graph;if(fault("graph_destroy"))return CUDA_ERROR_INVALID_VALUE;state.graph=0;return CUDA_SUCCESS;}
