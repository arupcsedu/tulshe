-- Independent explicit BF16 64K queue. Token count includes the two reserved
-- scheduler tokens. Physical placement still shares the real A100-0 fence.
-- Planning GPU milliseconds are a finite bound, not usage or a billing meter.
INSERT INTO resource_pools(id,max_admitted_jobs,max_capability_jobs,max_admitted_tokens,max_running_jobs,max_running_tokens,max_admitted_gpu_millis,policy_version)
VALUES('gpu-research64k',2,2,131072,1,65536,1200000,'local-capacity-v3-public64k-bf16');
