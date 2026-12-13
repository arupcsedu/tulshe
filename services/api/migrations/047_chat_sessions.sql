-- Personal chat metadata stays indexed; transcript bodies move between stores.
CREATE TABLE chat_sessions (
 id text PRIMARY KEY,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 user_id text NOT NULL REFERENCES users(id),
 project_id text REFERENCES projects(id),
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 title text NOT NULL DEFAULT 'New chat',
 title_source text NOT NULL DEFAULT 'automatic' CHECK(title_source IN ('automatic','custom')),
 memory_tier text NOT NULL DEFAULT 'short_term' CHECK(memory_tier IN ('short_term','intermediate','long_term')),
 storage_locator jsonb,
 content_revision bigint NOT NULL DEFAULT 1,
 revision bigint NOT NULL DEFAULT 1,
 turn_count integer NOT NULL DEFAULT 0,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 last_used_at timestamptz NOT NULL DEFAULT now(),
 deleted_at timestamptz,
 UNIQUE(workspace_id,user_id,idempotency_key)
);
CREATE INDEX chat_sessions_recent ON chat_sessions(workspace_id,user_id,last_used_at DESC,id DESC) WHERE deleted_at IS NULL;
CREATE INDEX chat_sessions_tier_due ON chat_sessions(last_used_at,memory_tier) WHERE deleted_at IS NULL;

CREATE TABLE chat_turns (
 id text PRIMARY KEY,
 chat_id text NOT NULL REFERENCES chat_sessions(id),
 ordinal integer NOT NULL,
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 prompt_sha256 text NOT NULL,
 mode text NOT NULL CHECK(mode IN ('text','music','image','video','research')),
 capability_id text,
 job_id text UNIQUE REFERENCES jobs(id),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(chat_id,ordinal),
 UNIQUE(chat_id,idempotency_key)
);

-- Obsolete locators are queued in the same transaction as pointer changes.
-- Cleanup only sees committed obsolete files; rollback never deletes a live body.
CREATE TABLE chat_storage_garbage (
 id bigserial PRIMARY KEY,
 workspace_id text NOT NULL,
 user_id text NOT NULL,
 chat_id text NOT NULL,
 storage_locator jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX jobs_one_chat_turn ON jobs((payload->'chat'->>'turn_id')) WHERE payload ? 'chat';

-- Deleting a conversation erases content copies, never its accepted financial
-- or route terms. Minimal chat IDs/hashes survive as accounting/access links.
CREATE OR REPLACE FUNCTION immutable_quote_except_erasure() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP='UPDATE'
     AND (to_jsonb(NEW)-'payload')=(to_jsonb(OLD)-'payload')
     AND NEW.payload=(OLD.payload-'input'-'consent'-'video_planning')||'{"input":{"prompt":"","asset_ids":[]},"content_removed":true}'::jsonb
     AND (OLD.expires_at<=now()
       OR EXISTS(SELECT 1 FROM projects p WHERE p.id=OLD.project_id AND p.archived)
       OR EXISTS(SELECT 1 FROM chat_sessions c WHERE c.id=OLD.payload->'chat'->>'chat_id'
         AND c.workspace_id=OLD.workspace_id AND c.user_id=OLD.user_id AND c.deleted_at IS NOT NULL)
       OR EXISTS(SELECT 1 FROM chat_sessions c
         LEFT JOIN projects p ON p.id=c.project_id AND p.workspace_id=c.workspace_id
         LEFT JOIN users u ON u.id=c.user_id
         WHERE c.user_id=OLD.user_id
           AND (c.deleted_at IS NOT NULL OR p.archived=true OR u.deleted_at IS NOT NULL)
           AND ((c.id=OLD.payload->'chat'->>'chat_id' AND c.workspace_id=OLD.workspace_id)
             OR (jsonb_typeof(OLD.payload->'private_chat_ids')='array'
               AND OLD.payload->'private_chat_ids' @> jsonb_build_array(c.id))))
       OR EXISTS(SELECT 1 FROM jobs j JOIN video_prompt_plan_stages vs ON vs.job_id=j.id
         JOIN video_prompt_plans vp ON vp.id=vs.plan_id JOIN chat_sessions c ON c.id=vp.payload->'chat'->>'chat_id'
         WHERE j.quote_id=OLD.id AND c.workspace_id=OLD.workspace_id AND c.user_id=OLD.user_id AND c.deleted_at IS NOT NULL))
     AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.quote_id=OLD.id AND j.state NOT IN ('completed','partial','failed','cancelled'))
  THEN RETURN NEW;
  END IF;
  RAISE EXCEPTION 'Append-only quote; only eligible content erasure is permitted';
END $$;
