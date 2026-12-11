#define _GNU_SOURCE
#include "lifecycle.h"
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* No model, Python, Runtime API, compiler subprocess or competing device
 * flock. The root operator retains the canonical device OFD throughout. */
static struct{CUcontext context;CUdeviceptr counter;CUmodule module;CUfunction function;CUstream stream;int pushed,failed,released,registered;} control;
static const char ptx[]=
 ".version 7.0\n.target sm_80\n.address_size 64\n"
 ".visible .entry tick(.param .u64 counter,.param .u32 cycles){\n"
 ".reg .pred %p; .reg .b32 %r<3>; .reg .b64 %rd<5>;\n"
 "ld.param.u64 %rd0,[counter]; atom.global.add.u32 %r0,[%rd0],1;\n"
 "mov.u64 %rd1,%clock64; ld.param.u32 %r1,[cycles]; cvt.u64.u32 %rd2,%r1; add.u64 %rd3,%rd1,%rd2;\n"
 "L: mov.u64 %rd4,%clock64; setp.lt.u64 %p,%rd4,%rd3; @%p bra L; ret; }\n";
static int failure(uint32_t code,int status){control.failed=1;lifecycle_error(code,status);return 0;}
static int cuda_ok(CUresult status,uint32_t code){return status==CUDA_SUCCESS?1:failure(code,(int)status);}
static int uuid_valid(const char*u){
 if(!u||strlen(u)!=40||strncmp(u,"GPU-",4))return 0;
 for(unsigned i=4;i<40;i++)if(i==12||i==17||i==22||i==27){if(u[i]!='-')return 0;}else if(!((u[i]>='0'&&u[i]<='9')||(u[i]>='a'&&u[i]<='f')))return 0;
 return 1;
}
static int private_file(const char*path){
 char canonical[PATH_MAX];struct stat before,opened,linked;
 if(!realpath(path,canonical)||strcmp(canonical,path)||lstat(path,&before)||!S_ISREG(before.st_mode)||before.st_uid!=getuid()||(before.st_mode&0777)!=0600||before.st_nlink!=1)return 0;
 int fd=open(path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);if(fd<0)return 0;
 int good=!fstat(fd,&opened)&&!lstat(path,&linked)&&S_ISREG(opened.st_mode)&&opened.st_uid==getuid()&&(opened.st_mode&0777)==0600&&opened.st_nlink==1&&
  before.st_dev==opened.st_dev&&before.st_ino==opened.st_ino&&opened.st_dev==linked.st_dev&&opened.st_ino==linked.st_ino&&
  before.st_uid==opened.st_uid&&before.st_mode==opened.st_mode&&before.st_nlink==opened.st_nlink&&before.st_size==opened.st_size&&
  linked.st_uid==opened.st_uid&&linked.st_mode==opened.st_mode&&linked.st_nlink==opened.st_nlink&&linked.st_size==opened.st_size;
 if(close(fd))good=0;
 return good;
}
static int custody_files(void){
#ifdef REQUEST_SHUTDOWN_CPU_TEST
 const char*root=getenv("REQUEST_SHUTDOWN_CPU_SHARED");char lock[PATH_MAX],poison[PATH_MAX];
 if(!root||snprintf(lock,sizeof(lock),"%s/gpu4.lock",root)<0||snprintf(poison,sizeof(poison),"%s/gpu4.lock.poison",root)<0||strlen(root)>PATH_MAX-32)return 0;
 return private_file(lock)&&private_file(poison);
#else
 return private_file("/shared/gpu4.lock")&&private_file("/shared/gpu4.lock.poison");
#endif
}
static int pop_context(uint32_t code){
 if(!control.pushed)return 1;
 CUcontext popped=NULL;
 if(!cuda_ok(cuCtxPopCurrent(&popped),code)||popped!=control.context)return failure(code,0);
 control.pushed=0;return 1;
}
static void cleanup(void){
 if((control.stream||control.module||control.counter)&&!control.pushed){if(cuda_ok(cuCtxPushCurrent(control.context),6220))control.pushed=1;}
 if(control.pushed){
  if(control.stream){cuda_ok(cuStreamDestroy(control.stream),6221);control.stream=NULL;}
  if(control.module){cuda_ok(cuModuleUnload(control.module),6222);control.module=NULL;}
  if(control.counter){cuda_ok(cuMemFree(control.counter),6223);control.counter=0;}
  pop_context(6224);
 }
 if(!control.released){if(!lifecycle_release_primary())control.failed=1;control.released=1;}
}
static int tick_and_read(uint32_t expected,uint32_t slot,uint32_t base){
 unsigned cycles=100000,observed=0;void*parameters[]={&control.counter,&cycles};
 if(!cuda_ok(cuLaunchKernel(control.function,1,1,1,1,1,1,0,control.stream,parameters,NULL),base))return 0;
 CUresult synchronized=cuStreamSynchronize(control.stream);
 if(!cuda_ok(synchronized,base+1))return 0;
 if(!cuda_ok(cuMemcpyDtoH(&observed,control.counter,sizeof(observed)),base+2))return 0;
 if(observed!=expected)return failure(base+3,(int)observed);
 if(!lifecycle_value(slot,expected,observed,(int)synchronized))return failure(base+4,0);
 return 1;
}
static void atexit_witness(void){
 if(control.failed){cleanup();_exit(73);}
 if(!lifecycle_mark(40))failure(6200,0);
 if(!control.failed&&cuda_ok(cuCtxPushCurrent(control.context),6201))control.pushed=1;
 if(!control.failed)tick_and_read(2,2,6210);
 if(!control.failed&&!lifecycle_mark(50))failure(6215,0);
 cleanup();
 if(!control.failed&&!lifecycle_mark(60))failure(6230,0);
 if(control.failed)_exit(73);
}
int main(int argc,char**argv){
 if(argc!=7||strcmp(argv[1],"--mode")||strcmp(argv[2],"main_plus_atexit")||strcmp(argv[3],"--gpu4-uuid")||strcmp(argv[5],"--output")||!uuid_valid(argv[4]))return 64;
 if(!custody_files())return 65;
 if(!lifecycle_begin(argv[4],argv[6]))return 66;
 control.context=lifecycle_context();if(!control.context){failure(6100,0);cleanup();return 67;}
 if(cuda_ok(cuCtxPushCurrent(control.context),6101))control.pushed=1;
 unsigned zero=0;
 if(!control.failed&&(!cuda_ok(cuMemAlloc(&control.counter,sizeof(zero)),6102)||!cuda_ok(cuMemcpyHtoD(control.counter,&zero,sizeof(zero)),6103)||
  !cuda_ok(cuModuleLoadData(&control.module,ptx),6104)||!cuda_ok(cuModuleGetFunction(&control.function,control.module,"tick"),6105)||
  !cuda_ok(cuStreamCreate(&control.stream,CU_STREAM_NON_BLOCKING),6106)))control.failed=1;
 if(!control.failed)tick_and_read(1,1,6110);
 if(!control.failed)pop_context(6115);
 if(!control.failed&&!lifecycle_mark(20))failure(6116,0);
 if(control.failed){cleanup();return 67;}
 /* Registered only after Driver setup and the first completed kernel: native
  * evidence must establish this callback precedes Driver shutdown. */
 if(atexit(atexit_witness)){failure(6120,0);cleanup();return 68;}
 control.registered=1;
 if(!lifecycle_mark(30)){failure(6121,0);return 69;}
 return 0;
}
