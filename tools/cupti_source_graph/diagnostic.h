#ifndef TULSHE_CUPTI_NUMERIC_DIAGNOSTIC_H
#define TULSHE_CUPTI_NUMERIC_DIAGNOSTIC_H
#include <stdint.h>
typedef struct{uint32_t domain,cbid;uint64_t sequence;} DiagnosticContext;
DiagnosticContext diagnostic_context_get(void);
void diagnostic_context_set(DiagnosticContext value);
void diagnostic_collector_error(const char*code,int first);
void diagnostic_api_error(const char*code,int status);
int diagnostic_ok(void);
#endif
