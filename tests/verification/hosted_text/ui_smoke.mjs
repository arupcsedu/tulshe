/** Opt-in deployed UI check: one fixture login; no chat/quote/job/model calls. */
import {createRequire} from 'node:module';
import {mkdirSync,writeFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

const root=fileURLToPath(new URL('../../../',import.meta.url));
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium,expect}=require('@playwright/test');
process.umask(0o077);
const args=process.argv.slice(2);
if(args.length!==3||args[0]!=='--run-read-only-ui-check'||args[1]!=='--output'||!path.isAbsolute(args[2])){
 throw new Error('Use --run-read-only-ui-check --output /absolute/new/private/directory');
}
const output=args[2];mkdirSync(output,{mode:0o700});
const report={schema_version:'hosted-text-deployed-ui-v1',passed:false,
 started_at:new Date().toISOString(),fixture_logins:0,blocked_mutations:0,
 provider_setup_choices:[],native_generation_calls:0,hosted_generation_calls:0,
 chat_creation_calls:0,quote_calls:0,credit_grants:0,model_preparation_calls:0};
let browser;
try{
 browser=await chromium.launch({args:['--disable-gpu'],...(process.env.TULSHE_PLAYWRIGHT_EXECUTABLE_PATH?{executablePath:process.env.TULSHE_PLAYWRIGHT_EXECUTABLE_PATH}:{})});
 const context=await browser.newContext();
 await context.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url()),method=request.method();
  if(!['http:','https:'].includes(url.protocol))return route.continue();
  if(!['localhost','127.0.0.1'].includes(url.hostname)||!['5173','8000'].includes(url.port))return route.abort('blockedbyclient');
  if(['GET','HEAD','OPTIONS'].includes(method))return route.continue();
  if(method==='POST'&&url.pathname==='/v1/auth/dev-session'&&report.fixture_logins===0){
   const body=request.postDataJSON();
   if(body?.user_id==='user_alice'){report.fixture_logins++;return route.continue();}
  }
  report.blocked_mutations++;return route.abort('blockedbyclient');
 });
 const page=await context.newPage();page.setDefaultTimeout(30000);
 await page.goto('http://localhost:5173');
 await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
 const logged=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/auth/dev-session'&&response.request().method()==='POST');
 await page.getByRole('button',{name:/^Alice /}).click();
 expect((await logged).ok()).toBe(true);
 await page.getByRole('button',{name:'History',exact:true}).waitFor();
 await page.getByRole('button',{name:'Choose workspace',exact:true}).click();
 await page.getByLabel('Switch workspace',{exact:true}).selectOption('workspace_alpha');
 const model=page.getByRole('combobox',{name:'Model',exact:true});
 await expect(model).toBeEnabled();
 const originalModel=await model.inputValue();
 const prompt=page.getByRole('textbox',{name:'Prompt',exact:true});
 const draft='Read-only hosted-model setup check. Do not generate.';
 await prompt.fill(draft);
 for(const [id,label]of[['openai','OpenAI'],['anthropic','Claude (Anthropic)'],['google','Gemini (Google)']]){
  await model.selectOption('setup-provider:'+id);
  const dialog=page.getByRole('dialog',{name:'Connect '+label,exact:true});
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Keys stay on the server');
  await expect(dialog).toContainText('A paid chat subscription is not required');
  await expect(model).toHaveValue(originalModel);
  await dialog.getByRole('button',{name:'Got it',exact:true}).click();
  await expect(prompt).toHaveValue(draft);
  report.provider_setup_choices.push(id);
 }
 for(const task of['Create image','Create video','Deep research']){
  await page.getByRole('button',{name:'Add files and tools',exact:true}).click();
  await page.getByRole('menuitemradio',{name:task,exact:true}).click();
  await expect(model.locator('option[value^="setup-provider:"]')).toHaveCount(0);
 }
 expect(report.fixture_logins).toBe(1);expect(report.blocked_mutations).toBe(0);
 report.passed=true;report.draft_and_model_preserved=true;report.hosted_choices_text_only=true;
 await context.close();
}catch(error){
 // Playwright messages/call logs can contain authenticated headers. Never emit them.
 report.failure_class=error?.name??'Error';
}finally{
 await browser?.close();report.finished_at=new Date().toISOString();
 writeFileSync(path.join(output,'report.json'),JSON.stringify(report,null,2)+'\n',{mode:0o600,flag:'wx'});
}
console.log(JSON.stringify({passed:report.passed,provider_choices:report.provider_setup_choices.length,blocked_mutations:report.blocked_mutations}));
process.exitCode=report.passed?0:1;
