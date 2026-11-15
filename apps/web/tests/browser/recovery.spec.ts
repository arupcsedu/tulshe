import {test,expect} from '@playwright/test';
import session from '../../../../contracts/fixtures/session.json' with {type:'json'};
import capabilityFeed from '../../../../contracts/fixtures/capabilities.json' with {type:'json'};
import quoteFixture from '../../../../contracts/fixtures/quote.json' with {type:'json'};
import jobFixture from '../../../../contracts/fixtures/job.json' with {type:'json'};
import report from '../../../../contracts/fixtures/report.json' with {type:'json'};
const project={id:'project_fixture',workspace_id:'workspace_alpha',name:'A shared project',revision:1,created_at:'2026-11-14T20:00:00Z',updated_at:'2026-11-14T20:00:00Z',archived:false};
async function fixture(page:import('@playwright/test').Page,options:{expired?:boolean;available?:number;research?:boolean}={}) {
 await page.route('**/v1/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  let body:unknown={};
  if(path==='/v1/me')body=session;
  if(path==='/v1/projects')body={items:[project],next_cursor:null};
  if(path==='/v1/capabilities')body=capabilityFeed;
  if(path==='/v1/jobs')body={items:options.research?[{...jobFixture,mode:'research_brief',state:'partial',result:{report}}]:[],next_cursor:null};
  if(path==='/v1/jobs/job_fixture')body={...jobFixture,mode:'research_brief',state:'partial',result:{report}};
  if(path==='/v1/billing/credits')body={workspace_id:'workspace_alpha',plan:'creator',price_version:'v1',available_credits:options.available??100,held_credits:0,allowance_credits:100,paid_credits:0,lots:[],transactions:[]};
  if(path==='/v1/quotes')body={...quoteFixture,expires_at:new Date(Date.now()+(options.expired?-1000:300000)).toISOString()};
  await route.fulfill({json:body});
 });
 await page.goto('/');await expect(page.getByLabel('Model')).toHaveValue('text-standard');
}
test('expired quote preserves the draft and blocks expensive submission',async({page})=>{await fixture(page,{expired:true});await page.getByLabel('Give an idea its first words.').fill('A draft worth keeping');await page.getByRole('button',{name:'Review creation'}).click();await expect(page.getByRole('dialog')).toContainText('This quote expired');await expect(page.getByRole('button',{name:'Create now'})).toBeDisabled();await page.getByRole('button',{name:'Keep editing'}).click();await expect(page.getByLabel('Give an idea its first words.')).toHaveValue('A draft worth keeping');});
test('insufficient credits shows an explicit recovery without discarding draft',async({page})=>{await fixture(page,{available:0});await page.getByLabel('Give an idea its first words.').fill('A private idea');await page.getByRole('button',{name:'Review creation'}).click();await expect(page.getByRole('dialog')).toContainText('insufficient credits');await expect(page.getByRole('button',{name:'Create now'})).toBeDisabled();});
test('citation drawer exposes exact captured evidence and returns focus',async({page})=>{await fixture(page,{research:true});await page.getByRole('button',{name:'Jobs',exact:true}).click();await page.locator('.job-row').first().click();const citation=page.getByRole('button',{name:'Synthetic observatory record'});await citation.click();await expect(page.getByRole('dialog')).toContainText('The synthetic observatory used solar power in 2026.');await expect(page.getByRole('dialog')).toContainText('Retrieved');await page.keyboard.press('Escape');await expect(citation).toBeFocused();});
test('expired session masks all displayed private content and retains the scoped draft for reauthentication',async({page})=>{await fixture(page);await page.getByLabel('Give an idea its first words.').fill('Private unreleased creative brief');await page.route('**/v1/quotes',route=>route.fulfill({status:401,json:{error:{code:'session_expired',message:'Sign in again.'}}}));await page.getByRole('button',{name:'Review creation'}).click();await expect(page.getByLabel('Give an idea its first words.')).toHaveValue('');await expect(page.getByRole('button',{name:'Connect workspace',exact:true})).toBeVisible();expect(await page.evaluate(()=>sessionStorage.getItem('tulshe:draft:user_alice:workspace_alpha'))).toContain('Private unreleased creative brief');});
