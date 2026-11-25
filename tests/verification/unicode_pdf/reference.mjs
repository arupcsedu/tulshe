// Independent DOM shaping reference. Run only inside the reviewed CPU campaign.
import {readFileSync,writeFileSync,realpathSync} from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';
import {createRequire} from 'node:module';

if(process.env.TULSHE_UNICODE_PDF_EXECUTION_RELEASE!=='1')throw new Error('Explicit component release required');
const specPath=process.argv[2];
if(!specPath)throw new Error('An exact owned reference specification is required');
const spec=JSON.parse(readFileSync(specPath,'utf8'));
const root=path.resolve(spec.root),scratch=realpathSync(spec.scratch);
if(!/^\/dev\/shm\/qa-unicode-pdf-[0-9a-f]{24}$/.test(scratch))throw new Error('Invalid owned RAM directory');
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium}=require('playwright');
const fingerprint=raw=>createHash('sha256').update(raw).digest('hex');
const family=[];
const fontCss=Object.entries(spec.fonts).map(([role,row])=>{
 const raw=readFileSync(row.path);if(fingerprint(raw)!==row.sha256)throw new Error('Reference font changed');
 const name='Independent'+role;family.push(JSON.stringify(name));
 return `@font-face{font-family:${JSON.stringify(name)};src:url(data:font/ttf;base64,${raw.toString('base64')}) format('truetype');font-weight:400;font-style:normal;font-display:block}`;
}).join('\n');
const result={passed:false,unexpected_requests:[],vectors:[],fonts:spec.fonts,
 chromium_executable:realpathSync(chromium.executablePath()),
 chromium_executable_sha256:fingerprint(readFileSync(chromium.executablePath())),
 playwright_version:require('playwright/package.json').version};
let browser;
try{
 browser=await chromium.launch({headless:true});result.chromium_version=browser.version();
 const context=await browser.newContext({viewport:{width:2000,height:900},deviceScaleFactor:1});
 await context.route('**/*',async route=>{result.unexpected_requests.push(route.request().url());await route.abort('blockedbyclient');});
 const page=await context.newPage();page.setDefaultTimeout(15000);
 await page.setContent(`<html><head><style>${fontCss}\nhtml,body{margin:0;padding:0;background:white;color:black}#line{font-family:${family.join(',')};font-size:24px;font-weight:400;font-style:normal;font-kerning:normal;font-variant-ligatures:normal;text-rendering:geometricPrecision;line-height:70px;white-space:pre;width:2000px;height:70px;overflow:hidden}</style></head><body><div id="line"></div></body></html>`);
 // Compare unhinted vector advances; default screen rendering rounds them.
 result.text_rendering=await page.locator('#line').evaluate(node=>getComputedStyle(node).textRendering);
 if(result.text_rendering.toLowerCase()!=='geometricprecision')throw new Error('Vector-precision reference was not applied');
 await page.evaluate(()=>document.fonts.ready);
 for(let index=0;index<spec.vectors.length;index++){
  const [id,text]=spec.vectors[index];await page.locator('#line').evaluate((node,value)=>{node.textContent=value},text);
  await page.evaluate(()=>document.fonts.ready);
  const loaded=await page.evaluate(()=>['IndependentLatin','IndependentBengali'].every(name=>document.fonts.check(`24px "${name}"`)));
  if(!loaded)throw new Error('Pinned reference font failed to load');
  const target=path.join(scratch,`reference-${String(index+1).padStart(2,'0')}.png`);
  await page.locator('#line').screenshot({path:target,animations:'disabled'});
  result.vectors.push({id,path:target,sha256:fingerprint(readFileSync(target))});
 }
 if(result.unexpected_requests.length)throw new Error('The independent reference attempted network access');
 await context.close();result.passed=true;
}finally{
 if(browser)await browser.close();
 writeFileSync(spec.result,JSON.stringify(result,null,2)+'\n',{mode:0o600});
}
