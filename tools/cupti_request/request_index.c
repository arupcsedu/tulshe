#include "request_index.h"
#include <limits.h>
#include <stdlib.h>

#define MAX_COUNT 524288u
#define MAX_NODES 65536u
#define MAX_GRAPHS 8192u
#define MAX_PROBES 128u
typedef struct {uint64_t a,b;uint32_t value;unsigned char used,tag;} Entry;
typedef struct {Entry *entries;uint32_t capacity,count;} Table;
typedef struct {uint32_t context,stream,graph,expected,observed,aliases,alias_domains;int captured;} Launch;
typedef struct {uint32_t graph,original_graph;uint64_t node,original_node;int kernel;} Node;
typedef struct {uint64_t start,end;} Interval;
typedef struct {uint32_t context,launch,graph;uint64_t node,grid;} Execution;
struct RequestIndex {
 IndexLimits limits;Table alias,node,graph,executed,grid;
 Launch *launches;Node *nodes;Interval *intervals;Execution *executions;
 uint32_t launch_count,node_count,event_count;uint64_t probes;size_t memory;const char *error;int finished;
};
static int fail(RequestIndex *i,const char *code){if(i&&!i->error)i->error=code;return 0;}
static uint64_t mix(uint64_t x){x^=x>>30;x*=UINT64_C(0xbf58476d1ce4e5b9);x^=x>>27;x*=UINT64_C(0x94d049bb133111eb);return x^(x>>31);}
static int table_init(RequestIndex *i,Table *t,uint32_t maximum){uint32_t n=4;while(n<maximum*2u)n*=2;t->entries=calloc(n,sizeof(Entry));if(!t->entries)return 0;t->capacity=n;i->memory+=(size_t)n*sizeof(Entry);return 1;}
static Entry *slot(RequestIndex *i,Table *t,uint64_t a,uint64_t b,int insert){
 uint32_t start=(uint32_t)mix(a^mix(b+UINT64_C(0x9e3779b97f4a7c15)))&(t->capacity-1u);
 for(uint32_t step=0;step<MAX_PROBES&&step<t->capacity;step++){
  i->probes++;Entry *e=&t->entries[(start+step)&(t->capacity-1u)];
  if(!e->used){if(!insert)return NULL;if(t->count>=t->capacity/2u){fail(i,"INDEX_CAPACITY");return NULL;}e->used=1;e->a=a;e->b=b;t->count++;return e;}
  if(e->a==a&&e->b==b)return e;
 }
 fail(i,"INDEX_PROBE_LIMIT");return NULL;
}
static Entry *execution_slot(RequestIndex *i,const Execution *key,int insert){
 Table*t=&i->grid;uint64_t h=mix(((uint64_t)key->context<<32)|key->launch)^mix(key->graph)^mix(key->node)^mix(key->grid);
 uint32_t start=(uint32_t)mix(h)&(t->capacity-1u);
 for(uint32_t step=0;step<MAX_PROBES&&step<t->capacity;step++){
  i->probes++;Entry*e=&t->entries[(start+step)&(t->capacity-1u)];
  if(!e->used){if(!insert)return NULL;if(t->count>=t->capacity/2u){fail(i,"INDEX_CAPACITY");return NULL;}e->used=1;e->value=i->event_count;i->executions[i->event_count]=*key;t->count++;return e;}
  Execution*x=&i->executions[e->value];
  if(x->context==key->context&&x->launch==key->launch&&x->graph==key->graph&&x->node==key->node&&x->grid==key->grid)return e;
 }
 fail(i,"INDEX_PROBE_LIMIT");return NULL;
}
RequestIndex *index_create(IndexLimits l){
 if(!l.launches||l.launches>MAX_COUNT||!l.nodes||l.nodes>MAX_NODES||!l.events||l.events>MAX_COUNT||!l.graphs||l.graphs>MAX_GRAPHS)return NULL;
 RequestIndex *i=calloc(1,sizeof(*i));if(!i)return NULL;i->limits=l;i->memory=sizeof(*i);
 i->launches=calloc(l.launches,sizeof(Launch));i->nodes=calloc(l.nodes,sizeof(Node));i->intervals=calloc(l.events,sizeof(Interval));i->executions=calloc(l.events,sizeof(Execution));
 if(!i->launches||!i->nodes||!i->intervals||!i->executions||!table_init(i,&i->alias,l.launches*2u)||!table_init(i,&i->node,l.nodes)||
    !table_init(i,&i->graph,l.graphs)||!table_init(i,&i->executed,l.events)||!table_init(i,&i->grid,l.events)){index_destroy(i);return NULL;}
 i->memory+=(size_t)l.launches*sizeof(Launch)+(size_t)l.nodes*sizeof(Node)+(size_t)l.events*(sizeof(Interval)+sizeof(Execution));return i;
}
void index_destroy(RequestIndex *i){if(!i)return;free(i->alias.entries);free(i->node.entries);free(i->graph.entries);free(i->executed.entries);free(i->grid.entries);free(i->launches);free(i->nodes);free(i->intervals);free(i->executions);free(i);}
int index_node(RequestIndex *i,uint32_t graph,uint64_t node,uint32_t original_graph,uint64_t original_node,int kernel){
 if(!i||i->error)return 0;
 if(i->finished)return fail(i,"LATE_NODE");
 if(!graph||!node||(kernel!=0&&kernel!=1)||(!original_graph)!=(!original_node))return fail(i,"INVALID_NODE");
 if(original_node&&original_graph==graph)return fail(i,"SAME_GRAPH_CLONE");
 if(i->node_count==i->limits.nodes)return fail(i,"NODE_LIMIT");
 if(slot(i,&i->node,graph,node,0))return fail(i,"DUPLICATE_NODE");
 if(i->error)return 0;
 Entry*g=slot(i,&i->graph,graph,0,0);
 if(!g){if(i->graph.count==i->limits.graphs)return fail(i,"GRAPH_LIMIT");g=slot(i,&i->graph,graph,0,1);if(!g)return 0;}
 if(original_node)g->tag|=2u;
 else{if(g->tag&1u)return fail(i,"GRAPH_MUTATED_AFTER_LAUNCH");g->tag|=4u;}
 if(original_node){Entry *e=slot(i,&i->node,original_graph,original_node,0);if(!e)return fail(i,"MISSING_ORIGINAL_NODE");Node *n=&i->nodes[e->value];if(n->original_node||n->kernel!=kernel)return fail(i,"UNSUPPORTED_CLONE_CHAIN");}
 Entry *entry=slot(i,&i->node,graph,node,1);if(!entry)return 0;entry->value=i->node_count;
 i->nodes[i->node_count++]=(Node){graph,original_graph,node,original_node,kernel};
 if(!original_node&&kernel)g->value++;
 return 1;
}
uint32_t index_launch(RequestIndex *i,uint32_t context,uint32_t stream,uint32_t graph,int captured){
 if(!i||i->error)return INDEX_FAILURE;
 if(i->finished){fail(i,"LATE_LAUNCH");return INDEX_FAILURE;}
 if(!context||(captured!=0&&captured!=1)||(captured&&graph)){fail(i,"INVALID_LAUNCH");return INDEX_FAILURE;}
 if(i->launch_count==i->limits.launches){fail(i,"LAUNCH_LIMIT");return INDEX_FAILURE;}
 uint32_t expected=captured?0:1;
 if(graph){Entry *g=slot(i,&i->graph,graph,0,0);if(!g||!g->value||!(g->tag&4u)||(g->tag&2u)){fail(i,"UNKNOWN_GRAPH");return INDEX_FAILURE;}expected=g->value;g->tag|=1u;}
 uint32_t id=i->launch_count++;i->launches[id]=(Launch){context,stream,graph,expected,0,0,0,captured};return id;
}
int index_alias(RequestIndex *i,uint32_t launch,uint32_t context,uint32_t correlation,unsigned domain){
 if(!i||i->error)return 0;
 if(i->finished)return fail(i,"LATE_ALIAS");
 if(launch>=i->launch_count||context!=i->launches[launch].context||!correlation||(domain!=1&&domain!=2))return fail(i,"INVALID_ALIAS");
 Launch *l=&i->launches[launch];if(l->aliases==2)return fail(i,"ALIAS_LIMIT");if(l->alias_domains&domain)return fail(i,"DUPLICATE_ALIAS_DOMAIN");
 Entry *e=slot(i,&i->alias,context,correlation,1);if(!e)return 0;
 if(e->tag&&(e->value!=launch||(e->tag&domain)))return fail(i,"AMBIGUOUS_OR_DUPLICATE_ALIAS");
 e->tag|=(unsigned char)domain;e->value=launch;l->aliases++;l->alias_domains|=domain;return 1;
}
int index_kernel(RequestIndex *i,const IndexedKernel *k){
 if(!i||i->error)return 0;
 if(i->finished)return fail(i,"LATE_KERNEL");
 if(!k||!k->start||k->end<=k->start||!k->context||!k->correlation||!k->grid||k->device)return fail(i,"INVALID_KERNEL");
 if(i->event_count==i->limits.events)return fail(i,"EVENT_LIMIT");
 Entry *alias=slot(i,&i->alias,k->context,k->correlation,0);if(!alias)return fail(i,"UNMATCHED_KERNEL");Launch *l=&i->launches[alias->value];
 if(l->captured)return fail(i,"KERNEL_FOR_CAPTURED_API");
 Execution key={k->context,alias->value,k->graph,k->node,k->grid};
 if(execution_slot(i,&key,0))return fail(i,"DUPLICATE_EXECUTION");
 if(i->error)return 0;
 if(!execution_slot(i,&key,1))return 0;
 if(l->graph){
  Entry *entry=slot(i,&i->node,k->graph,k->node,0);if(!entry)return fail(i,"UNKNOWN_GRAPH_NODE");Node *n=&i->nodes[entry->value];
  if(!n->kernel)return fail(i,"NONKERNEL_NODE");
  uint32_t graph=n->original_node?n->original_graph:n->graph;uint64_t node=n->original_node?n->original_node:n->node;
  if(graph!=l->graph)return fail(i,"WRONG_GRAPH");
  if(slot(i,&i->executed,(uint64_t)alias->value+1u,node,0))return fail(i,"DUPLICATE_REPLAY_NODE");
  if(i->error)return 0;
  if(!slot(i,&i->executed,(uint64_t)alias->value+1u,node,1))return 0;
 }else if(k->graph||k->node||l->stream!=k->stream)return fail(i,"PLAIN_KERNEL_IDENTITY");
 if(l->observed==l->expected)return fail(i,"EXTRA_EXECUTION");
 l->observed++;
 i->intervals[i->event_count++]=(Interval){k->start,k->end};return 1;
}
static int compare_interval(const void *a,const void *b){const Interval*x=a,*y=b;return x->start<y->start?-1:x->start>y->start?1:0;}
int index_finish(RequestIndex *i,uint64_t first,uint64_t final,uint64_t *union_ns){
 if(union_ns)*union_ns=0;
 if(!i||!union_ns||i->error)return 0;
 if(i->finished)return fail(i,"DUPLICATE_FINALIZE");
 i->finished=1;
 if(!first||final<first||!i->event_count)return fail(i,"INVALID_CAPTURE_WINDOW");
 for(uint32_t n=0;n<i->launch_count;n++){Launch*l=&i->launches[n];if(!l->aliases||l->observed!=l->expected)return fail(i,"MISSING_EXECUTION_OR_ALIAS");}
 qsort(i->intervals,i->event_count,sizeof(Interval),compare_interval);
 uint64_t left=0,right=0,total=0;
 for(uint32_t n=0;n<i->event_count;n++){
  Interval*x=&i->intervals[n];if(x->start<first||x->end>final)return fail(i,"KERNEL_OUTSIDE_WINDOW");
  if(!n){left=x->start;right=x->end;}else if(x->start<=right){if(x->end>right)right=x->end;}
  else{if(UINT64_MAX-total<right-left)return fail(i,"UNION_OVERFLOW");total+=right-left;left=x->start;right=x->end;}
 }
 if(UINT64_MAX-total<right-left)return fail(i,"UNION_OVERFLOW");
 *union_ns=total+right-left;return 1;
}
const char *index_error(const RequestIndex *i){return i?i->error:"ALLOCATION_OR_LIMIT_FAILURE";}
size_t index_memory(const RequestIndex *i){return i?i->memory:0;}
uint64_t index_probes(const RequestIndex *i){return i?i->probes:0;}
