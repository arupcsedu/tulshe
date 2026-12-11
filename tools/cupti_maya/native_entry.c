#define _GNU_SOURCE
#include "request_capture.h"
#include "collector.h"
#include "process_scope.h"
#include "input-cpu/input_custody.h"
#include "maya_source_pins.h"
#include <Python.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
static int kept_lock=-1;


static int same_attempt(const char*output,const char*result,const char*capture){
 const char*prefix="/runtime/attempts/raw-";

 size_t n=strlen(prefix);


 if(!output||!result||!capture||strncmp(output,prefix,n)||strncmp(result,prefix,n)||strncmp(capture,prefix,n))return 0;


 if(strlen(output)!=n+64+11||strlen(result)!=n+64+12||strlen(capture)!=n+64+13||memcmp(output,result,n+64)||memcmp(output,capture,n+64)||strcmp(output+n+64,"/output.wav")||strcmp(result+n+64,"/result.json")||strcmp(capture+n+64,"/capture.json"))return 0;


 for(size_t i=n;

 i<n+64;

 i++)if(!((output[i]>='0'&&output[i]<='9')||(output[i]>='a'&&output[i]<='f')))return 0;


 return 1;


}
static int quiet_output_and_sealed_input(int input){
 int fd=open("/dev/null",O_RDWR|O_NOFOLLOW|O_CLOEXEC);

 struct stat s;


 if(fd<0||fstat(fd,&s)||!S_ISCHR(s.st_mode)||major(s.st_rdev)!=1||minor(s.st_rdev)!=3)return 0;


 int good=dup2(fd,1)>=0&&dup2(fd,2)>=0&&dup2(input,0)>=0;


 if(fd>2)close(fd);

 if(input>2)close(input);

 return good;


}
static int run_python(const char*output,const char*result){
 PyConfig config;

 PyConfig_InitIsolatedConfig(&config);

 config.parse_argv=1;

 config.use_environment=0;

 config.user_site_directory=0;

 config.site_import=0;

 config.safe_path=1;

 config.write_bytecode=0;

 config.install_signal_handlers=0;

 config.module_search_paths_set=1;


 PyStatus status=PyConfig_SetString(&config,&config.home,L"/opt/conda");


 if(!PyStatus_Exception(status))status=PyConfig_SetString(&config,&config.program_name,L"/opt/conda/bin/python");


 if(!PyStatus_Exception(status))status=PyConfig_SetString(&config,&config.executable,L"/opt/conda/bin/python");


 static const wchar_t*paths[]={L"/opt/conda/lib/python311.zip",L"/opt/conda/lib/python3.11",L"/opt/conda/lib/python3.11/lib-dynload",L"/opt/conda/lib/python3.11/site-packages",L"/opt/tulshe"};


 for(unsigned i=0;

 i<sizeof(paths)/sizeof(paths[0])&&!PyStatus_Exception(status);

 i++)status=PyWideStringList_Append(&config.module_search_paths,paths[i]);


 char*arguments[]={"/opt/conda/bin/python","-m","services.workers.media.native.maya_engine","--child","--output",(char*)output,"--result",(char*)result};


 if(!PyStatus_Exception(status))status=PyConfig_SetBytesArgv(&config,8,arguments);


 if(!PyStatus_Exception(status))status=Py_InitializeFromConfig(&config);

 PyConfig_Clear(&config);


 if(PyStatus_Exception(status)){if(Py_IsInitialized())Py_FinalizeEx();

 return 71;

 }
 return Py_RunMain();


}
int main(int argc,char**argv){
 const char*names[]={"--capture-output","--input","--input-sha256","--assets-sha256","--poison-sha256","--output","--result","--gpu-uuid"};


 if(argc!=17)return 64;

 for(unsigned i=0;

 i<8;

 i++)if(strcmp(argv[1+2*i],names[i]))return 64;


 if(!same_attempt(argv[12],argv[14],argv[2]))return 64;


 const char*execute=getenv("TULSHE_MAYA_CUPTI_EXECUTE"),*old=getenv("TULSHE_MAYA_KERNEL_PROFILE_ENABLED");


 if(!getenv("TULSHE_MAYA_DEVICE0_BENCHMARK")||strcmp(getenv("TULSHE_MAYA_DEVICE0_BENCHMARK"),"1")||!getenv("TULSHE_MEDIA_GPU_LOCK")||strcmp(getenv("TULSHE_MEDIA_GPU_LOCK"),"/shared/gpu0.lock")||!execute||strcmp(execute,"GPU0_ONLY")||(old&&*old&&strcmp(old,"0"))||(getenv("TULSHE_CUPTI_PROFILE_CHILD")&&*getenv("TULSHE_CUPTI_PROFILE_CHILD")))return 64;


 for(unsigned i=0;

 i<MAYA_SOURCE_COUNT;

 i++)if(!request_file_pin_v1(maya_source_pins[i].path,maya_source_pins[i].sha256,16u*1024u*1024u,0))return 65;


 if(!request_file_pin_v1("/opt/maya-wheel-manifest.json",MAYA_WHEEL_SHA256,1024u*1024u,0)||!request_file_pin_v1("/opt/maya-system-packages.json",MAYA_SYSTEM_SHA256,1024u*1024u,0)||!request_file_pin_v1("/run/maya-assets.json",argv[8],2u*1024u*1024u,1))return 65;


 int input=-1;

 uint64_t input_size=0;


 if(!request_input_seal_v1(argv[4],argv[6],&input,&input_size)||!request_gpu0_lock_v1(argv[10],&kept_lock))return 66;


 char fd_text[32];

 if(snprintf(fd_text,sizeof(fd_text),"%d",kept_lock)<0||setenv("TULSHE_MAYA_LOCK_FD",fd_text,1))return 66;


 if(!request_capture_diagnostic_start_v1())return 67;
 if(!quiet_output_and_sealed_input(input))return 67;

 if(!request_process_scope_apply_v1()||!request_process_scope_single_tgid_v1())return 67;

 capture_process_scope();


 capture_input_pins(argv[6],argv[8],argv[10],input_size);


 if(!request_capture_begin_v1("maya_creator_gpu0_probe",argv[16],argv[2]))return 68;


 void*late=dlopen("/candidate/build/libtulshe_request_late.so",RTLD_NOW|RTLD_GLOBAL);

 if(!late){request_capture_fail_v1(2002);

 return 69;

 }
 void*symbol=dlsym(late,"request_late_witness_arm_v1");

 int(*arm)(const RequestWitnessAPI*)=NULL;

 memcpy(&arm,&symbol,sizeof(symbol));


 if(!arm||!arm(request_capture_witness_api_v1())){request_capture_fail_v1(2003);

 return 70;

 }
 int status=run_python(argv[12],argv[14]);

 if(!request_capture_python_end_v1(status))return 71;


 symbol=dlsym(late,"request_late_witness_register_v1");
 int(*register_late)(void)=NULL;memcpy(&register_late,&symbol,sizeof(symbol));
 if(!register_late||!register_late()){request_capture_fail_v1(2004);return 72;}
 if(!request_capture_main_return_v1())return 72;


 /* physical GPU lock stays open through late and early DT_FINI. */
 return status;


}
