#ifndef TULSHE_PRIVATE_REQUEST_INDEX_H
#define TULSHE_PRIVATE_REQUEST_INDEX_H
#include <stddef.h>
#include <stdint.h>
/* Normalized numeric DTOs, NOT CUDA/CUPTI ABI structures. This module has no
 * dependency on CUDA, CUPTI, Python, torch, model data or filesystem paths.
 * Usage is serialized/single-threaded after capture drain: register normalized
 * immutable node/launch/alias metadata first, then consume kernel records and
 * finalize. This module provides no locks or live callback admission. */
typedef struct RequestIndex RequestIndex;
typedef struct {uint32_t launches,nodes,events,graphs;} IndexLimits;
typedef struct {uint64_t start,end,node,grid;uint32_t context,stream,correlation,graph,device;} IndexedKernel;
RequestIndex *index_create(IndexLimits limits);
void index_destroy(RequestIndex *index);
int index_node(RequestIndex *index,uint32_t graph,uint64_t node,uint32_t original_graph,uint64_t original_node,int kernel);
uint32_t index_launch(RequestIndex *index,uint32_t context,uint32_t stream,uint32_t graph,int captured);
int index_alias(RequestIndex *index,uint32_t launch,uint32_t context,uint32_t correlation,unsigned domain);
int index_kernel(RequestIndex *index,const IndexedKernel *kernel);
int index_finish(RequestIndex *index,uint64_t first_cuda,uint64_t final_sync,uint64_t *union_ns);
const char *index_error(const RequestIndex *index);
size_t index_memory(const RequestIndex *index);
uint64_t index_probes(const RequestIndex *index);
#define INDEX_FAILURE UINT32_MAX
#endif
