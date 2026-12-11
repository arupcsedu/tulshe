#define _GNU_SOURCE
#include "input_custody.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
/* Exact target-image OpenSSL3 API; production build authenticates that DSO.
 * CPU tests use the inspected host-system libcrypto, never extracted code. */
extern unsigned char*SHA256(const unsigned char*,size_t,unsigned char*);
#define INPUT_MAX UINT64_C(16000)
#define FILE_MAX (UINT64_C(16)*1024*1024)
#define REQUIRED_SEALS (F_SEAL_WRITE|F_SEAL_SHRINK|F_SEAL_GROW|F_SEAL_SEAL)
static const char*gpu_lock="/shared/gpu0.lock";
static const char*gpu_poison="/shared/gpu0.lock.poison";
#ifdef REQUEST_INPUT_CPU_TEST
static char test_lock[PATH_MAX],test_poison[PATH_MAX];static void(*test_hash_hook)(void);
int request_input_test_paths_v1(const char*lock_path,const char*poison_path){
 if(!lock_path||!poison_path||lock_path[0]!='/'||poison_path[0]!='/'||strlen(lock_path)>=PATH_MAX||strlen(poison_path)>=PATH_MAX)return 0;
 strcpy(test_lock,lock_path);strcpy(test_poison,poison_path);gpu_lock=test_lock;gpu_poison=test_poison;return 1;
}
void request_input_test_hash_hook_v1(void(*hook)(void)){test_hash_hook=hook;}
#endif
static int canonical(const char*path){char resolved[PATH_MAX];return path&&path[0]=='/'&&strlen(path)<PATH_MAX&&realpath(path,resolved)&&!strcmp(path,resolved);}
static int identity(const struct stat*a,const struct stat*b){
 return a->st_dev==b->st_dev&&a->st_ino==b->st_ino&&a->st_uid==b->st_uid&&a->st_gid==b->st_gid&&a->st_mode==b->st_mode&&a->st_nlink==b->st_nlink&&a->st_size==b->st_size&&
 a->st_mtim.tv_sec==b->st_mtim.tv_sec&&a->st_mtim.tv_nsec==b->st_mtim.tv_nsec&&a->st_ctim.tv_sec==b->st_ctim.tv_sec&&a->st_ctim.tv_nsec==b->st_ctim.tv_nsec;
}
static int regular(const struct stat*s,int private_required,int current_only){
 return S_ISREG(s->st_mode)&&s->st_nlink==1&&!(s->st_mode&0022)&&
 (s->st_uid==getuid()||(!current_only&&s->st_uid==0))&&(!private_required||(s->st_mode&07777)==0600);
}
static int unchanged(const char*path,int fd,const struct stat*before){struct stat opened,linked;return canonical(path)&&!fstat(fd,&opened)&&!lstat(path,&linked)&&identity(before,&opened)&&identity(&opened,&linked);}
static int expected_digest(const char*text,unsigned char digest[32]){
 if(!text||strlen(text)!=64)return 0;
 for(unsigned i=0;i<32;i++){
  unsigned byte=0;
  for(unsigned k=0;k<2;k++){unsigned char c=(unsigned char)text[2*i+k];unsigned digit;if(c>='0'&&c<='9')digit=c-'0';else if(c>='a'&&c<='f')digit=c-'a'+10;else return 0;byte=byte*16+digit;}
  digest[i]=(unsigned char)byte;
 }
 return 1;
}
static int matches(const unsigned char*bytes,size_t count,const unsigned char expected[32]){
 unsigned char observed[32];if(!SHA256(bytes,count,observed))return 0;
#ifdef REQUEST_INPUT_CPU_TEST
 if(test_hash_hook){void(*hook)(void)=test_hash_hook;test_hash_hook=NULL;hook();}
#endif
 unsigned difference=0;for(unsigned i=0;i<32;i++)difference|=observed[i]^expected[i];return difference==0;
}
static int read_file(const char*path,const char*sha256,uint64_t maximum,int private_required,int current_only,
                     unsigned char**data,size_t*size,int*opened_fd,struct stat*pin){
 int fd=-1;unsigned char*buffer=NULL;unsigned char expected[32];struct stat before,opened;
 if(!data||!size||!opened_fd||!pin||!maximum||maximum>FILE_MAX||(private_required!=0&&private_required!=1)||!expected_digest(sha256,expected)||!canonical(path)||
    lstat(path,&before)||!regular(&before,private_required,current_only)||before.st_size<0||(uint64_t)before.st_size>maximum)return 0;
 fd=open(path,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);if(fd<0)return 0;
 if(fstat(fd,&opened)||!identity(&before,&opened))goto refused;
 size_t count=(size_t)before.st_size;buffer=malloc(count?count:1);if(!buffer)goto refused;
 size_t offset=0;while(offset<count){ssize_t got=read(fd,buffer+offset,count-offset);if(got<0&&errno==EINTR)continue;if(got<=0)goto refused;offset+=(size_t)got;}
 unsigned char extra;ssize_t got;do{got=read(fd,&extra,1);}while(got<0&&errno==EINTR);if(got!=0||!matches(buffer,count,expected)||!unchanged(path,fd,&before))goto refused;
 *data=buffer;*size=count;*opened_fd=fd;*pin=before;return 1;
 refused:if(fd>=0)close(fd);free(buffer);return 0;
}
int request_file_pin_v1(const char*path,const char*sha256,uint64_t maximum,int private_required){
 unsigned char*bytes=NULL;size_t size=0;int fd=-1;struct stat pin;
 int good=read_file(path,sha256,maximum,private_required,0,&bytes,&size,&fd,&pin);
 if(good)good=unchanged(path,fd,&pin);
 if(fd>=0)close(fd);
 free(bytes);return good;
}
int request_input_seal_v1(const char*path,const char*sha256,int*readonly_sealed_fd,uint64_t*size){
 if(readonly_sealed_fd)*readonly_sealed_fd=-1;
 if(size)*size=0;
 if(!readonly_sealed_fd||!size)return 0;
 unsigned char*bytes=NULL;size_t count=0;int original=-1,memory=-1,readonly=-1;struct stat pin,mem,ro;int good=0;
 if(!read_file(path,sha256,INPUT_MAX,1,1,&bytes,&count,&original,&pin)||!count)goto done;
 memory=memfd_create("tulshe-maya-input",MFD_ALLOW_SEALING|MFD_CLOEXEC);if(memory<0||fchmod(memory,0600))goto done;
 size_t offset=0;while(offset<count){ssize_t wrote=write(memory,bytes+offset,count-offset);if(wrote<0&&errno==EINTR)continue;if(wrote<=0)goto done;offset+=(size_t)wrote;}
 if(fcntl(memory,F_ADD_SEALS,REQUIRED_SEALS)||fcntl(memory,F_GET_SEALS)!=REQUIRED_SEALS||fstat(memory,&mem)||!S_ISREG(mem.st_mode)||mem.st_nlink!=0||(mem.st_mode&07777)!=0600||mem.st_uid!=getuid()||(uint64_t)mem.st_size!=count)goto done;
 char proc[64];int length=snprintf(proc,sizeof(proc),"/proc/self/fd/%d",memory);if(length<=0||(size_t)length>=sizeof(proc))goto done;
 readonly=open(proc,O_RDONLY|O_CLOEXEC);if(readonly<0||fstat(readonly,&ro)||ro.st_dev!=mem.st_dev||ro.st_ino!=mem.st_ino||ro.st_size!=mem.st_size||(ro.st_mode&07777)!=0600||
  (fcntl(readonly,F_GETFL)&O_ACCMODE)!=O_RDONLY||fcntl(readonly,F_GET_SEALS)!=REQUIRED_SEALS||lseek(readonly,0,SEEK_SET)!=0)goto done;
 unsigned char*copy=malloc(count);if(!copy)goto done;size_t got_count=0;
 while(got_count<count){ssize_t got=read(readonly,copy+got_count,count-got_count);if(got<0&&errno==EINTR)continue;if(got<=0)break;got_count+=(size_t)got;}
 good=got_count==count&&!memcmp(bytes,copy,count)&&unchanged(path,original,&pin)&&lseek(readonly,0,SEEK_SET)==0;free(copy);
 if(good){*readonly_sealed_fd=readonly;readonly=-1;*size=count;}
 done:if(readonly>=0)close(readonly);if(memory>=0)close(memory);if(original>=0)close(original);free(bytes);return good;
}
int request_gpu0_lock_v1(const char*poison_sha256,int*lock_fd){
 if(lock_fd)*lock_fd=-1;
 if(!lock_fd)return 0;
 unsigned char expected[32];struct stat before,opened,poison_pin;unsigned char*bytes=NULL;size_t count=0;int lock=-1,poison=-1,good=0;
 if(!expected_digest(poison_sha256,expected)||!canonical(gpu_lock)||lstat(gpu_lock,&before)||!regular(&before,1,1))return 0;
 lock=open(gpu_lock,O_RDWR|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);if(lock<0)return 0;
 if(fstat(lock,&opened)||!identity(&before,&opened)||flock(lock,LOCK_EX|LOCK_NB))goto done;
 if(!read_file(gpu_poison,poison_sha256,INPUT_MAX,1,1,&bytes,&count,&poison,&poison_pin)||!count||!unchanged(gpu_lock,lock,&before)||!unchanged(gpu_poison,poison,&poison_pin))goto done;
 good=1;*lock_fd=lock;lock=-1;
 done:if(poison>=0)close(poison);if(lock>=0)close(lock);free(bytes);return good;
}
