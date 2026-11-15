ALTER TABLE memberships DROP CONSTRAINT memberships_role_check;
UPDATE memberships SET role='billing_manager' WHERE role='billing-manager';
ALTER TABLE memberships ADD CHECK(role IN ('owner','admin','editor','viewer','billing_manager'));
