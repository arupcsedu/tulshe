#include "source_authority.c"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do{if(!(x)){fprintf(stderr,"source-test-failed:%u\n",(unsigned)__LINE__);return 1;}}while(0)
static int frame(CreatorProvenance*c,uint32_t correlation,uint32_t graph,uint64_t node,uint64_t enter,uint32_t cbid){
 return creator_enter(c,1,1,7,correlation,cbid,enter,1)==CREATOR_OK&&creator_created(c,1,1,graph,node,enter+1,0)==CREATOR_OK&&creator_exit(c,1,1,7,correlation,cbid,enter+2,1,0)==CREATOR_OK;
}
static CreatorProvenance*standard(void){
 CreatorProvenance*c=creator_create((CreatorLimits){8,1});if(!c)return NULL;
 for(unsigned i=0;i<3;i++)if(!frame(c,i+1,1,100+i,4*i+1,i==1?281:307)){creator_destroy(c);return NULL;}
 if(!creator_finish(c,0)){creator_destroy(c);return NULL;}return c;
}
static CreatorProvenance*empty(void){CreatorProvenance*c=creator_create((CreatorLimits){1,1});if(c&&!creator_finish(c,0)){creator_destroy(c);return NULL;}return c;}
static ResourceNode original(unsigned i){return(ResourceNode){.graph=1,.type=0,.node=100+i,.created_sequence=4*i+2};}
static ResourceNode clone(unsigned i){return(ResourceNode){.graph=2,.type=0,.node=300+i,.original_graph=1,.original_node=100+i,.created_sequence=20+2*i,.cloned_sequence=21+2*i};}
static int originals(SourceAuthority*s){for(unsigned i=0;i<3;i++){ResourceNode n=original(i);if(!source_add(s,&n))return 0;}return 1;}
static int positive(const char*name){
 CreatorProvenance*c=standard();CHECK(c);SourceAuthority*s=source_create((SourceLimits){16,32},c);CHECK(s);CHECK(source_register_graph(s,1,50));
 if(!strcmp(name,"earliest_instantiation")){CHECK(source_register_graph(s,1,100));CHECK(source_register_graph(s,1,40));}
 CHECK(originals(s));
 if(!strcmp(name,"extras")||!strcmp(name,"unknown_clone")){
  ResourceNode extra={.graph=9,.type=0xffffffffu,.node=999,.created_sequence=30};CHECK(source_add(s,&extra));
 }
 if(!strcmp(name,"unknown_clone")){
  ResourceNode n={.graph=8,.type=0,.original_graph=7,.node=998,.original_node=997,.created_sequence=40,.cloned_sequence=41};CHECK(source_add(s,&n));
 }else for(unsigned i=0;i<3;i++){ResourceNode n=clone(i);CHECK(source_add(s,&n));}
 CHECK(!source_find(s,1,100)&&!source_graph(s,1));CHECK(source_finish(s));CHECK(!source_error(s));
 const SourceGraphInfo*g=source_graph(s,1);CHECK(g&&g->source_nodes==3&&g->kernel_nodes==2&&g->memcpy_nodes==1);CHECK(g->first_instantiation_sequence==(!strcmp(name,"earliest_instantiation")?40u:50u));
 for(unsigned i=0;i<3;i++){const SourceNodeInfo*n=source_find(s,1,100+i);CHECK(n&&n->admitted&&n->node_type==(i==1?1:0)&&n->source_graph_id==1&&n->source_node_id==100+i);}
 if(strcmp(name,"unknown_clone"))for(unsigned i=0;i<3;i++){const SourceNodeInfo*n=source_find(s,2,300+i);CHECK(n&&n->admitted&&n->node_type==(i==1?1:0)&&n->source_graph_id==1&&n->source_node_id==100+i);}
 if(!strcmp(name,"extras")||!strcmp(name,"unknown_clone")){const SourceNodeInfo*n=source_find(s,9,999);CHECK(n&&!n->admitted&&n->node_type==-1&&!n->source_graph_id&&!n->source_node_id);}
 if(!strcmp(name,"unknown_clone")){const SourceNodeInfo*n=source_find(s,8,998);CHECK(n&&!n->admitted&&n->node_type==-1&&!n->source_graph_id&&!n->source_node_id);}
 CHECK(!source_find(s,9,123)&&!source_graph(s,123));source_destroy(s);creator_destroy(c);return 0;
}
static int refusal(const char*name){
 CreatorProvenance*c=standard();CHECK(c);SourceAuthority*s=source_create((SourceLimits){16,32},c);CHECK(s);CHECK(source_register_graph(s,1,50));int refused=0;ResourceNode n=original(0);
 CreatorFrame*f=(CreatorFrame*)creator_find(c,1,100);
 if(!strcmp(name,"creator_unclosed"))f->closed=0;
 else if(!strcmp(name,"creator_failed"))f->status=4;
 else if(!strcmp(name,"creator_type_unknown"))f->derived_type=2;
 else if(!strcmp(name,"creator_wrong_api"))f->cbid=999;
 else if(!strcmp(name,"creator_not_captured"))f->capture_active=0;
 else if(!strcmp(name,"creator_zero_thread"))f->thread_id=0;
 else if(!strcmp(name,"creator_zero_context"))f->context_id=0;
 else if(!strcmp(name,"creator_zero_correlation"))f->correlation_id=0;
 else if(!strcmp(name,"creator_wrong_created"))f->created_sequence++;
 else if(!strcmp(name,"creator_wrong_graph"))f->graph_id=2;
 else if(!strcmp(name,"creator_wrong_node"))f->node_id=99;
 else if(!strcmp(name,"creator_enter_after_created"))f->enter_sequence=f->created_sequence;
 else if(!strcmp(name,"creator_exit_before_created"))f->exit_sequence=f->created_sequence;
 else if(!strcmp(name,"creator_exit_after_instantiate"))f->exit_sequence=50;
 else if(!strcmp(name,"created_after_instantiate")){CHECK(source_register_graph(s,1,2));}
 else if(!strcmp(name,"source_unassigned"))n.node=999;
 else if(!strcmp(name,"zero_graph"))n.graph=0;
 else if(!strcmp(name,"zero_node"))n.node=0;
 else if(!strcmp(name,"zero_created"))n.created_sequence=0;
 else if(!strcmp(name,"original_has_clone_fields"))n.cloned_sequence=1;
 else if(!strcmp(name,"original_has_original_graph"))n.original_graph=9;
 else if(!strcmp(name,"register_zero_graph"))refused=!source_register_graph(s,0,50);
 else if(!strcmp(name,"register_zero_sequence"))refused=!source_register_graph(s,9,0);
 else if(!strcmp(name,"null_node"))refused=!source_add(s,NULL);
 else if(!strcmp(name,"creator_sticky_error")){CHECK(creator_enter(c,1,1,1,100,307,1000,1)==CREATOR_FAILED);refused=!source_add(s,&n);}
 else if(!strcmp(name,"source_empty_graph"))refused=!source_finish(s);
 else if(!strcmp(name,"graph_quota")){source_destroy(s);s=source_create((SourceLimits){1,32},c);CHECK(s);CHECK(source_register_graph(s,1,50));refused=!source_register_graph(s,2,50);}
 else if(!strcmp(name,"node_quota")){source_destroy(s);s=source_create((SourceLimits){16,1},c);CHECK(s);CHECK(source_register_graph(s,1,50));CHECK(source_add(s,&n));n=original(1);refused=!source_add(s,&n);}
 else if(!strcmp(name,"node_duplicate")){CHECK(source_add(s,&n));refused=!source_add(s,&n);}
 else if(!strcmp(name,"node_id_other_graph")){CHECK(source_add(s,&n));n.graph=9;refused=!source_add(s,&n);}
 else if(!strcmp(name,"register_after_resource")){CHECK(source_add(s,&n));refused=!source_register_graph(s,2,50);}
 else if(!strcmp(name,"original_after_clone")){CHECK(originals(s));n=clone(0);CHECK(source_add(s,&n));n=(ResourceNode){.graph=9,.node=999,.created_sequence=40};refused=!source_add(s,&n);}
 else if(!strcmp(name,"same_graph_clone")){CHECK(originals(s));n=clone(0);n.graph=1;refused=!source_add(s,&n);}
 else if(!strcmp(name,"clone_early_refinement")){CHECK(originals(s));n=clone(0);n.cloned_sequence=n.created_sequence;refused=!source_add(s,&n);}
 else if(!strcmp(name,"clone_zero_original_graph")){CHECK(originals(s));n=clone(0);n.original_graph=0;refused=!source_add(s,&n);}
 else if(!strcmp(name,"clone_before_original_creation")){CHECK(originals(s));n=clone(0);n.created_sequence=1;refused=!source_add(s,&n);}
 else if(!strcmp(name,"clone_chain")){CHECK(originals(s));n=clone(0);CHECK(source_add(s,&n));n=(ResourceNode){.graph=3,.node=400,.original_graph=2,.original_node=300,.created_sequence=30,.cloned_sequence=31};refused=!source_add(s,&n);}
 else if(!strcmp(name,"clone_in_registered_source")){CHECK(source_register_graph(s,2,50));CHECK(originals(s));n=clone(0);refused=!source_add(s,&n);}
 else if(!strcmp(name,"finish_twice")||!strcmp(name,"mutate_after_finish")||!strcmp(name,"creator_error_after_finish")){
  CHECK(originals(s));CHECK(source_finish(s));CHECK(source_find(s,1,100));
  if(!strcmp(name,"finish_twice"))refused=!source_finish(s);
  else if(!strcmp(name,"mutate_after_finish"))refused=!source_add(s,&n);
  else{CHECK(creator_enter(c,1,1,1,100,307,1000,1)==CREATOR_FAILED);refused=source_error(s)!=NULL;}
 }
 if(!refused&&!source_error(s))refused=!source_add(s,&n);
 CHECK(refused&&source_error(s));CHECK(!source_find(s,1,100)&&!source_graph(s,1));source_destroy(s);creator_destroy(c);return 0;
}
/* Discover collisions by invoking the actual production numeric_slot helper,
 * retaining no copied hash oracle. Discovery's map is separate from the SUT. */
