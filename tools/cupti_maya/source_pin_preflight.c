#include "input-cpu/input_custody.h"
#include "maya_source_pins.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int main(int argc,char**argv){
 if(argc!=7||strcmp(argv[1],"--input")||strcmp(argv[3],"--input-sha256")||strcmp(argv[5],"--assets-sha256"))return 64;
 unsigned matched=0;for(;matched<MAYA_SOURCE_COUNT;matched++)if(!request_file_pin_v1(maya_source_pins[matched].path,maya_source_pins[matched].sha256,16u*1024u*1024u,0))break;
 int manifests=matched==MAYA_SOURCE_COUNT&&request_file_pin_v1("/opt/maya-wheel-manifest.json",MAYA_WHEEL_SHA256,1024u*1024u,0)&&request_file_pin_v1("/opt/maya-system-packages.json",MAYA_SYSTEM_SHA256,1024u*1024u,0);
 int assets=manifests&&request_file_pin_v1("/run/maya-assets.json",argv[6],2u*1024u*1024u,1),fd=-1;uint64_t size=0;
 int sealed=assets&&request_input_seal_v1(argv[2],argv[4],&fd,&size);if(fd>=0)close(fd);
 printf("{\"schema_version\":\"tulshe-maya-source-input-cpu-preflight-v1\",\"cpu_only\":true,\"cuda_calls\":0,\"source_files_matched\":%u,\"manifest_pins_matched\":%s,\"asset_metadata_pin_matched\":%s,\"input_sealed\":%s,\"input_size_bytes\":%"PRIu64",\"passed\":%s}\n",matched,manifests?"true":"false",assets?"true":"false",sealed?"true":"false",size,sealed?"true":"false");
 return sealed?0:65;
}
