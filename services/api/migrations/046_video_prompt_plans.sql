-- Pre-generation factual planning. Every model pass retains an ordinary admitted
-- text job; approval never rewrites previously accepted video quotes/jobs.
CREATE TABLE video_prompt_plans (
 id text PRIMARY KEY,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 user_id text NOT NULL REFERENCES users(id),
 project_id text NOT NULL REFERENCES projects(id),
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 quote_id text UNIQUE REFERENCES quotes(id),
 state text NOT NULL CHECK(state IN ('queued','resolving','researching','planning','critiquing','repairing','ready','blocked','failed','uncertain','approved','expired','cancelled')),
 payload jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL,
 UNIQUE(workspace_id,user_id,idempotency_key)
);
CREATE TABLE video_prompt_plan_stages (
 plan_id text NOT NULL REFERENCES video_prompt_plans(id),
 stage text NOT NULL CHECK(stage IN ('context','planner','critic','repair','finalcritic','approval_critic')),
 job_id text NOT NULL UNIQUE REFERENCES jobs(id),
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(plan_id,stage)
);
CREATE INDEX video_prompt_plans_pending ON video_prompt_plans(state,updated_at);

CREATE UNIQUE INDEX jobs_one_approved_video_quote ON jobs(quote_id) WHERE payload ? 'video_planning';

-- The new provenance contains user text. Eligible irreversible erasure removes
-- that content alongside input/consent; every financial/route pin stays frozen.
CREATE OR REPLACE FUNCTION immutable_quote_except_erasure() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP='UPDATE'
     AND (to_jsonb(NEW)-'payload')=(to_jsonb(OLD)-'payload')
     AND NEW.payload=(OLD.payload-'input'-'consent'-'video_planning')||'{"input":{"prompt":"","asset_ids":[]},"content_removed":true}'::jsonb
     AND (OLD.expires_at<=now() OR EXISTS(SELECT 1 FROM projects p WHERE p.id=OLD.project_id AND p.archived))
     AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.quote_id=OLD.id AND j.state NOT IN ('completed','partial','failed','cancelled'))
  THEN RETURN NEW;
  END IF;
  RAISE EXCEPTION 'Append-only quote; only eligible content erasure is permitted';
END $$;
