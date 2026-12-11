#define _GNU_SOURCE
#include "late_witness.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifndef REQUEST_WITNESS_CPU_TEST
#include <dlfcn.h>
typedef struct {
 CUresult (*init)(unsigned); CUresult (*version)(int*); CUresult (*count)(int*);
 CUresult (*device)(CUdevice*,int); CUresult (*name)(char*,int,CUdevice);
 CUresult (*uuid)(CUuuid*,CUdevice); CUresult (*attribute)(int*,CUdevice_attribute,CUdevice);
 CUresult (*retain)(CUcontext*,CUdevice); CUresult (*release)(CUdevice);
 CUresult (*push)(CUcontext); CUresult (*pop)(CUcontext*);
 CUresult (*allocate)(CUdeviceptr*,size_t); CUresult (*free)(CUdeviceptr);
 CUresult (*htod)(CUdeviceptr,const void*,size_t); CUresult (*dtoh)(void*,CUdeviceptr,size_t);
 CUresult (*module)(CUmodule*,const void*); CUresult (*function)(CUfunction*,CUmodule,const char*);
 CUresult (*unload)(CUmodule); CUresult (*stream)(CUstream*,unsigned);
 CUresult (*stream_destroy)(CUstream); CUresult (*sync)(CUstream);
 CUresult (*launch)(CUfunction,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,CUstream,void**,void**);
} LateWitnessDriver;
#endif
static struct {
 const RequestWitnessAPI*api;LateWitnessDriver d;int attempted,armed,finished,failed,retained,pushed,registration_attempted,registered;
 CUdevice device;CUcontext context;CUdeviceptr counter;CUmodule module;CUfunction function;CUstream stream;
} state;
static const char ptx[]=
 ".version 7.0\n.target sm_80\n.address_size 64\n"
 ".visible .entry late_tick(.param .u64 counter){\n"
 ".reg .b32 %r; .reg .b64 %rd; ld.param.u64 %rd,[counter];\n"
 "atom.global.add.u32 %r,[%rd],1; ret; }\n";
