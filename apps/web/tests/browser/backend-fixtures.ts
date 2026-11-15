import {expect,type Page} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import path from 'node:path';
import {randomUUID} from 'node:crypto';
export const root=path.resolve(process.cwd(),'../..'),api='http://localhost:8000',dsn=process.env.TULSHE_VERIFY_DATABASE_URL??'postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe';
export interface Actor {user:string;workspace:string;name:string}
export function actor(staff=false):Actor{const id=randomUUID().replaceAll('-',''),value={user:`web_user_${id}`,workspace:`web_workspace_${id}`,name:`Web acceptance ${id.slice(0,8)}`};execFileSync(path.join(root,'.venv/bin/python'),['-c',`import sys,json,psycopg
v=json.loads(sys.argv[2])
with psycopg.connect(sys.argv[1]) as c:
 c.execute("INSERT INTO users(id,email,name,allowance_issued,is_staff) VALUES(%s,%s,%s,true,%s)",(v['user'],v['user']+'@example.test',v['name'],v.get('staff',False)))
 c.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'team')",(v['workspace'],v['name']))
 c.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(v['workspace'],v['user']))
 c.execute("INSERT INTO credit_lots(id,workspace_id,source,available,origin,expires_at) VALUES(%s,%s,'allowance',1000,%s,now()+interval '30 days')",(v['user']+'_lot',v['workspace'],v['user']+'_grant'))
 c.execute("INSERT INTO journals(id,workspace_id,operation_id,kind) VALUES(%s,%s,%s,'grant')",(v['user']+'_journal',v['workspace'],v['user']+'_grant'))
 c.execute("INSERT INTO postings(journal_id,lot_id,account,credits) VALUES(%s,%s,'available',1000),(%s,%s,'issuance',-1000)",(v['user']+'_journal',v['user']+'_lot',v['user']+'_journal',v['user']+'_lot'))
`,dsn,JSON.stringify({...value,staff})]);return value;}
export async function connect(page:Page,value=actor()){const response=await page.request.post(api+'/v1/auth/dev-session',{data:{user_id:value.user}});expect(response.ok()).toBe(true);await page.goto('/');await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();await page.getByLabel('Model',{exact:true}).selectOption('text-standard');return value;}
export async function project(page:Page,value:Actor,name='Web project'){const session=await (await page.request.get(api+'/v1/me')).json();const response=await page.request.post(api+'/v1/projects',{headers:{'X-Workspace-ID':value.workspace,'X-CSRF-Token':session.csrf_token},data:{name}});expect(response.ok()).toBe(true);return response.json();}
export async function openProject(page:Page,id:string){await page.goto(`/#/projects/${id}`);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();}
