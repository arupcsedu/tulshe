-- No corpus, prompts, checkpoint tensors or service keys enter PostgreSQL.
CREATE TABLE native_training_actions (
 action_id text PRIMARY KEY REFERENCES admin_actions(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 owner_id text NOT NULL REFERENCES users(id),
 device integer CHECK(device IN (0,4)),
 execution_state text NOT NULL DEFAULT 'planned'
   CHECK(execution_state IN ('planned','preparing','running','uncertain','done')),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX native_training_active_device ON native_training_actions(device,execution_state);
