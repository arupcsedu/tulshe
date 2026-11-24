CREATE INDEX assets_project_chronology ON assets(workspace_id,project_id,created_at DESC,id ASC);
