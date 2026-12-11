#ifndef TULSHE_REQUEST_RESOURCE_NODES_H
#define TULSHE_REQUEST_RESOURCE_NODES_H
#include <stdint.h>
/* Numeric callback projections, not CUDA ABI structures. Serialized use. */
typedef struct {uint32_t graph,type,original_graph;uint64_t node,original_node,created_sequence,cloned_sequence;} ResourceNode;
typedef struct ResourceNodes ResourceNodes;
ResourceNodes*resources_create(uint32_t maximum);
void resources_destroy(ResourceNodes*r);
int resources_add(ResourceNodes*r,uint32_t graph,uint64_t node,uint32_t type,int cloned,uint64_t original,uint64_t sequence);
int resources_finalize(ResourceNodes*r);
uint32_t resources_count(const ResourceNodes*r);
const ResourceNode*resources_at(const ResourceNodes*r,uint32_t index);
const char*resources_error(const ResourceNodes*r);
#endif
