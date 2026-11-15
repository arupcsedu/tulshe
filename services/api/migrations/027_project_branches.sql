ALTER TABLE projects ADD COLUMN parent_project_id text REFERENCES projects(id);
ALTER TABLE projects ADD COLUMN parent_revision integer;
ALTER TABLE projects ADD CONSTRAINT project_branch_origin CHECK((parent_project_id IS NULL AND parent_revision IS NULL) OR (parent_project_id IS NOT NULL AND parent_revision>0));
