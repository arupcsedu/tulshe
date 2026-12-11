#ifndef TULSHE_MODEL_SOURCE_AUTHORITY_H
#define TULSHE_MODEL_SOURCE_AUTHORITY_H
#include <stddef.h>
#include <stdint.h>
#include "creator_provenance.h"
#include "resource_nodes.h"
/* Numeric-only, serialized post-drain ingestion. Register every successful
 * source graph before adding original resources then authenticated clones.
 * Raw callback types never authorize a node. Only closed captured307/652 kernel,281 memcpy and216 memset
 * creators classify an instantiated source graph; historical clones inherit
 * that immutable identity. Other observations remain untyped/nonadmitted.
 * Caller retains creators and calls creator_finish(creators,0) before create.
 * No source authority is exposed until source_finish succeeds. Any subsequent
 * mutation/error invalidates public lookups. Native calibration and model
 * admission are external prerequisites. */
typedef struct SourceAuthority SourceAuthority;
typedef struct{uint32_t maximum_graphs,maximum_nodes;}SourceLimits;
typedef struct{uint32_t graph_id,kernel_nodes,memcpy_nodes,memset_nodes,source_nodes;uint64_t first_instantiation_sequence;}SourceGraphInfo;
typedef struct{uint32_t graph_id,source_graph_id,original_graph_id;uint64_t node_id,source_node_id,original_node_id,created_sequence,cloned_sequence;int32_t node_type;uint32_t admitted;}SourceNodeInfo;
SourceAuthority*source_create(SourceLimits limits,const CreatorProvenance*creators);
void source_destroy(SourceAuthority*state);
int source_register_graph(SourceAuthority*state,uint32_t graph,uint64_t instantiation_sequence);
int source_add(SourceAuthority*state,const ResourceNode*node);
int source_finish(SourceAuthority*state);
const SourceNodeInfo*source_find(const SourceAuthority*state,uint32_t graph,uint64_t node);
const SourceGraphInfo*source_graph(const SourceAuthority*state,uint32_t graph);
uint32_t source_graph_count(const SourceAuthority*state);
uint32_t source_node_count(const SourceAuthority*state);
const char*source_error(const SourceAuthority*state);
uint64_t source_probes(const SourceAuthority*state);
size_t source_memory(const SourceAuthority*state);
#endif
