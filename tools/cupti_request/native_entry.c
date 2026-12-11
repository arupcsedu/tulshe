#define _GNU_SOURCE
#include "request_capture.h"
#include <Python.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
static int quiet_output(void){int fd=open("/dev/null",O_RDWR|O_NOFOLLOW|O_CLOEXEC);
 struct stat info;
 if(fd<0||fstat(fd,&info)||!S_ISCHR(info.st_mode)||major(info.st_rdev)!=1||minor(info.st_rdev)!=3)return 0;
 int good=dup2(fd,STDOUT_FILENO)>=0&&dup2(fd,STDERR_FILENO)>=0&&dup2(fd,STDIN_FILENO)>=0;
 if(fd>2)close(fd);
 return good;
 }
static int run_python(const char*output){
 PyConfig config;
 PyConfig_InitIsolatedConfig(&config);
 config.parse_argv=0;
 config.use_environment=0;
 config.site_import=1;
 config.write_bytecode=0;
 config.install_signal_handlers=0;

 PyStatus status=PyConfig_SetString(&config,&config.home,L"/opt/conda");

 if(!PyStatus_Exception(status))status=PyConfig_SetString(&config,&config.program_name,L"/opt/conda/bin/python3.11");

 static const wchar_t*paths[]={L"/opt/conda/lib/python311.zip",L"/opt/conda/lib/python3.11",L"/opt/conda/lib/python3.11/lib-dynload",L"/opt/conda/lib/python3.11/site-packages",L"/opt/tulshe",L"/candidate/fixtures"};

 for(unsigned i=0;
 i<sizeof(paths)/sizeof(paths[0])&&!PyStatus_Exception(status);
 i++)status=PyWideStringList_Append(&config.module_search_paths,paths[i]);
 config.module_search_paths_set=1;

 char*arguments[]={"/candidate/fixtures/tiny_torch_fixture.py","--output",(char*)output};

 if(!PyStatus_Exception(status))status=PyConfig_SetBytesArgv(&config,3,arguments);

 if(!PyStatus_Exception(status))status=PyConfig_SetString(&config,&config.run_filename,L"/candidate/fixtures/tiny_torch_fixture.py");

 if(!PyStatus_Exception(status))status=Py_InitializeFromConfig(&config);
 PyConfig_Clear(&config);

 if(PyStatus_Exception(status)){if(Py_IsInitialized())Py_FinalizeEx();
 return 71;
 }
 return Py_RunMain();
  /* CPython finalization;
  native DSO closing is later. */
}
int main(int argc,char**argv){
 if(argc!=7||strcmp(argv[1],"--capture-output")||strcmp(argv[3],"--fixture-output")||strcmp(argv[5],"--gpu-uuid"))return 64;
 if(!request_capture_diagnostic_start_v1())return 64;

 if(!request_capture_begin_v1("torch_atexit_probe",argv[6],argv[2]))return 65;

 if(!quiet_output()){request_capture_fail_v1(2001);
 return 66;
 }
 void*late=dlopen("/candidate/build/libtulshe_request_late.so",RTLD_NOW|RTLD_GLOBAL);
 if(!late){request_capture_fail_v1(2002);
 return 67;
 }
 void*symbol=dlsym(late,"request_late_witness_arm_v1");
 int(*arm)(const RequestWitnessAPI*)=NULL;
 memcpy(&arm,&symbol,sizeof(symbol));

 if(!arm||!arm(request_capture_witness_api_v1())){request_capture_fail_v1(2003);
 return 68;
 }
 int status=run_python(argv[4]);
 if(!request_capture_python_end_v1(status))return 69;
 symbol=dlsym(late,"request_late_witness_register_v1");
 int(*register_late)(void)=NULL;memcpy(&register_late,&symbol,sizeof(symbol));
 if(!register_late||!register_late()){request_capture_fail_v1(2004);return 70;}

 if(!request_capture_main_return_v1())return 70;

 /* Retain the witness DSO. Its ordinary atexit callback runs GPU work; its
  * later ELF finalizer audits CPU state only, before CUPTI-only early close. */
 return status;

}
