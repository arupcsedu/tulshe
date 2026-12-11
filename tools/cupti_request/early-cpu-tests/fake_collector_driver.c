#define _GNU_SOURCE
#define REQUEST_WITNESS_CPU_TEST 1
#include "../collector.h"
#include "../diagnostic.h"
#include "../fixtures/late_witness.h"
#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static struct {int valid,finished,python,main,retained,synced,reset,released,inactive;unsigned stages[9],stage_count,slots[5],value_count,api_calls,errors;int registered,owner_retained,owner_released,witness_retained,witness_released,shutdown_status,reference_rows;} c;
static unsigned references,counter;static int active,depth,allocated,loaded,stream_exists,dead,init_seen,dead_calls,dead_sync,dead_reset,runtime_owned;
static int fault(const char*s){const char*p=getenv("EARLY_CPU_FAULT");return p&&!strcmp(p,s);}
static void driver_shutdown(void){if(!fault("no_driver_shutdown"))dead=1;}
static void runtime_release(void){if(!references){c.valid=0;return;}references--;runtime_owned=0;}
static int closing(void){return c.stage_count&&c.stages[c.stage_count-1]>=40;}
int capture_start(const char*mode){memset(&c,0,sizeof(c));c.valid=1;return !strcmp(mode,"torch_atexit_probe");}
void capture_error(const char*code){diagnostic_collector_error(code,c.errors==0);c.valid=0;c.errors++;}
int capture_driver_result(const char*operation,int status){c.api_calls++;if(status){diagnostic_api_error(operation,status);capture_error("FAKE_DRIVER_ERROR");}return status==0;}
void capture_first_cuda(void){}
void capture_hardware(const char*u,int d,int a,int b){(void)u;(void)d;(void)a;(void)b;}
void capture_runtime_version(int version){if(version!=12080)capture_error("FAKE_RUNTIME_VERSION");}
int capture_mark(uint32_t stage){
 unsigned expected=(c.stage_count+1)*10;if(c.stage_count==9||stage!=expected||(fault("mark70")&&stage==70)){capture_error("FAKE_STAGE");return 0;}
 c.stages[c.stage_count++]=stage;if(stage==30&&fault("driver_shutdown_before_witness"))atexit(driver_shutdown);return c.valid;
}
int capture_value(uint32_t slot,uint64_t expected,uint64_t observed){static const unsigned values[]={16,17,0,12,1};
 if(c.value_count==5||slot!=c.value_count+1||expected!=values[slot-1]||observed!=expected){capture_error("FAKE_VALUE");return 0;}c.slots[c.value_count++]=(unsigned)observed;if(fault("prior_collector")&&slot==4)capture_error("UNCALIBRATED_RUNTIME_CORRELATION_ALIAS");return c.valid;
}
void capture_closing(int py,int main,int retained,int sync,int reset,int released,int inactive){c.python=py;c.main=main;c.retained=retained;c.synced=sync;c.reset=reset;c.released=released;c.inactive=inactive;}
void capture_final_sync(int confirmed){if(!confirmed)capture_error("FAKE_SYNC");}
int capture_reference(uint32_t owner,uint32_t retained,int status){
 if(status||retained>1||owner<1||owner>2){capture_error("FAKE_REFERENCE_ARGUMENT");return 0;}
 if(owner==1&&retained){if(c.owner_retained||c.stage_count||references!=1){capture_error("FAKE_OWNER_RETAIN");return 0;}c.owner_retained=1;}
 else if(owner==2&&retained){if(c.witness_retained||c.stage_count!=1||references!=2||fault("witness_retain_hook")){capture_error("FAKE_WITNESS_RETAIN");return 0;}c.witness_retained=1;}
 else if(owner==2){if(!c.witness_retained||c.witness_released||c.stage_count!=5||fault("witness_release_hook")){capture_error("FAKE_WITNESS_RELEASE");return 0;}c.witness_released=1;}
 else{if(!c.owner_retained||c.owner_released||!c.witness_released||c.stage_count!=5||fault("observer_reference_hook")){capture_error("FAKE_OWNER_RELEASE");return 0;}c.owner_released=1;}
 c.reference_rows++;return c.valid;
}
int capture_atexit_registration(void){if(c.stage_count!=2||c.registered||fault("registration_hook")){capture_error("FAKE_REGISTRATION");return 0;}c.registered=1;return c.valid;}
void capture_shutdown_closing(int py,int main,int status){c.python=py;c.main=main;c.shutdown_status=status;if(status!=4)capture_error("FAKE_DRIVER_SHUTDOWN");}
int capture_is_valid(void){return c.valid;}
int capture_finish(void){c.finished=1;if(fault("journal_bad"))request_capture_diagnostic_v1(99,0,0,0);if(!diagnostic_ok())capture_error("DIAGNOSTIC_JOURNAL_INCOMPLETE");if(c.stage_count!=9||c.value_count!=5||c.python||!c.main||!c.registered||c.reference_rows!=4||!c.owner_retained||!c.owner_released||!c.witness_retained||!c.witness_released||references||depth||allocated||loaded||stream_exists||runtime_owned||dead_calls||dead_sync||dead_reset||!dead||c.shutdown_status!=4)capture_error("FAKE_CLOSING");if(fault("finish_signal"))raise(SIGTERM);if(fault("finish_false"))c.valid=0;return c.valid;}
int capture_write(FILE*f){if(fault("write_signal"))raise(SIGTERM);if(fault("write_false"))return 0;
 fprintf(f,"{\"schema_version\":\"cpu-only-v4-atexit-test-v1\",\"passed\":%s,\"stages\":[",c.valid?"true":"false");
 for(unsigned i=0;i<c.stage_count;i++)fprintf(f,"%s%u",i?",":"",c.stages[i]);
 fputs("],\"values\":[",f);for(unsigned i=0;i<c.value_count;i++)fprintf(f,"%s%u",i?",":"",c.slots[i]);
 fprintf(f,"],\"context_references_after_close\":%u,\"reference_ledger_count\":%d,\"registration_after_python\":%s,\"driver_shutdown_status\":%d,\"dead_driver_calls\":%d,\"dead_driver_sync_reset_calls\":%d,\"errors\":%u,\"all_cuda_is_fake\":true,\"full_request_kernel_time_established\":false}\n",references,c.reference_rows,c.registered?"true":"false",c.shutdown_status,dead_calls,dead_sync+dead_reset,c.errors);return!ferror(f);
}
int request_early_cpu_runtime_version(int*version){*version=fault("runtime_version")?13000:12080;if(fault("runtime_owned_reference")){references++;runtime_owned=1;atexit(runtime_release);}return fault("runtime_status")?1:0;}
#define GPU_ALIVE do{if(dead){dead_calls++;return CUDA_ERROR_DEINITIALIZED;}}while(0)
CUresult CUDAAPI cuInit(unsigned flags){GPU_ALIVE;(void)flags;if(!init_seen++)atexit(driver_shutdown);return CUDA_SUCCESS;}
CUresult CUDAAPI cuDriverGetVersion(int*p){GPU_ALIVE;*p=13000;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGetCount(int*p){GPU_ALIVE;*p=fault("device_count")?2:1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGet(CUdevice*p,int ordinal){GPU_ALIVE;*p=ordinal;return ordinal?CUDA_ERROR_INVALID_DEVICE:CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGetName(char*p,int n,CUdevice dev){GPU_ALIVE;(void)dev;snprintf(p,(size_t)n,"NVIDIA A100-SXM4-80GB");return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGetAttribute(int*p,CUdevice_attribute attr,CUdevice dev){GPU_ALIVE;(void)dev;*p=attr==CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR?8:0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDeviceGetUuid_v2(CUuuid*p,CUdevice dev){GPU_ALIVE;(void)dev;memset(p,0,sizeof(*p));p->bytes[15]=fault("driver_uuid")?5:4;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDevicePrimaryCtxRetain(CUcontext*p,CUdevice dev){GPU_ALIVE;(void)dev;*p=(CUcontext)1;references++;active=1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDevicePrimaryCtxRelease(CUdevice dev){GPU_ALIVE;(void)dev;if((fault("release")||fault("observer_release"))&&c.witness_released&&!c.owner_released)return CUDA_ERROR_UNKNOWN;if(fault("witness_release")&&!c.witness_released)return CUDA_ERROR_UNKNOWN;if(!references)return CUDA_ERROR_INVALID_CONTEXT;references--;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDevicePrimaryCtxReset(CUdevice dev){GPU_ALIVE;dead_reset++;(void)dev;if(fault("reset")||references!=1||allocated||loaded||stream_exists)return CUDA_ERROR_UNKNOWN;active=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuDevicePrimaryCtxGetState(CUdevice dev,unsigned*flags,int*running){GPU_ALIVE;(void)dev;*flags=0;*running=fault("inactive")?1:active;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxPushCurrent(CUcontext context){GPU_ALIVE;if(context!=(CUcontext)1||!active||(fault("push")&&closing()))return CUDA_ERROR_INVALID_CONTEXT;depth++;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxPopCurrent(CUcontext*p){GPU_ALIVE;if(!depth||(fault("pop")&&closing()))return CUDA_ERROR_INVALID_CONTEXT;depth--;*p=(CUcontext)1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuCtxSynchronize(void){GPU_ALIVE;dead_sync++;return fault("synchronize")?CUDA_ERROR_UNKNOWN:CUDA_SUCCESS;}
CUresult CUDAAPI cuMemAlloc(CUdeviceptr*p,size_t bytes){GPU_ALIVE;if(bytes!=4)return CUDA_ERROR_INVALID_VALUE;*p=123;allocated=1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuMemFree(CUdeviceptr p){GPU_ALIVE;if(p!=123)return CUDA_ERROR_INVALID_VALUE;allocated=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuMemcpyHtoD(CUdeviceptr p,const void*from,size_t bytes){GPU_ALIVE;if(p!=123||bytes!=4)return CUDA_ERROR_INVALID_VALUE;memcpy(&counter,from,4);return CUDA_SUCCESS;}
CUresult CUDAAPI cuMemcpyDtoH(void*to,CUdeviceptr p,size_t bytes){GPU_ALIVE;if(p!=123||bytes!=4)return CUDA_ERROR_INVALID_VALUE;memcpy(to,&counter,4);return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleLoadData(CUmodule*p,const void*data){GPU_ALIVE;if(!strstr(data,".target sm_80"))return CUDA_ERROR_INVALID_PTX;*p=(CUmodule)1;loaded=1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleGetFunction(CUfunction*p,CUmodule m,const char*name){GPU_ALIVE;if(m!=(CUmodule)1||strcmp(name,"late_tick"))return CUDA_ERROR_INVALID_VALUE;*p=(CUfunction)1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuModuleUnload(CUmodule m){GPU_ALIVE;if(m!=(CUmodule)1)return CUDA_ERROR_INVALID_VALUE;loaded=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamCreate(CUstream*p,unsigned flags){GPU_ALIVE;if(flags!=CU_STREAM_NON_BLOCKING)return CUDA_ERROR_INVALID_VALUE;*p=(CUstream)1;stream_exists=1;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamDestroy(CUstream s){GPU_ALIVE;if(s!=(CUstream)1)return CUDA_ERROR_INVALID_VALUE;stream_exists=0;return CUDA_SUCCESS;}
CUresult CUDAAPI cuStreamSynchronize(CUstream s){GPU_ALIVE;return s==(CUstream)1?CUDA_SUCCESS:CUDA_ERROR_INVALID_VALUE;}
CUresult CUDAAPI cuLaunchKernel(CUfunction f,unsigned gx,unsigned gy,unsigned gz,unsigned bx,unsigned by,unsigned bz,unsigned shared,CUstream stream,void**args,void**extra){GPU_ALIVE;
 if(f!=(CUfunction)1||gx!=1||gy!=1||gz!=1||bx!=1||by!=1||bz!=1||shared||stream!=(CUstream)1||!args||*(CUdeviceptr*)args[0]!=123||extra||!allocated)return CUDA_ERROR_INVALID_VALUE;
 counter++;return CUDA_SUCCESS;
}
CUresult CUDAAPI cuCtxGetCurrent(CUcontext*p){*p=NULL;return dead?CUDA_ERROR_DEINITIALIZED:CUDA_SUCCESS;}
const LateWitnessDriver*request_test_driver(void){
 static const LateWitnessDriver d={cuInit,cuDriverGetVersion,cuDeviceGetCount,cuDeviceGet,cuDeviceGetName,cuDeviceGetUuid_v2,cuDeviceGetAttribute,cuDevicePrimaryCtxRetain,cuDevicePrimaryCtxRelease,cuCtxPushCurrent,cuCtxPopCurrent,cuMemAlloc,cuMemFree,cuMemcpyHtoD,cuMemcpyDtoH,cuModuleLoadData,cuModuleGetFunction,cuModuleUnload,cuStreamCreate,cuStreamDestroy,cuStreamSynchronize,cuLaunchKernel};return &d;
}
int __real_linkat(int,const char*,int,const char*,int);
int __wrap_linkat(int a,const char*b,int d,const char*e,int flags){
 if(fault("signal_at_link"))raise(SIGTERM);
 if(fault("link_false")){errno=EIO;return-1;}
 int result=__real_linkat(a,b,d,e,flags);if(fault("signal_after_link"))raise(SIGTERM);return result;
}
