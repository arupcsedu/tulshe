#define _GNU_SOURCE
#define REQUEST_WITNESS_CPU_TEST 1
#include "../request_capture.h"
#include "../fixtures/late_witness.h"
#include <dlfcn.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
extern const LateWitnessDriver*request_test_driver(void);
int main(int argc,char**argv){
 if(argc!=4)return 64;
 const char*fault=getenv("EARLY_CPU_FAULT");
 if(!request_capture_begin_v1("torch_atexit_probe","GPU-00000000-0000-0000-0000-000000000004",argv[1]))return 65;
 void*late=NULL;int(*registration)(void)=NULL;
 if(!fault||strcmp(fault,"skip_late")){
  late=dlopen(argv[2],RTLD_NOW|RTLD_GLOBAL);if(!late)return 66;
  void*p=dlsym(late,"request_late_witness_set_cpu_driver");void(*set)(const LateWitnessDriver*)=NULL;memcpy(&set,&p,sizeof(p));
  p=dlsym(late,"request_late_witness_arm_v1");int(*arm)(const RequestWitnessAPI*)=NULL;memcpy(&arm,&p,sizeof(p));
  p=dlsym(late,"request_late_witness_register_v1");memcpy(&registration,&p,sizeof(p));
  if(!set||!arm||!registration)return 67;
  set(request_test_driver());if(!arm(request_capture_witness_api_v1()))return 68;
 }
 if(fault&&!strcmp(fault,"register_before_python")){registration();return 75;}
 const unsigned values[]={16,17,0,12};for(unsigned i=0;i<4;i++)if(!request_capture_value_v1(i+1,values[i],values[i]))return 69;
 if(!request_capture_python_end_v1(0))return 70;
 if(registration&&(!fault||strcmp(fault,"skip_registration"))){
  if(fault&&!strcmp(fault,"registration_failure")){void*p=dlsym(late,"request_late_witness_set_cpu_registration_failure");void(*set_failure)(int)=NULL;memcpy(&set_failure,&p,sizeof(p));if(!set_failure)return 75;set_failure(1);}
  if(!registration())return 76;
  if(fault&&!strcmp(fault,"duplicate_registration"))registration();
 }
 if(fault&&!strcmp(fault,"late_before_main")){dlclose(late);return 71;}
 if(!request_capture_main_return_v1())return 72;
 if(fault&&!strcmp(fault,"signal_before_return"))raise(SIGTERM);
 if(fault&&!strcmp(fault,"parent_swap")){
  char directory[PATH_MAX],moved[PATH_MAX];snprintf(directory,sizeof(directory),"%s",argv[1]);char*slash=strrchr(directory,'/');if(!slash)return 73;*slash=0;
  if(snprintf(moved,sizeof(moved),"%s.moved",directory)<0||rename(directory,moved)||mkdir(directory,0700))return 74;
 }
 return 0;
}
