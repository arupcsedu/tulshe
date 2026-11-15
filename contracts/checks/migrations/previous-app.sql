-- Frozen SQL interface available after 002. Deliberately excludes every column
-- added by 004..031. Used both before upgrade and after application rollback.
INSERT INTO users(id,email,name) VALUES ('compat_alice','alice@compat.example.test','Alice'),('compat_viewer','viewer@compat.example.test','Viewer');
INSERT INTO workspaces(id,name,plan) VALUES ('compat_alpha','Compatibility studio','creator');
INSERT INTO memberships(workspace_id,user_id,role) VALUES ('compat_alpha','compat_alice','owner'),('compat_alpha','compat_viewer','viewer');
INSERT INTO projects(id,workspace_id,name) VALUES ('compat_project','compat_alpha','বাংলা prior project');
INSERT INTO project_history(project_id,revision,snapshot) VALUES ('compat_project',1,'{"name":"বাংলা prior project","asset_ids":["compat_asset"]}');
INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,expires_at)
 VALUES ('compat_asset','compat_alpha','compat_project','ready','prior.txt','text/plain',18,repeat('a',64),'compat/prior.txt','2030-01-01Z');
INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at)
 VALUES ('compat_quote','compat_alpha','compat_alice','compat_project','{"id":"compat_quote","max_credits":20,"price_version":"prior-price-v1","input":{"prompt":"Synthetic prior prompt","asset_ids":[]}}','2030-01-01Z');
INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits,charged_credits,output_text,event_cursor)
 VALUES ('compat_job','compat_alpha','compat_alice','compat_project','compat_quote','compat-key','prior-request-hash','{"release_id":"prior-release-v1"}','completed','settled',20,20,'Prior complete output',2);
INSERT INTO job_events(job_id,sequence,type,data) VALUES ('compat_job',1,'state','{"state":"processing"}'),('compat_job',2,'terminal','{"state":"completed","charged_credits":20}');
INSERT INTO outbox(job_id,task_queue,done) VALUES ('compat_job','text-vllm',true);
INSERT INTO credit_lots(id,workspace_id,source,available,origin,expires_at) VALUES ('compat_lot','compat_alpha','paid',980,'compat-purchase',null);
INSERT INTO journals(id,workspace_id,operation_id,kind,job_id) VALUES ('compat_journal','compat_alpha','compat-settle','settle','compat_job');
INSERT INTO postings(journal_id,lot_id,account,credits) VALUES ('compat_journal','compat_lot','wallet',-20),('compat_journal',null,'consumed',20);
INSERT INTO purchases(transaction_id,workspace_id,user_id,channel,sku,status,credits,amount_minor)
 VALUES ('compat_purchase','compat_alpha','compat_alice','fixture','credits_1000','verified',1000,1000);
