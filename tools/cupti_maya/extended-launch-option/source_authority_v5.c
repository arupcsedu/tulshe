/* Additive captured652 and captured216 source authority. Collector closes the exact zero-attribute
 * launch and the independent verifier requires separately pinned native calibration.
 * Original graph/source/clone/order checks below remain unchanged. */
#include "source_authority.h"
#include "numeric_map.h"
#include <stdlib.h>

struct SourceAuthority{
 SourceLimits limits;const CreatorProvenance*creators;
 SourceGraphInfo*graphs;SourceNodeInfo*nodes;
 NumericMap by_graph,by_node,by_node_id;
 uint32_t graph_count,node_count;int ingestion,clone_phase,finished;const char*error;
};
static int reject(SourceAuthority*s,const char*code){if(s&&!s->error)s->error=code;return 0;}
static int healthy(const SourceAuthority*s){return s&&!s->error&&!creator_error(s->creators)&&!s->by_graph.failed&&!s->by_node.failed&&!s->by_node_id.failed;}
static int ready(SourceAuthority*s){return healthy(s)&&!s->finished;}
static const NumericEntry*lookup(const NumericMap*m,uint64_t a,uint64_t b){
 if(!m||!m->rows||m->failed)return NULL;
 uint32_t start=(uint32_t)numeric_mix(a^numeric_mix(b+UINT64_C(0x9e3779b97f4a7c15)))&(m->capacity-1u);
 for(uint32_t i=0;i<128&&i<m->capacity;i++){const NumericEntry*e=&m->rows[(start+i)&(m->capacity-1u)];if(!e->used)return NULL;if(e->a==a&&e->b==b)return e;}
 return NULL;
}
static SourceGraphInfo*graph_find(SourceAuthority*s,uint32_t graph){NumericEntry*e=numeric_slot(&s->by_graph,graph,0,0);return e&&e->value<s->graph_count?&s->graphs[e->value]:NULL;}
static SourceNodeInfo*node_find(SourceAuthority*s,uint32_t graph,uint64_t node){NumericEntry*e=numeric_slot(&s->by_node,graph,node,0);return e&&e->value<s->node_count?&s->nodes[e->value]:NULL;}
SourceAuthority*source_create(SourceLimits limits,const CreatorProvenance*creators){
 if(!limits.maximum_graphs||limits.maximum_graphs>8192||!limits.maximum_nodes||limits.maximum_nodes>65536||!creators||creator_error(creators))return NULL;
 SourceAuthority*s=calloc(1,sizeof(*s));if(!s)return NULL;s->limits=limits;s->creators=creators;
 s->graphs=calloc(limits.maximum_graphs,sizeof(*s->graphs));s->nodes=calloc(limits.maximum_nodes,sizeof(*s->nodes));
 if(!s->graphs||!s->nodes||!numeric_init(&s->by_graph,limits.maximum_graphs)||!numeric_init(&s->by_node,limits.maximum_nodes)||!numeric_init(&s->by_node_id,limits.maximum_nodes)){source_destroy(s);return NULL;}
 return s;
}
void source_destroy(SourceAuthority*s){if(!s)return;numeric_clear(&s->by_graph);numeric_clear(&s->by_node);numeric_clear(&s->by_node_id);free(s->graphs);free(s->nodes);free(s);}
int source_register_graph(SourceAuthority*s,uint32_t graph,uint64_t sequence){
 if(!ready(s))return reject(s,"SOURCE_REGISTER_AFTER_ERROR_OR_FINISH");
 if(s->ingestion||!graph||!sequence)return reject(s,"SOURCE_GRAPH_REGISTRATION_PHASE_OR_IDENTITY");
 SourceGraphInfo*g=graph_find(s,graph);if(!healthy(s))return reject(s,"SOURCE_INDEX_FAILURE");
 if(g){if(sequence<g->first_instantiation_sequence)g->first_instantiation_sequence=sequence;return 1;}
 if(s->graph_count==s->limits.maximum_graphs)return reject(s,"SOURCE_GRAPH_QUOTA");
 NumericEntry*e=numeric_slot(&s->by_graph,graph,0,1);if(!e)return reject(s,"SOURCE_INDEX_FAILURE");
 e->value=s->graph_count;s->graphs[s->graph_count++]=(SourceGraphInfo){.graph_id=graph,.first_instantiation_sequence=sequence};return 1;
}
int source_add(SourceAuthority*s,const ResourceNode*n){
 if(!ready(s))return reject(s,"SOURCE_NODE_AFTER_ERROR_OR_FINISH");
 if(!n||!n->graph||!n->node||!n->created_sequence)return reject(s,"SOURCE_NODE_IDENTITY_REQUIRED");
 int clone=n->original_node!=0;
 if((!clone&&(n->original_graph||n->cloned_sequence))||(clone&&(!n->original_graph||n->original_graph==n->graph||n->cloned_sequence<=n->created_sequence)))return reject(s,"SOURCE_CLONE_IDENTITY_OR_PHASE");
 if(!clone&&s->clone_phase)return reject(s,"SOURCE_ORIGINAL_AFTER_CLONE");
 s->ingestion=1;if(clone)s->clone_phase=1;
 if(s->node_count==s->limits.maximum_nodes)return reject(s,"SOURCE_NODE_QUOTA");
 if(numeric_slot(&s->by_node,n->graph,n->node,0)||numeric_slot(&s->by_node_id,n->node,0,0))return reject(s,"SOURCE_NODE_IDENTITY_REUSED");
 if(!healthy(s))return reject(s,"SOURCE_INDEX_FAILURE");
 SourceGraphInfo*g=graph_find(s,n->graph);if(!healthy(s))return reject(s,"SOURCE_INDEX_FAILURE");
 SourceNodeInfo info={.graph_id=n->graph,.node_id=n->node,.original_graph_id=n->original_graph,.original_node_id=n->original_node,.created_sequence=n->created_sequence,.cloned_sequence=n->cloned_sequence,.node_type=-1};
 if(!clone&&g){
  uint32_t type=99;const CreatorFrame*f=creator_find(s->creators,n->graph,n->node);
  if(!f||creator_type(s->creators,n->graph,n->node,&type)!=CREATOR_OK||type>2||!f->closed||f->status||f->capture_active!=1||!f->thread_id||!f->context_id||!f->correlation_id||
    f->graph_id!=n->graph||f->node_id!=n->node||f->created_sequence!=n->created_sequence||!f->enter_sequence||f->enter_sequence>=f->created_sequence||f->exit_sequence<=f->created_sequence||
    f->created_sequence>=g->first_instantiation_sequence||f->exit_sequence>=g->first_instantiation_sequence||(type==0?(f->cbid!=307u&&f->cbid!=652u):type==1?f->cbid!=281u:f->cbid!=216u))return reject(s,"SOURCE_CREATOR_AUTHORITY_UNPROVED");
  info.node_type=(int32_t)type;info.source_graph_id=n->graph;info.source_node_id=n->node;info.admitted=1;
 }else if(clone){
  if(g)return reject(s,"SOURCE_GRAPH_CONTAINS_CLONE_DEFINITION");
  SourceNodeInfo*original=node_find(s,n->original_graph,n->original_node);if(!healthy(s))return reject(s,"SOURCE_INDEX_FAILURE");
  if(original){
   if(original->original_node_id||original->created_sequence>=n->created_sequence)return reject(s,"SOURCE_CLONE_ORIGINAL_UNPROVED");
   if(original->admitted){info.node_type=original->node_type;info.source_graph_id=original->source_graph_id;info.source_node_id=original->source_node_id;info.admitted=1;}
  }
 }
 NumericEntry*pair=numeric_slot(&s->by_node,n->graph,n->node,1),*id=numeric_slot(&s->by_node_id,n->node,0,1);
 if(!pair||!id)return reject(s,"SOURCE_INDEX_FAILURE");
 pair->value=id->value=s->node_count;s->nodes[s->node_count++]=info;
 if(!clone&&g){g->source_nodes++;if(info.node_type==0)g->kernel_nodes++;else if(info.node_type==1)g->memcpy_nodes++;else if(info.node_type==2)g->memset_nodes++;else return reject(s,"SOURCE_TYPE_UNSUPPORTED");}
 return 1;
}
int source_finish(SourceAuthority*s){
 if(!ready(s))return reject(s,"SOURCE_DUPLICATE_OR_FAILED_FINISH");
 for(uint32_t i=0;i<s->graph_count;i++){const SourceGraphInfo*g=&s->graphs[i];if(!g->source_nodes||!g->kernel_nodes||g->source_nodes!=g->kernel_nodes+g->memcpy_nodes+g->memset_nodes)return reject(s,"SOURCE_GRAPH_BUDGET_UNPROVED");}
 s->finished=1;return 1;
}
const SourceNodeInfo*source_find(const SourceAuthority*s,uint32_t graph,uint64_t node){
 if(!healthy(s)||!s->finished)return NULL;
 const NumericEntry*e=lookup(&s->by_node,graph,node);return e&&e->value<s->node_count?&s->nodes[e->value]:NULL;
}
const SourceGraphInfo*source_graph(const SourceAuthority*s,uint32_t graph){
 if(!healthy(s)||!s->finished)return NULL;
 const NumericEntry*e=lookup(&s->by_graph,graph,0);return e&&e->value<s->graph_count?&s->graphs[e->value]:NULL;
}
uint32_t source_graph_count(const SourceAuthority*s){return s?s->graph_count:0;}
uint32_t source_node_count(const SourceAuthority*s){return s?s->node_count:0;}
const char*source_error(const SourceAuthority*s){if(!s)return "SOURCE_ALLOCATION_FAILED";if(s->error)return s->error;if(creator_error(s->creators))return "CREATOR_AUTHORITY_FAILED";if(s->by_graph.failed||s->by_node.failed||s->by_node_id.failed)return "SOURCE_INDEX_FAILURE";return NULL;}
uint64_t source_probes(const SourceAuthority*s){return s?s->by_graph.probes+s->by_node.probes+s->by_node_id.probes:0;}
size_t source_memory(const SourceAuthority*s){return s?sizeof(*s)+(size_t)s->limits.maximum_graphs*sizeof(SourceGraphInfo)+(size_t)s->limits.maximum_nodes*sizeof(SourceNodeInfo)+(size_t)(s->by_graph.capacity+s->by_node.capacity+s->by_node_id.capacity)*sizeof(NumericEntry):0;}
