-- Operational capacity is independent from wallet reservations. Limits describe
-- this small local deployment; production capacity requires measured profiles.
CREATE TABLE resource_pools (
 id text PRIMARY KEY,
 policy_version text NOT NULL DEFAULT 'local-capacity-v1',
 max_admitted_jobs integer NOT NULL CHECK(max_admitted_jobs>0),
 max_capability_jobs integer NOT NULL CHECK(max_capability_jobs>0),
 max_admitted_tokens bigint NOT NULL CHECK(max_admitted_tokens>=0),
 max_running_jobs integer NOT NULL CHECK(max_running_jobs>0),
 max_running_tokens bigint NOT NULL CHECK(max_running_tokens>=0),
 max_admitted_gpu_millis bigint NOT NULL CHECK(max_admitted_gpu_millis>=0),
 virtual_time numeric NOT NULL DEFAULT 0 CHECK(virtual_time>=0)
);
INSERT INTO resource_pools(id,max_admitted_jobs,max_capability_jobs,max_admitted_tokens,max_running_jobs,max_running_tokens,max_admitted_gpu_millis) VALUES
 ('cpu-interactive',64,32,640000,4,40000,0),
 ('cpu-research',32,16,1024000,4,128000,0),
 ('cpu-trained',16,8,18432,2,2304,0),
 ('cpu-media',32,16,0,4,0,0),
 ('cpu-encoding',16,8,0,2,0,0),
 ('external-provider',16,8,0,4,0,0),
 ('gpu-text',8,8,80000,1,10000,1440000),
 ('gpu-research',4,4,131072,1,32768,2400000),
 ('gpu-image',8,8,0,1,0,960000),
 ('gpu-media',8,4,0,1,0,3600000);
CREATE TABLE job_capacity (
 job_id text PRIMARY KEY REFERENCES jobs(id),
 pool_id text NOT NULL REFERENCES resource_pools(id),
 capability_id text NOT NULL,
 task_queue text NOT NULL,
 context_tokens integer NOT NULL CHECK(context_tokens>=0),
 estimated_gpu_millis bigint NOT NULL CHECK(estimated_gpu_millis>=0),
 work_units bigint NOT NULL CHECK(work_units>0),
 policy_version text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 released_at timestamptz
);
CREATE INDEX job_capacity_live_pool ON job_capacity(pool_id,capability_id) WHERE released_at IS NULL;