static unsigned collision_keys(uint64_t*out,unsigned wanted,int graphs){
 NumericMap map={0};if(!numeric_init(&map,256))return 0;unsigned count=0;
 for(uint64_t candidate=1;count<wanted&&candidate<1000000;candidate++){
  NumericEntry*e=numeric_slot(&map,graphs?candidate:99,graphs?0:candidate,1);if(!e)break;
  uint32_t bucket=(uint32_t)(e-map.rows);memset(e,0,sizeof(*e));map.count=0;
  if(bucket==0)out[count++]=candidate;
 }
 numeric_clear(&map);return count;
}
static int collisions(const char*name){
 int graphs=strstr(name,"graphs")!=NULL,denied=strstr(name,"129")!=NULL;uint64_t keys[129];CHECK(collision_keys(keys,129,graphs)==129);
 CreatorProvenance*c=creator_create((CreatorLimits){128,1});CHECK(c);
 if(graphs)for(unsigned i=0;i<128;i++)CHECK(frame(c,i+1,(uint32_t)keys[i],i+1,4*i+1,307));
 CHECK(creator_finish(c,0));SourceAuthority*s=source_create((SourceLimits){256,256},c);CHECK(s);
 for(unsigned i=0;i<128;i++){
  if(graphs)CHECK(source_register_graph(s,(uint32_t)keys[i],1000000));
  else{ResourceNode n={.graph=99,.node=keys[i],.created_sequence=i+1};CHECK(source_add(s,&n));}
 }
 if(denied){
  int okay;if(graphs)okay=source_register_graph(s,(uint32_t)keys[128],1000000);else{ResourceNode n={.graph=99,.node=keys[128],.created_sequence=129};okay=source_add(s,&n);}
  CHECK(!okay&&source_error(s));CHECK(!source_find(s,99,keys[0])&&!source_graph(s,(uint32_t)keys[0]));
 }else{
  if(graphs)for(unsigned i=0;i<128;i++){ResourceNode n={.graph=(uint32_t)keys[i],.node=i+1,.created_sequence=4*i+2};CHECK(source_add(s,&n));}
  CHECK(source_finish(s));
  for(unsigned i=0;i<128;i++){if(graphs){const SourceGraphInfo*g=source_graph(s,(uint32_t)keys[i]);CHECK(g&&g->kernel_nodes==1&&g->source_nodes==1);}else{const SourceNodeInfo*n=source_find(s,99,keys[i]);CHECK(n&&!n->admitted&&n->node_type==-1);}}
 }
 source_destroy(s);creator_destroy(c);return 0;
}
static int volume(void){
 const unsigned number=65536;CreatorProvenance*c=creator_create((CreatorLimits){number,1});CHECK(c);
 for(unsigned i=0;i<number;i++)CHECK(frame(c,i+1,i/8+1,i+1,4*(uint64_t)i+1,i%8==1?281:307));
 CHECK(creator_finish(c,0));SourceAuthority*s=source_create((SourceLimits){8192,number},c);CHECK(s);
 for(unsigned g=1;g<=8192;g++)CHECK(source_register_graph(s,g,1000000));
 for(unsigned i=0;i<number;i++){ResourceNode n={.graph=i/8+1,.node=i+1,.type=0xffffffffu,.created_sequence=4*(uint64_t)i+2};CHECK(source_add(s,&n));}
 CHECK(source_finish(s));CHECK(source_node_count(s)==65536&&source_graph_count(s)==8192);
 for(unsigned g=1;g<=8192;g++){const SourceGraphInfo*x=source_graph(s,g);CHECK(x&&x->kernel_nodes==7&&x->memcpy_nodes==1&&x->source_nodes==8);}
 for(unsigned i=0;i<number;i++){const SourceNodeInfo*x=source_find(s,i/8+1,i+1);CHECK(x&&x->admitted&&x->node_type==(i%8==1?1:0));}
 CHECK(source_memory(s)<64*1024*1024&&source_probes(s)<40*(uint64_t)number);
 printf("{\"nodes\":%u,\"graphs\":8192,\"memory_bytes\":%zu,\"probes\":%"PRIu64"}\n",number,source_memory(s),source_probes(s));source_destroy(s);creator_destroy(c);return 0;
}
int main(int argc,char**argv){
 CHECK(argc==2);const char*name=argv[1];int status=0;
 if(!strcmp(name,"positive")||!strcmp(name,"extras")||!strcmp(name,"unknown_clone")||!strcmp(name,"earliest_instantiation"))status=positive(name);
 else if(!strncmp(name,"collisions",10))status=collisions(name);
 else if(!strcmp(name,"volume65536"))status=volume();
 else if(!strcmp(name,"empty_authority")){CreatorProvenance*c=empty();CHECK(c);SourceAuthority*s=source_create((SourceLimits){1,1},c);CHECK(s&&source_finish(s));CHECK(!source_find(s,1,1)&&!source_graph(s,1));source_destroy(s);creator_destroy(c);}
 else if(!strcmp(name,"copy_only_source")){CreatorProvenance*c=creator_create((CreatorLimits){1,1});CHECK(c&&frame(c,1,1,100,1,281)&&creator_finish(c,0));SourceAuthority*s=source_create((SourceLimits){1,1},c);CHECK(s&&source_register_graph(s,1,50));ResourceNode n=original(0);CHECK(source_add(s,&n));CHECK(!source_finish(s)&&!source_graph(s,1));source_destroy(s);creator_destroy(c);}
 else if(!strcmp(name,"invalid_limits")){CreatorProvenance*c=empty();CHECK(c);CHECK(!source_create((SourceLimits){0,1},c)&&!source_create((SourceLimits){8193,1},c)&&!source_create((SourceLimits){1,0},c)&&!source_create((SourceLimits){1,65537},c)&&!source_create((SourceLimits){1,1},NULL));creator_destroy(c);}
 else status=refusal(name);
 if(!status)puts("{\"passed\":true,\"cuda_calls\":0,\"model_request_qualified\":false}");
 return status;
}
