#define _GNU_SOURCE
#include "process_scope.h"
#include <dirent.h>
#include <errno.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/sched.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>
#if !defined(__x86_64__) || defined(__ILP32__)
#error exact_x86_64_native_ABI_required
#endif
static int applied;


int request_process_scope_apply_v1(void){
 if(applied)return 0;


 /* CLONE_THREAD keeps new execution in this instrumented TGID. clone3 has
  * pointer-indirect flags;

  ENOSYS forces glibc's audited legacy clone path.
  * Deny exec as well: no program can replace this collector after admission. */
 struct sock_filter instructions[]={
  BPF_STMT(BPF_LD|BPF_W|BPF_ABS,(uint32_t)offsetof(struct seccomp_data,arch)),
  BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,AUDIT_ARCH_X86_64,1,0),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_KILL_PROCESS),
  BPF_STMT(BPF_LD|BPF_W|BPF_ABS,(uint32_t)offsetof(struct seccomp_data,nr)),
  BPF_JUMP(BPF_JMP|BPF_JGE|BPF_K,0x40000000u,0,1),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM),
  BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,SYS_fork,0,1),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM),
  BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,SYS_vfork,0,1),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM),
  BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,SYS_clone3,0,1),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|ENOSYS),
  BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,SYS_execve,0,1),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM),
  BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,SYS_execveat,0,1),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM),
  BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,SYS_clone,0,4),
  BPF_STMT(BPF_LD|BPF_W|BPF_ABS,(uint32_t)offsetof(struct seccomp_data,args[0])),
  BPF_JUMP(BPF_JMP|BPF_JSET|BPF_K,CLONE_THREAD,1,0),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW),
  BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW)
 };

 struct sock_fprog program={(unsigned short)(sizeof(instructions)/sizeof(instructions[0])),instructions};

 if(prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0)||syscall(SYS_seccomp,SECCOMP_SET_MODE_FILTER,SECCOMP_FILTER_FLAG_TSYNC,&program)!=0)return 0;

 if(prctl(PR_GET_NO_NEW_PRIVS,0,0,0,0)!=1||prctl(PR_GET_SECCOMP,0,0,0,0)!=SECCOMP_MODE_FILTER)return 0;

 applied=1;
 return 1;

}
int request_process_scope_single_tgid_v1(void){
 /* A private PID namespace with native entry as PID1 is an admission
  * requirement. The filter is already installed, so no new process can race
  * this enumeration. Threads share the one measured TGID. */
 if(!applied||getpid()!=1)return 0;

 DIR*directory=opendir("/proc");
 if(!directory)return 0;
 struct dirent*entry;
 unsigned processes=0;
 int good=1;

 errno=0;
 while((entry=readdir(directory))){const char*s=entry->d_name;
 if(!*s)continue;
 int numeric=1;
 for(const char*p=s;
 *p;
 p++)if(*p<'0'||*p>'9'){numeric=0;
 break;
 }if(!numeric)continue;
 if(strcmp(s,"1")){good=0;break;}
 processes++;
 }
 if(errno)good=0;
 if(closedir(directory))good=0;
 return good&&processes==1;

}
