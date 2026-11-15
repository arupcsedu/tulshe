ALTER TABLE outbox ADD COLUMN lease_token text;
ALTER TABLE outbox ADD COLUMN virtual_finish numeric NOT NULL DEFAULT 0;
ALTER TABLE workspaces ADD COLUMN scheduler_finish numeric NOT NULL DEFAULT 0;
CREATE INDEX outbox_fair_queue ON outbox(task_queue,virtual_finish,created_at) WHERE done=false;