static int fail(unsigned code){state.failed=1;if(state.api&&state.api->fail){request_capture_diagnostic_v1(1,code,0,0);state.api->fail(code);}return 0;}
static int success(CUresult result,unsigned code){if(result==CUDA_SUCCESS)return 1;if(state.api)request_capture_diagnostic_v1(2,code,(int32_t)result,0);return fail(code);}
static int valid_api(const RequestWitnessAPI*api){return api&&api->abi_version==REQUEST_CAPTURE_ABI_VERSION&&api->struct_size==sizeof(*api)&&api->mark&&api->value&&api->fail;}
#ifdef REQUEST_WITNESS_CPU_TEST
static int cpu_registration_failure;
void request_late_witness_set_cpu_driver(const LateWitnessDriver*d){state.d=*d;}
void request_late_witness_set_cpu_registration_failure(int value){cpu_registration_failure=value;}
static int driver_load(void){return state.d.init&&state.d.launch&&state.d.release;}
#else
static int driver_load(void){
 void*library=dlopen("libcuda.so.1",RTLD_NOW|RTLD_LOCAL);if(!library)return 0;
 /* Deliberately retain the driver mapping through all finalizers. The CUDA
  * objects and primary-context reference are released, not the loader DSO. */
 #define LOAD(field,name) do{void*p=dlsym(library,name);if(!p)return 0;memcpy(&state.d.field,&p,sizeof(p));}while(0)
 LOAD(init,"cuInit");LOAD(version,"cuDriverGetVersion");LOAD(count,"cuDeviceGetCount");LOAD(device,"cuDeviceGet");LOAD(name,"cuDeviceGetName");LOAD(uuid,"cuDeviceGetUuid_v2");LOAD(attribute,"cuDeviceGetAttribute");
 LOAD(retain,"cuDevicePrimaryCtxRetain");LOAD(release,"cuDevicePrimaryCtxRelease_v2");LOAD(push,"cuCtxPushCurrent_v2");LOAD(pop,"cuCtxPopCurrent_v2");
 LOAD(allocate,"cuMemAlloc_v2");LOAD(free,"cuMemFree_v2");LOAD(htod,"cuMemcpyHtoD_v2");LOAD(dtoh,"cuMemcpyDtoH_v2");
 LOAD(module,"cuModuleLoadData");LOAD(function,"cuModuleGetFunction");LOAD(unload,"cuModuleUnload");LOAD(stream,"cuStreamCreate");LOAD(stream_destroy,"cuStreamDestroy_v2");LOAD(sync,"cuStreamSynchronize");LOAD(launch,"cuLaunchKernel");
 #undef LOAD
 return 1;
}
#endif
static int uuid_format(char out[41],const CUuuid*u){const unsigned char*b=(const unsigned char*)u->bytes;return snprintf(out,41,"GPU-%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",b[0],b[1],b[2],b[3],b[4],b[5],b[6],b[7],b[8],b[9],b[10],b[11],b[12],b[13],b[14],b[15])==40;}
int request_late_witness_arm_v1(const RequestWitnessAPI*api){
 if(state.attempted)return fail(4110);
 state.attempted=1;const RequestWitnessAPI*published=request_capture_witness_api_v1();
 if(!valid_api(published)){state.failed=1;return 0;}state.api=published;
 if(api!=published)return fail(4101);
 const char*execute=getenv("TULSHE_MAYA_CUPTI_EXECUTE"),*visible=getenv("CUDA_VISIBLE_DEVICES"),*physical=getenv("NVIDIA_VISIBLE_DEVICES");
 const char*expected=request_capture_expected_gpu_uuid_v1();
 if(!execute||strcmp(execute,"GPU0_ONLY")||!visible||strcmp(visible,"0")||!expected||strlen(expected)!=40||!physical||(strcmp(physical,expected)&&strcmp(physical,"void")))return fail(4102);
 if(!driver_load())return fail(4103);
 int count=0,version=0,major=0,minor=0;CUuuid uuid;char name[128]={0},actual[41];
 if(!success(state.d.init(0),4104)||!success(state.d.version(&version),4104)||version<12080||!success(state.d.count(&count),4104)||count!=1||
    !success(state.d.device(&state.device,0),4104)||!success(state.d.name(name,sizeof(name),state.device),4104)||
    !success(state.d.attribute(&major,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR,state.device),4104)||!success(state.d.attribute(&minor,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MINOR,state.device),4104)||
    major!=8||minor!=0||!strstr(name,"A100")||!success(state.d.uuid(&uuid,state.device),4104)||!uuid_format(actual,&uuid)||strcmp(actual,expected))return fail(4104);
 if(!success(state.d.retain(&state.context,state.device),4105))return 0;
 state.retained=1;
 if(!request_capture_witness_reference_v1(1,0))return fail(4112);
 if(!success(state.d.push(state.context),4106))return 0;
 state.pushed=1;
 unsigned zero=0;
 if(!success(state.d.allocate(&state.counter,sizeof(zero)),4107)||!success(state.d.htod(state.counter,&zero,sizeof(zero)),4107)||
    !success(state.d.module(&state.module,ptx),4108)||!success(state.d.function(&state.function,state.module,"late_tick"),4108)||
    !success(state.d.stream(&state.stream,CU_STREAM_NON_BLOCKING),4109))return 0;
 CUcontext popped=NULL;if(!success(state.d.pop(&popped),4111)||popped!=state.context)return fail(4111);state.pushed=0;
 state.armed=1;return 1;
}
static void cleanup(void){
 if(!state.retained)return;
 if(!state.pushed){if(!success(state.d.push(state.context),4210))return;state.pushed=1;}
 if(state.stream&&success(state.d.stream_destroy(state.stream),4211))state.stream=NULL;
 if(state.module&&success(state.d.unload(state.module),4212))state.module=NULL;
 if(state.counter&&success(state.d.free(state.counter),4213))state.counter=0;
 CUcontext popped=NULL;
 if(!success(state.d.pop(&popped),4214)||popped!=state.context)fail(4214);else state.pushed=0;
 if(!state.pushed&&success(state.d.release(state.device),4215)){
  state.retained=0;
  if(!request_capture_witness_reference_v1(0,0))fail(4217);
 }
}
static void request_late_atexit_finish(void){
 if(!state.registered||state.finished){fail(4305);_exit(73);}
 state.finished=1;
 if(state.armed&&!state.failed){
  if(!state.api->mark(REQUEST_LATE_ATEXIT_ENTER))fail(4201);
  if(!state.failed&&!state.pushed){if(success(state.d.push(state.context),4202))state.pushed=1;}
  if(!state.failed&&state.pushed){
   void*args[]={&state.counter};unsigned value=0;
   int launched=success(state.d.launch(state.function,1,1,1,1,1,1,0,state.stream,args,NULL),4203);
   int synchronized=success(state.d.sync(state.stream),4204);
   if(launched&&synchronized&&success(state.d.dtoh(&value,state.counter,sizeof(value)),4205)){
    if(value!=1)fail(4206);
    else if(!state.api->value(REQUEST_LATE_VALUE,1,value))fail(4206);
    else if(!state.api->mark(REQUEST_LATE_GPU_READBACK))fail(4207);
   }
  }
 }
 cleanup();
 if(!state.failed&&!request_capture_release_owner_reference_v1())fail(4218);
 if(state.armed&&!state.failed&&!state.api->mark(REQUEST_LATE_NATIVE_CLEANUP))fail(4216);
 if(state.failed)_exit(73);
}
int request_late_witness_register_v1(void){
 if(state.registration_attempted)return fail(4301);
 state.registration_attempted=1;
 if(!state.armed||state.failed||state.finished||state.registered)return fail(4302);
#ifdef REQUEST_WITNESS_CPU_TEST
 if(cpu_registration_failure)return fail(4303);
#endif
 if(atexit(request_late_atexit_finish))return fail(4303);
 state.registered=1;
 if(!request_capture_atexit_registered_v1())return fail(4304);
 return 1;
}
/* CPU-only audit: no Driver/Runtime calls may occur from this ELF finalizer. */
__attribute__((destructor))static void request_late_witness_elf_audit(void){
 if(!state.attempted&&!state.registration_attempted)return;
 if(!state.registered||!state.finished||state.failed||state.retained||state.pushed||state.stream||state.module||state.counter){
  fail(4306);_exit(73);
 }
}
