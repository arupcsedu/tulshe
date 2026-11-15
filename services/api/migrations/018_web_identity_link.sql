ALTER TABLE oidc_flows DROP CONSTRAINT oidc_flows_purpose_check;
ALTER TABLE oidc_flows ADD CHECK(purpose IN ('sign_in','step_up','link'));
