CREATE TABLE workspace_scheduler(workspace_id text NOT NULL REFERENCES workspaces(id),task_queue text NOT NULL,virtual_finish numeric NOT NULL DEFAULT 0,PRIMARY KEY(workspace_id,task_queue));
