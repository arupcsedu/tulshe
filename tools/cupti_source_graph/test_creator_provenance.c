#include "creator_provenance.h"
#include "numeric_map.h"
#include <stdio.h>
#include <string.h>

#define WANT(x) do{if(!(x)){fprintf(stderr,"creator control failed line %u\n",(unsigned)__LINE__);good=0;goto done;}}while(0)
static int full(CreatorProvenance*c,uint32_t thread,uint32_t corr,uint32_t cbid,uint64_t node,uint64_t sequence,int query){
 return creator_enter(c,thread,1,7,corr,cbid,sequence,1)==1&&creator_created(c,thread,1,1,node,sequence+1,0)==1&&creator_exit(c,thread,1,7,corr,cbid,sequence+2,1,0)==1&&(!query||creator_validate_query(c,1,node,sequence+3,0,cbid==307?0u:1u)==1);
}
static int volume(unsigned count,int collide){
 CreatorProvenance*c=creator_create((CreatorLimits){collide?129u:count,1});int good=1;uint64_t keys[129]={0};NumericMap probe={0};
 WANT(c!=NULL);
 if(collide){
  WANT(numeric_init(&probe,129));unsigned found=0;
  for(uint64_t candidate=1;found<129&&candidate<UINT64_C(2000000);candidate++){
   NumericEntry*e=numeric_slot(&probe,1,candidate,1);WANT(e!=NULL);
   if(e==probe.rows)keys[found++]=candidate;
   e->used=0;probe.count=0;
  }
  WANT(found==129);
 }
 for(unsigned i=0;i<count;i++){
  uint64_t node=collide?keys[i]:UINT64_C(0x10000000000)+i;uint64_t sequence=3u*(uint64_t)i+1;uint32_t cbid=i%2?281:307;
  WANT(creator_enter(c,1,1,7,i+1,cbid,sequence,1)==1);
  if(collide&&i==128){WANT(creator_created(c,1,1,1,node,sequence+1,0)==0);uint32_t type=99;WANT(creator_type(c,1,keys[0],&type)==0&&type==99);WANT(creator_error(c)!=NULL);goto done;}
  WANT(creator_created(c,1,1,1,node,sequence+1,0)==1);WANT(creator_exit(c,1,1,7,i+1,cbid,sequence+2,1,0)==1);
 }
 for(unsigned i=0;i<count;i++){
  uint64_t node=collide?keys[i]:UINT64_C(0x10000000000)+i;WANT(creator_validate_query(c,1,node,3u*(uint64_t)count+1u+i,0,i%2?1u:0u)==1);
 }
 WANT(creator_finish(c,1)==1);WANT(creator_frame_count(c)==count&&creator_binding_count(c)==count);
 for(unsigned i=0;i<count;i++){
  uint64_t node=collide?keys[i]:UINT64_C(0x10000000000)+i;uint32_t type=99;WANT(creator_type(c,1,node,&type)==1&&type==(i%2?1u:0u));const CreatorFrame*f=creator_find(c,1,node);WANT(f&&f->node_id==node&&f->query_checks==1&&f->closed==1&&f->raw_callback_type==0);
 }
 WANT(creator_memory(c)<64u*1024u*1024u);WANT(creator_probes(c)<(collide?20000u:40u*(uint64_t)count));
done:
 if(c)printf("{\"frames\":%u,\"probes\":%llu,\"memory_bytes\":%zu}\n",creator_frame_count(c),(unsigned long long)creator_probes(c),creator_memory(c));
 numeric_clear(&probe);creator_destroy(c);return good;
}
static int scenario(const char*name){
 int good=1;CreatorProvenance*c=creator_create((CreatorLimits){16,4});WANT(c!=NULL);
 if(!strcmp(name,"positive")){
  WANT(full(c,1,10,307,101,10,1));WANT(full(c,1,11,281,102,20,1));WANT(full(c,1,12,307,103,30,1));
  WANT(creator_finish(c,1)==1&&creator_frame_count(c)==3&&creator_binding_count(c)==3);
  for(unsigned i=0;i<3;i++){const CreatorFrame*f=creator_binding_at(c,i);uint32_t type=9;WANT(f==creator_frame_at(c,i)&&f->raw_callback_type==0&&f->closed==1&&f->status==0&&f->query_checks==1);WANT(creator_type(c,1,101+i,&type)==1&&type==(i==1?1u:0u));}
  WANT(creator_find(c,1,102)->derived_type==1);WANT(!creator_binding_at(c,3)&&!creator_frame_at(c,3));
 }else if(!strcmp(name,"interleaved_threads")){
  WANT(creator_enter(c,1,1,7,10,307,1,1)==1);WANT(creator_enter(c,2,1,8,11,281,2,1)==1);
  WANT(creator_created(c,2,1,1,102,4,0)==1);WANT(creator_created(c,1,1,1,101,3,0)==1);
  WANT(creator_exit(c,1,1,7,10,307,5,1,0)==1);WANT(creator_exit(c,2,1,8,11,281,6,1,0)==1);
  WANT(creator_validate_query(c,1,101,8,0,0)==1);WANT(creator_validate_query(c,1,102,9,0,1)==1);WANT(creator_finish(c,1)==1);
 }else if(!strcmp(name,"unassigned_extras")){
  WANT(creator_enter(c,1,1,0,10,514,1,0)==2);WANT(creator_created(c,1,1,2,900,2,0)==2);WANT(creator_exit(c,1,1,0,10,514,3,0,0)==2);
  WANT(creator_validate_query(c,2,900,4,0,0)==2);uint32_t type=99;WANT(creator_type(c,2,900,&type)==2&&type==99);WANT(!creator_find(c,2,900));WANT(creator_finish(c,1)==1&&creator_binding_count(c)==0);
 }else if(!strcmp(name,"ordinary_kernel")){
  WANT(creator_enter(c,1,1,7,10,307,1,0)==2);WANT(creator_created(c,1,1,1,101,2,0)==2);WANT(creator_exit(c,1,1,7,10,307,3,0,0)==2);WANT(creator_finish(c,1)==1&&creator_frame_count(c)==0);
 }else if(!strcmp(name,"multiple_queries")){
  WANT(full(c,1,10,281,101,1,1));for(unsigned i=0;i<4;i++)WANT(creator_validate_query(c,1,101,10+i,0,1)==1);WANT(creator_finish(c,1)==1&&creator_find(c,1,101)->query_checks==5);
 }else if(!strcmp(name,"historical_closed_binding")){
  WANT(full(c,1,10,281,101,1,0));WANT(creator_finish(c,0)==1);uint32_t type=99;WANT(creator_type(c,1,101,&type)==1&&type==1);WANT(creator_find(c,1,101)->query_checks==0);
 }else if(!strcmp(name,"unsupported_captured")){
  WANT(creator_enter(c,1,1,7,10,999,1,1)==2);WANT(creator_created(c,1,1,1,101,2,0)==2);WANT(creator_exit(c,1,1,7,10,999,3,1,0)==2);WANT(creator_finish(c,1)==1&&creator_frame_count(c)==0);
 }else if(!strcmp(name,"invalid_limits")){
  WANT(!creator_create((CreatorLimits){0,1}));WANT(!creator_create((CreatorLimits){65537,1}));WANT(!creator_create((CreatorLimits){1,0}));WANT(!creator_create((CreatorLimits){1,257}));
 }else if(!strcmp(name,"frame_quota")||!strcmp(name,"thread_quota")){
  creator_destroy(c);c=creator_create((CreatorLimits){!strcmp(name,"frame_quota")?1u:4u,1});WANT(c&&full(c,1,10,307,101,1,0));WANT(creator_enter(c,!strcmp(name,"frame_quota")?1u:2u,1,7,11,307,10,1)==0);
 }else if(!strcmp(name,"zero_thread")||!strcmp(name,"zero_context")||!strcmp(name,"zero_correlation")||!strcmp(name,"zero_enter_sequence")||!strcmp(name,"bad_capture_boolean")){
  WANT(creator_enter(c,!strcmp(name,"zero_thread")?0u:1u,!strcmp(name,"zero_context")?0u:1u,7,!strcmp(name,"zero_correlation")?0u:10u,307,!strcmp(name,"zero_enter_sequence")?0u:1u,!strcmp(name,"bad_capture_boolean")?2:1)==0);
 }else if(!strcmp(name,"exit_without_enter")){
  WANT(creator_exit(c,1,1,7,10,307,1,1,0)==0);
 }else if(!strcmp(name,"correlation_reused")||!strcmp(name,"sequence_reused")){
  WANT(full(c,1,10,307,101,1,0));WANT(creator_enter(c,1,1,7,!strcmp(name,"correlation_reused")?10u:11u,307,!strcmp(name,"sequence_reused")?3u:10u,1)==0);
 }else if(!strcmp(name,"duplicate_node")||!strcmp(name,"node_id_other_graph")){
  WANT(full(c,1,10,307,101,1,0));WANT(creator_enter(c,1,1,7,11,281,10,1)==1);WANT(creator_created(c,1,1,!strcmp(name,"duplicate_node")?1u:2u,101,11,0)==0);
 }else if(!strcmp(name,"late_after_finish")||!strcmp(name,"double_finish")){
  WANT(full(c,1,10,307,101,1,0));WANT(creator_finish(c,0)==1);WANT((!strcmp(name,"double_finish")?creator_finish(c,0):creator_enter(c,1,1,7,11,307,10,1))==0);uint32_t type=99;WANT(creator_type(c,1,101,&type)==0&&type==99);
 }else if(!strcmp(name,"query_required")||!strcmp(name,"extra_query_cannot_validate_source")){
  WANT(full(c,1,10,281,101,1,0));if(!strcmp(name,"extra_query_cannot_validate_source"))WANT(creator_validate_query(c,2,999,4,0,1)==2);WANT(creator_finish(c,1)==0);
 }else if(!strcmp(name,"query_mismatch")||!strcmp(name,"query_failure")||!strcmp(name,"query_early_sequence")||!strcmp(name,"query_reuse")){
  WANT(full(c,1,10,281,101,1,0));if(!strcmp(name,"query_reuse"))WANT(creator_validate_query(c,1,101,4,0,1)==1);
  WANT(creator_validate_query(c,1,101,!strcmp(name,"query_early_sequence")?3u:4u,!strcmp(name,"query_failure")?999:0,!strcmp(name,"query_mismatch")?0u:1u)==0);
 }else{
  WANT(creator_enter(c,1,1,7,10,307,1,1)==1);
  if(!strcmp(name,"unclosed")){WANT(creator_finish(c,0)==0);}
  else if(!strcmp(name,"nested_supported")||!strcmp(name,"nested_unsupported")||!strcmp(name,"nested_noncaptured")){WANT(creator_enter(c,1,1,7,11,!strcmp(name,"nested_unsupported")?509u:281u,2,!strcmp(name,"nested_noncaptured")?0:1)==0);}
  else if(!strcmp(name,"missing_node")||!strcmp(name,"failed_without_node")){WANT(creator_exit(c,1,1,7,10,307,3,1,!strcmp(name,"failed_without_node")?999:0)==0);WANT(creator_frame_at(c,0)->closed==1);}
  else if(!strcmp(name,"wrong_created_context")||!strcmp(name,"zero_graph")||!strcmp(name,"zero_node")||!strcmp(name,"early_created_sequence")){WANT(creator_created(c,1,!strcmp(name,"wrong_created_context")?2u:1u,!strcmp(name,"zero_graph")?0u:1u,!strcmp(name,"zero_node")?0u:101u,!strcmp(name,"early_created_sequence")?1u:2u,0)==0);}
  else if(!strcmp(name,"other_thread_cannot_bind")){WANT(creator_created(c,2,1,1,101,2,0)==2);WANT(creator_exit(c,1,1,7,10,307,3,1,0)==0);}
  else{
   WANT(creator_created(c,1,1,1,101,2,0)==1);
   if(!strcmp(name,"ambiguous_created"))WANT(creator_created(c,1,1,1,102,3,0)==0);
   else if(!strcmp(name,"query_before_close"))WANT(creator_validate_query(c,1,101,3,0,0)==0);
   else{
    WANT(creator_exit(c,1,!strcmp(name,"wrong_exit_context")?2u:1u,!strcmp(name,"wrong_exit_stream")?8u:7u,!strcmp(name,"wrong_exit_correlation")?11u:10u,!strcmp(name,"wrong_exit_cbid")?281u:307u,!strcmp(name,"early_exit_sequence")?2u:3u,!strcmp(name,"exit_capture_false")?0:1,!strcmp(name,"failed_api")?999:0)==0);
   }
  }
 }
done:
 creator_destroy(c);return good;
}
int main(int argc,char**argv){
 if(argc!=2)return 64;
 int passed=!strcmp(argv[1],"volume65536")?volume(65536,0):!strcmp(argv[1],"collisions128")?volume(128,1):!strcmp(argv[1],"collisions129")?volume(129,1):scenario(argv[1]);
 printf("{\"passed\":%s,\"cuda_calls\":0,\"native_qualification\":false}\n",passed?"true":"false");return passed?0:1;
}
