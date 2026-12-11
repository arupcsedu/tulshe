#define _GNU_SOURCE
#include "../collector.h"
#include "../diagnostic.h"
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static struct{int valid,dead,refs,depth,memory,module,stream;unsigned counter,kernels,errors,count,values,syncs,stages[9];int main_returned,released,shutdown_status,dead_sync,dead_reset;} c;
static const char*fault(void){const char*v=getenv("SHUTDOWN_CPU_FAULT");return v?v:"okay";}
static int bad(const char*name){return!strcmp(fault(),name);}
static int phase_late(void){return c.count>=4;}
void capture_error(const char*code){diagnostic_collector_error(code,c.errors==0);c.errors++;c.valid=0;}
int capture_driver_result(const char*op,int status){if(status){diagnostic_api_error(op,status);capture_error("FAKE_DRIVER_API_ERROR");}return status==0;}
int capture_start(const char*mode){c.valid=1;return!strcmp(mode,"main_plus_atexit");}
void capture_first_cuda(void){}
void capture_hardware(const char*u,int d,int a,int b){(void)u;(void)d;(void)a;(void)b;}
static void driver_shutdown(void){if(!bad("no_shutdown"))c.dead=1;}
int capture_mark(uint32_t stage){
 request_capture_diagnostic_v1(REQUEST_DIAG_LIFECYCLE,stage,0,0);
 if(c.count>=9||stage!=(c.count+1)*10||(bad("mark40")&&stage==40)||(bad("mark20")&&stage==20)){capture_error("FAKE_STAGE_ERROR");return 0;}
 c.stages[c.count++]=stage;if(stage==30&&bad("shutdown_before_witness"))atexit(driver_shutdown);return c.valid;
}
void capture_known_sync(uint32_t slot,int status){if(slot!=c.syncs+1||status)capture_error("FAKE_KNOWN_SYNC_ERROR");else c.syncs++;}
int capture_value(uint32_t slot,uint64_t expected,uint64_t observed){if(slot!=c.values+1||expected!=slot||observed!=expected){capture_error("FAKE_VALUE_ERROR");return 0;}c.values++;return c.valid;}
void capture_shutdown_closing(int main,int released,int status){c.main_returned=main;c.released=released;c.shutdown_status=status;if(!main||!released||status!=4)capture_error("FAKE_SHUTDOWN_CLOSING_ERROR");}
int capture_finish(void){if(c.count!=9||c.values!=2||c.syncs!=2||c.kernels!=2||c.counter!=2||!c.dead||c.refs||c.depth||c.memory||c.module||c.stream||!c.main_returned||!c.released||c.shutdown_status!=4||!diagnostic_ok())capture_error("FAKE_INCOMPLETE_CONTROL");return c.valid;}
int capture_write(FILE*f){if(bad("write"))return 0;fprintf(f,"{\"schema_version\":\"cpu-only-shutdown-control\",\"passed\":%s,\"stages\":[",c.valid?"true":"false");for(unsigned i=0;i<c.count;i++)fprintf(f,"%s%u",i?",":"",c.stages[i]);fprintf(f,"],\"kernels\":%u,\"counter\":%u,\"values\":%u,\"syncs\":%u,\"driver_dead\":%s,\"primary_references\":%d,\"context_depth\":%d,\"owned_resources\":%d,\"dead_driver_sync_calls\":%d,\"dead_driver_reset_calls\":%d,\"shutdown_status\":%d,\"errors\":%u,\"all_driver_is_fake\":true,\"full_request_kernel_time_established\":false}\n",c.kernels,c.counter,c.values,c.syncs,c.dead?"true":"false",c.refs,c.depth,c.memory+c.module+c.stream,c.dead_sync,c.dead_reset,c.shutdown_status,c.errors);return!ferror(f);}
CUresult CUDAAPI cuInit(unsigned flags){(void)flags;if(bad("init"))return CUDA_ERROR_UNKNOWN;if(atexit(driver_shutdown))return CUDA_ERROR_UNKNOWN;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDriverGetVersion(int*p){*p=13000;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGetCount(int*p){*p=bad("device_count")?2:1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGet(CUdevice*p,int ordinal){*p=ordinal;return ordinal?CUDA_ERROR_INVALID_DEVICE:CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGetName(char*p,int n,CUdevice d){(void)d;snprintf(p,(size_t)n,"NVIDIA A100-SXM4-80GB");return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGetAttribute(int*p,CUdevice_attribute a,CUdevice d){(void)d;*p=a==CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR?8:0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGetUuid_v2(CUuuid*p,CUdevice d){(void)d;memset(p,0,sizeof(*p));p->bytes[15]=bad("driver_uuid")?5:4;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDevicePrimaryCtxRetain(CUcontext*p,CUdevice d){(void)d;*p=(CUcontext)1;c.refs++;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDevicePrimaryCtxRelease(CUdevice d){(void)d;if(c.dead)return CUDA_ERROR_DEINITIALIZED;if(bad("release"))return CUDA_ERROR_UNKNOWN;if(c.refs!=1)return CUDA_ERROR_INVALID_CONTEXT;c.refs--;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxPushCurrent(CUcontext context){if(c.dead)return CUDA_ERROR_DEINITIALIZED;if(context!=(CUcontext)1||bad(phase_late()?"push_late":"push_main"))return CUDA_ERROR_INVALID_CONTEXT;c.depth++;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxPopCurrent(CUcontext*p){if(c.dead)return CUDA_ERROR_DEINITIALIZED;if(!c.depth||bad(phase_late()?"pop_late":"pop_main"))return CUDA_ERROR_INVALID_CONTEXT;c.depth--;*p=(CUcontext)1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxGetCurrent(CUcontext*p){*p=NULL;return c.dead?CUDA_ERROR_DEINITIALIZED:CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxSynchronize(void){c.dead_sync++;return CUDA_ERROR_DEINITIALIZED;}
CUresult CUDAAPI cuDevicePrimaryCtxReset(CUdevice d){(void)d;c.dead_reset++;return CUDA_ERROR_DEINITIALIZED;}
CUresult CUDAAPI cuMemAlloc(CUdeviceptr*p,size_t size){if(size!=4||bad("allocate"))return CUDA_ERROR_UNKNOWN;c.memory=1;*p=123;return CUDA_SUCCESS;}
CUresult CUDAAPI cuMemFree(CUdeviceptr p){if(p!=123||bad("free"))return CUDA_ERROR_UNKNOWN;c.memory=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuMemcpyHtoD(CUdeviceptr p,const void*data,size_t size){if(p!=123||size!=4||bad("htod"))return CUDA_ERROR_UNKNOWN;memcpy(&c.counter,data,4);return CUDA_SUCCESS;}
CUresult CUDAAPI cuMemcpyDtoH(void*data,CUdeviceptr p,size_t size){if(p!=123||size!=4||bad(phase_late()?"dtoh_late":"dtoh_main"))return CUDA_ERROR_UNKNOWN;unsigned value=c.counter+(bad(phase_late()?"counter_late":"counter_main")?1u:0u);memcpy(data,&value,4);return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleLoadData(CUmodule*p,const void*data){if(!strstr(data,".version 7.0")||!strstr(data,".target sm_80")||bad("module"))return CUDA_ERROR_UNKNOWN;*p=(CUmodule)1;c.module=1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleGetFunction(CUfunction*p,CUmodule m,const char*name){if(m!=(CUmodule)1||strcmp(name,"tick")||bad("function"))return CUDA_ERROR_UNKNOWN;*p=(CUfunction)1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleUnload(CUmodule m){if(m!=(CUmodule)1||bad("unload"))return CUDA_ERROR_UNKNOWN;c.module=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamCreate(CUstream*p,unsigned flags){if(flags!=CU_STREAM_NON_BLOCKING||bad("stream"))return CUDA_ERROR_UNKNOWN;*p=(CUstream)1;c.stream=1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamDestroy(CUstream stream){if(stream!=(CUstream)1||bad("stream_destroy"))return CUDA_ERROR_UNKNOWN;c.stream=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamSynchronize(CUstream stream){if(c.dead)return CUDA_ERROR_DEINITIALIZED;return stream!=(CUstream)1||bad(phase_late()?"sync_late":"sync_main")?CUDA_ERROR_UNKNOWN:CUDA_SUCCESS;}
CUresult CUDAAPI cuLaunchKernel(CUfunction f,unsigned gx,unsigned gy,unsigned gz,unsigned bx,unsigned by,unsigned bz,unsigned shared,CUstream stream,void**params,void**extra){
 if(c.dead)return CUDA_ERROR_DEINITIALIZED;
 if(f!=(CUfunction)1||gx!=1||gy!=1||gz!=1||bx!=1||by!=1||bz!=1||shared||stream!=(CUstream)1||extra||!params||*(CUdeviceptr*)params[0]!=123||*(unsigned*)params[1]!=100000||bad(phase_late()?"launch_late":"launch_main"))return CUDA_ERROR_UNKNOWN;
 c.counter++;c.kernels++;return CUDA_SUCCESS;
}
