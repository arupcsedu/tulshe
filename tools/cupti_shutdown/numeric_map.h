#ifndef TULSHE_REQUEST_NUMERIC_MAP_H
#define TULSHE_REQUEST_NUMERIC_MAP_H
#include <stdint.h>
#include <stdlib.h>
typedef struct {uint64_t a,b,aux;uint32_t value,flags;unsigned char used;} NumericEntry;
typedef struct {NumericEntry*rows;uint32_t capacity,count,maximum;int failed;uint64_t probes;} NumericMap;
static inline uint64_t numeric_mix(uint64_t x){x^=x>>30;x*=UINT64_C(0xbf58476d1ce4e5b9);x^=x>>27;x*=UINT64_C(0x94d049bb133111eb);return x^(x>>31);}
static inline int numeric_init(NumericMap*m,uint32_t maximum){if(!maximum||maximum>2097152)return 0;uint32_t n=4;while(n<maximum*2u)n*=2;m->rows=calloc(n,sizeof(*m->rows));if(!m->rows)return 0;m->capacity=n;m->maximum=maximum;return 1;}
static inline NumericEntry*numeric_slot(NumericMap*m,uint64_t a,uint64_t b,int insert){
 if(m->failed)return NULL;
 uint32_t start=(uint32_t)numeric_mix(a^numeric_mix(b+UINT64_C(0x9e3779b97f4a7c15)))&(m->capacity-1u);
 for(uint32_t step=0;step<128&&step<m->capacity;step++){
  m->probes++;NumericEntry*e=&m->rows[(start+step)&(m->capacity-1u)];
  if(!e->used){if(!insert)return NULL;if(m->count==m->maximum){m->failed=1;return NULL;}e->used=1;e->a=a;e->b=b;m->count++;return e;}
  if(e->a==a&&e->b==b)return e;
 }
 m->failed=1;return NULL;
}
static inline void numeric_clear(NumericMap*m){free(m->rows);m->rows=NULL;}
#endif
