#define _GNU_SOURCE
#define REQUEST_WITNESS_CPU_TEST 1
#include "late_witness.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static const char*fault;static unsigned counter,launches,retains,releases;static int pushes,driver_dead,after_dead,init_seen,registration_window,witness_reference;
static void driver_shutdown(void){driver_dead=1;printf("{\"driver_shutdown\":true,\"launches\":%u,\"releases\":%u}\n",launches,releases);fflush(stdout);}
#define GPU_ALIVE do{if(driver_dead){after_dead++;return CUDA_ERROR_DEINITIALIZED;}}while(0)
#define BAD(name) (!strcmp(fault,name))
static CUresult ok_init(unsigned flags){GPU_ALIVE;(void)flags;if(BAD("init"))return CUDA_ERROR_UNKNOWN;if(!init_seen++){if(atexit(driver_shutdown))return CUDA_ERROR_UNKNOWN;}return CUDA_SUCCESS;}
static CUresult version(int*p){GPU_ALIVE;*p=BAD("version")?12070:13000;return CUDA_SUCCESS;}
static CUresult count(int*p){GPU_ALIVE;*p=BAD("count")?2:1;return CUDA_SUCCESS;}
static CUresult device(CUdevice*p,int ordinal){GPU_ALIVE;if(ordinal)return CUDA_ERROR_INVALID_DEVICE;*p=0;return CUDA_SUCCESS;}
static CUresult name(char*p,int length,CUdevice dev){GPU_ALIVE;(void)dev;snprintf(p,(size_t)length,"%s",BAD("name")?"NVIDIA H100":"NVIDIA A100-SXM4-80GB");return CUDA_SUCCESS;}
static CUresult uuid(CUuuid*p,CUdevice dev){GPU_ALIVE;(void)dev;memset(p,0,sizeof(*p));p->bytes[15]=BAD("uuid")?5:0;return CUDA_SUCCESS;}
static CUresult attribute(int*p,CUdevice_attribute attr,CUdevice dev){GPU_ALIVE;(void)dev;*p=attr==CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR?8:BAD("minor")?1:0;return CUDA_SUCCESS;}
static CUresult retain(CUcontext*p,CUdevice dev){GPU_ALIVE;(void)dev;if(BAD("retain"))return CUDA_ERROR_UNKNOWN;*p=(CUcontext)1;retains++;return CUDA_SUCCESS;}
static CUresult release(CUdevice dev){GPU_ALIVE;(void)dev;if(BAD("release"))return CUDA_ERROR_UNKNOWN;releases++;printf("{\"release\":%u,\"launches\":%u}\n",releases,launches);fflush(stdout);return CUDA_SUCCESS;}
static CUresult push(CUcontext context){GPU_ALIVE;if(context!=(CUcontext)1||BAD("push"))return CUDA_ERROR_INVALID_CONTEXT;pushes++;return CUDA_SUCCESS;}
static CUresult pop(CUcontext*p){GPU_ALIVE;if(BAD("pop"))return CUDA_ERROR_UNKNOWN;if(!pushes)return CUDA_ERROR_INVALID_CONTEXT;pushes--;*p=BAD("wrong_pop")?(CUcontext)2:(CUcontext)1;return CUDA_SUCCESS;}
static CUresult allocate(CUdeviceptr*p,size_t bytes){GPU_ALIVE;if(bytes!=4||BAD("allocate"))return CUDA_ERROR_UNKNOWN;*p=123;return CUDA_SUCCESS;}
static CUresult memfree(CUdeviceptr p){GPU_ALIVE;return p!=123||BAD("free")?CUDA_ERROR_UNKNOWN:CUDA_SUCCESS;}
static CUresult htod(CUdeviceptr p,const void*data,size_t bytes){GPU_ALIVE;if(p!=123||bytes!=4||BAD("htod"))return CUDA_ERROR_UNKNOWN;memcpy(&counter,data,4);return CUDA_SUCCESS;}
static CUresult dtoh(void*data,CUdeviceptr p,size_t bytes){GPU_ALIVE;if(p!=123||bytes!=4||BAD("dtoh"))return CUDA_ERROR_UNKNOWN;memcpy(data,&counter,4);return CUDA_SUCCESS;}
static CUresult module(CUmodule*p,const void*data){GPU_ALIVE;if(!strstr(data,".target sm_80")||BAD("module"))return CUDA_ERROR_UNKNOWN;*p=(CUmodule)1;return CUDA_SUCCESS;}
static CUresult function(CUfunction*p,CUmodule mod,const char*symbol){GPU_ALIVE;if(mod!=(CUmodule)1||strcmp(symbol,"late_tick")||BAD("function"))return CUDA_ERROR_UNKNOWN;*p=(CUfunction)1;return CUDA_SUCCESS;}
static CUresult unload(CUmodule mod){GPU_ALIVE;return mod!=(CUmodule)1||BAD("unload")?CUDA_ERROR_UNKNOWN:CUDA_SUCCESS;}
static CUresult stream(CUstream*p,unsigned flags){GPU_ALIVE;if(flags!=CU_STREAM_NON_BLOCKING||BAD("stream"))return CUDA_ERROR_UNKNOWN;*p=(CUstream)1;return CUDA_SUCCESS;}
static CUresult destroy(CUstream s){GPU_ALIVE;return s!=(CUstream)1||BAD("stream_destroy")?CUDA_ERROR_UNKNOWN:CUDA_SUCCESS;}
static CUresult sync_stream(CUstream s){GPU_ALIVE;return s!=(CUstream)1||BAD("sync")?CUDA_ERROR_UNKNOWN:CUDA_SUCCESS;}
static CUresult launch(CUfunction fun,unsigned gx,unsigned gy,unsigned gz,unsigned bx,unsigned by,unsigned bz,unsigned shared,CUstream s,void**args,void**extra){GPU_ALIVE;
 if(fun!=(CUfunction)1||gx!=1||gy!=1||gz!=1||bx!=1||by!=1||bz!=1||shared||s!=(CUstream)1||extra||!args||*(CUdeviceptr*)args[0]!=123||BAD("launch"))return CUDA_ERROR_UNKNOWN;
 counter+=BAD("counter")?2:1;launches++;return CUDA_SUCCESS;
}
static int mark(unsigned stage){printf("{\"stage\":%u}\n",stage);fflush(stdout);return !(BAD("closed")||(BAD("mark50")&&stage==50)||(BAD("mark60")&&stage==60));}
static int value(unsigned slot,uint64_t expected,uint64_t observed){printf("{\"slot\":%u,\"expected\":%llu,\"observed\":%llu}\n",slot,(unsigned long long)expected,(unsigned long long)observed);fflush(stdout);return !BAD("value");}
static int fail_api(unsigned code){printf("{\"fail\":%u}\n",code);fflush(stdout);return 0;}
static RequestWitnessAPI api={REQUEST_CAPTURE_ABI_VERSION,sizeof(RequestWitnessAPI),mark,value,fail_api};
const RequestWitnessAPI*request_capture_witness_api_v1(void){if(BAD("factory_null"))return NULL;return &api;}
const char*request_capture_expected_gpu_uuid_v1(void){if(BAD("getter_null"))return NULL;if(BAD("getter_short"))return "GPU-4";return BAD("getter_mismatch")?"GPU-00000000-0000-0000-0000-000000000005":"GPU-00000000-0000-0000-0000-000000000000";}
void request_capture_diagnostic_v1(uint32_t event,uint32_t code,int32_t status,uint64_t detail){printf("{\"diagnostic\":true,\"event\":%u,\"technical_code\":%u,\"status\":%d,\"detail\":%llu}\n",event,code,status,(unsigned long long)detail);fflush(stdout);}
int request_capture_witness_reference_v1(uint32_t retained,int status){
 printf("{\"witness_reference\":%u,\"status\":%d}\n",retained,status);fflush(stdout);
 if(status||retained>1||retained==(unsigned)witness_reference)return 0;
 witness_reference=(int)retained;return !BAD(retained?"witness_retain_hook":"witness_release_hook");
}
int request_capture_release_owner_reference_v1(void){printf("{\"owner_release\":true,\"late_reference\":%d,\"late_releases\":%u}\n",witness_reference,releases);fflush(stdout);return !witness_reference&&releases==1&&!BAD("observer_release");}
int request_capture_atexit_registered_v1(void){printf("{\"registered_hook\":true,\"python_completed\":%s}\n",registration_window?"true":"false");fflush(stdout);return registration_window&&!BAD("registration_hook");}
__attribute__((destructor))static void audit_driver_calls(void){printf("{\"post_shutdown_driver_calls\":%d}\n",after_dead);fflush(stdout);if(after_dead)_exit(74);}
int main(int argc,char**argv){
 if(argc!=2)return 64;
 fault=argv[1];
 if(BAD("register_before_arm")){request_late_witness_register_v1();return 42;}
 LateWitnessDriver d={ok_init,version,count,device,name,uuid,attribute,retain,release,push,pop,allocate,memfree,htod,dtoh,module,function,unload,stream,destroy,sync_stream,launch};
 request_late_witness_set_cpu_driver(&d);if(BAD("abi"))api.abi_version=2;if(BAD("struct_size"))api.struct_size=0;
 int armed=request_late_witness_arm_v1(BAD("foreign_api")?NULL:&api);
 if(BAD("duplicate_arm"))request_late_witness_arm_v1(&api);
 printf("{\"arm\":%d,\"launches_before_atexit\":%u,\"retains\":%u}\n",armed,launches,retains);fflush(stdout);
 int registered=0;
 if(armed&&!BAD("skip_register")){
  registration_window=!BAD("register_before_python");request_late_witness_set_cpu_registration_failure(BAD("registration_failure"));
  registered=request_late_witness_register_v1();if(BAD("duplicate_register"))request_late_witness_register_v1();
 }
 printf("{\"registration\":%d,\"launches_before_return\":%u}\n",registered,launches);fflush(stdout);
 return armed&&(registered||BAD("skip_register"))?0:42;
}
