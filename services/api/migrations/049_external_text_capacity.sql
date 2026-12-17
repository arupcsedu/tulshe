-- Hosted text has no local GPU/KV allocation. Its separate logical queue still
-- bounds concurrent requests and conservative input/output token reservations.
-- 132096 = 32000 input characters * four UTF-8 bytes + 4096 output tokens.
-- Preserve the existing external media pool and every native GPU policy.
INSERT INTO resource_pools(id,policy_version,max_admitted_jobs,max_capability_jobs,
                          max_admitted_tokens,max_running_jobs,max_running_tokens,
                          max_admitted_gpu_millis)
VALUES('external-text','hosted-text-capacity-v1',16,8,2113536,4,528384,0);
