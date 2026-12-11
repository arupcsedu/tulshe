#include "resource_nodes.h"
#include "numeric_map.h"
struct ResourceNodes {ResourceNode*nodes;NumericMap key,id;uint32_t count,maximum;int finalized;const char*error;};
static int reject(ResourceNodes*r,const char*code){if(r&&!r->error)r->error=code;return 0;}
ResourceNodes*resources_create(uint32_t maximum){
 if(!maximum||maximum>65536)return NULL;
 ResourceNodes*r=calloc(1,sizeof(*r));if(!r)return NULL;r->maximum=maximum;r->nodes=calloc(maximum,sizeof(*r->nodes));
 if(!r->nodes||!numeric_init(&r->key,maximum)||!numeric_init(&r->id,maximum)){resources_destroy(r);return NULL;}return r;
}
void resources_destroy(ResourceNodes*r){if(!r)return;numeric_clear(&r->key);numeric_clear(&r->id);free(r->nodes);free(r);}
int resources_add(ResourceNodes*r,uint32_t graph,uint64_t node,uint32_t type,int cloned,uint64_t original,uint64_t sequence){
 if(!r||r->error)return 0;
 if(r->finalized)return reject(r,"LATE_RESOURCE_NODE");
 if(!graph||!node||!sequence||(cloned!=0&&cloned!=1)||(cloned&&!original)||(!cloned&&original))return reject(r,"INVALID_RESOURCE_NODE");
 NumericEntry*e=numeric_slot(&r->key,graph,node,0);
 if(cloned){
  if(!e)return reject(r,"CLONE_WITHOUT_CREATED");
  ResourceNode*n=&r->nodes[e->value];
  if(n->original_node||n->type!=type||n->created_sequence>=sequence)return reject(r,"CONFLICTING_CLONE_REFINEMENT");
  n->original_node=original;n->cloned_sequence=sequence;return 1;
 }
 if(e)return reject(r,"DUPLICATE_CREATED_NODE");
 if(r->count==r->maximum)return reject(r,"RESOURCE_NODE_QUOTA");
 NumericEntry*id=numeric_slot(&r->id,node,0,0);if(id)return reject(r,"AMBIGUOUS_GLOBAL_NODE_ID");
 if(r->key.failed||r->id.failed)return reject(r,"RESOURCE_INDEX_FAILURE");
 e=numeric_slot(&r->key,graph,node,1);id=numeric_slot(&r->id,node,0,1);if(!e||!id)return reject(r,"RESOURCE_INDEX_FAILURE");
 e->value=id->value=r->count;r->nodes[r->count++]=(ResourceNode){graph,type,0,node,0,sequence,0};return 1;
}
int resources_finalize(ResourceNodes*r){
 if(!r||r->error)return 0;
 if(r->finalized)return reject(r,"DUPLICATE_RESOURCE_FINALIZE");
 r->finalized=1;
 for(uint32_t k=0;k<r->count;k++){
  ResourceNode*n=&r->nodes[k];if(!n->original_node)continue;
  NumericEntry*e=numeric_slot(&r->id,n->original_node,0,0);if(!e)return reject(r,"MISSING_ORIGINAL_RESOURCE_NODE");
  ResourceNode*original=&r->nodes[e->value];
  if(original->original_node||original->graph==n->graph||original->type!=n->type||original->created_sequence>=n->created_sequence)return reject(r,"INVALID_ORIGINAL_RESOURCE_NODE");
  n->original_graph=original->graph;
 }
 if(r->key.failed||r->id.failed)return reject(r,"RESOURCE_INDEX_FAILURE");
 return 1;
}
uint32_t resources_count(const ResourceNodes*r){return r?r->count:0;}
const ResourceNode*resources_at(const ResourceNodes*r,uint32_t index){return r&&index<r->count?&r->nodes[index]:NULL;}
const char*resources_error(const ResourceNodes*r){return r?r->error:"RESOURCE_ALLOCATION_FAILED";}
