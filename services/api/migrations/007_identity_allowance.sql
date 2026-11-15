ALTER TABLE users ADD COLUMN allowance_issued boolean NOT NULL DEFAULT false;
UPDATE users u SET allowance_issued=true WHERE EXISTS (SELECT 1 FROM memberships m JOIN credit_lots l ON l.workspace_id=m.workspace_id WHERE m.user_id=u.id AND l.source='allowance');
