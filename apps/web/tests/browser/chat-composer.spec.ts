/** Real App/UI with explicitly intercepted model/chat receipts; no service calls. */
import {expect, test, type Page} from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync} from 'node:fs';
import type {ChatSummary, ChatTurn} from '../../src/chat/types';

test.skip(process.env.TULSHE_CHAT_UI_REGRESSION !== '1', 'Use the owned 5196 chat lane.');
const WEB = 'http://127.0.0.1:5196';
const WORKSPACE = 'workspace_alpha';
const baseFeed = JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/capabilities.json', import.meta.url), 'utf8'));
const baseJob = JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/job.json', import.meta.url), 'utf8'));
const canonical = (value: any): any => Array.isArray(value) ? value.map(canonical) : value && typeof value === 'object'
  ? Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])])) : value;
const digest = (value: unknown) => createHash('sha256').update(JSON.stringify(canonical(value))).digest('hex');
const promptDigest = (value: string) => createHash('sha256').update(value).digest('hex');

function capability(id: string, name: string, mode: string, outputs: string[], overrides = {}) {
  return {...baseFeed.capabilities[0], id, name, model_id: id + '-model', release_id: id + '-release',
    mode, route: 'native-composer-test-' + id, environment_profile: 'gpu-staging', available: true,
    readiness: 'dev_ready', inputs: ['text'], outputs, auto_eligible: true, qualified: false,
    supports_reference_images: false, external: false, paid_only: false, price_credits: 20,
    parameters: {}, limits: {max_input_tokens: 8000, max_output_tokens: 2000}, ...overrides};
}

async function composerApp(page: Page, {holdQuote = false} = {}) {
  const text = capability('text-composer', 'Qwen text', 'text', ['text']);
  const secondText = capability('text-composer-explicit', 'Explicit text model', 'text', ['text']);
  const image = capability('image-composer', 'Image model', 'image', ['image']);
  const video = capability('video-composer', 'Video model', 'video', ['video'], {
    parameters: {duration_seconds: {type: 'integer', minimum: 1, maximum: 30, default: 5, title: 'Video duration (seconds)'}},
    limits: {max_input_tokens: 8000, max_output_tokens: 2000, max_duration_seconds: 30, min_duration_seconds: 1},
  });
  const music = capability('music-composer', 'Music model', 'song', ['audio'], {inputs: ['text', 'lyrics', 'style']});
  const brief = capability('research-composer-brief', 'Research brief model', 'research_brief', ['report']);
  const deep = capability('research-composer-deep', 'Deep research model', 'deep_research', ['report']);
  const capabilities = [text, secondText, image, video, music, brief, deep];
  const defaults = {text, image, video, music, research: brief};
  const autoRoutes = Object.entries(defaults).flatMap(([group, model]) => ['simple', 'standard', 'advanced'].map(difficulty => ({
    mode_group: group, task_type: group === 'music' ? 'song' : group, difficulty,
    capability_id: group === 'research' && difficulty === 'advanced' ? deep.id : model.id,
    available: true, reason: 'Synthetic UI routing only', limitation: null,
  })));
  const feed = {...baseFeed, capabilities, chat: {enabled: true, version: 'chat-v1'}, deployment_profile: 'two-a100',
    routing: {version: 'composer-test-v1', difficulty_levels: baseFeed.routing.difficulty_levels, auto_routes: autoRoutes}};
  const session = {user: {id: 'user_alice', name: 'Alice', email: 'composer-fixture@example.test'}, csrf_token: 'synthetic-composer-csrf',
    workspaces: [{id: WORKSPACE, name: 'Alpha', plan: 'pro', role: 'owner'}, {id: 'workspace_beta', name: 'Beta', plan: 'pro', role: 'owner'}]};
  const counts = {chat: 0, turn: 0, quote: 0, job: 0};
  const unexpected: string[] = [], quoteBodies: any[] = [];
  const quotes = new Map<string, any>(), jobs = new Map<string, any>();
  let chat: ChatSummary | null = null;
  const turns: ChatTurn[] = [];
  let releaseQuote = () => {};
  const pendingQuote = new Promise<void>(resolve => {releaseQuote = resolve;});

  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), method = req.method(), path = url.pathname;
    if (!['http:', 'https:'].includes(url.protocol)) return route.continue();
    if (url.origin !== WEB) {unexpected.push(method + ' foreign origin'); return route.abort('blockedbyclient');}
    if (!path.startsWith('/v1/')) return route.continue();
    const reply = (value: unknown, status = 200) => route.fulfill({status, contentType: 'application/json', body: JSON.stringify(value)});
    if (method === 'GET') {
      if (path === '/v1/auth/config') return reply({fixture_login_enabled: true});
      if (path === '/v1/me') return reply(session);
      if (path === '/v1/capabilities') return reply(feed);
      if (path === '/v1/billing/credits') return reply({workspace_id: WORKSPACE, available_credits: 50000, held_credits: 0});
      if (path === '/v1/notifications/unread-count') return reply({count: 0, unread_count: 0});
      if (path === '/v1/jobs') return reply({items: [...jobs.values()], next_cursor: null});
      if (path.startsWith('/v1/jobs/') && jobs.has(path.slice('/v1/jobs/'.length))) return reply(jobs.get(path.slice('/v1/jobs/'.length)));
      if (path === '/v1/chats') return reply({items: chat ? [chat] : [], next_cursor: null, policy: {short_term_idle_days: 7, long_term_idle_days: 15}});
      if (chat && path === '/v1/chats/' + chat.id) return reply({chat, turns});
      if (path === '/v1/projects') return reply({items: chat ? [{id: chat.project_id, workspace_id: WORKSPACE, name: chat.title, is_archived: false, created_at: chat.created_at}] : [], next_cursor: null});
      if (['/v1/assets/uploads', '/v1/notifications'].includes(path) || /^\/v1\/projects\/[^/]+\/assets$/.test(path)) return reply({items: [], next_cursor: null});
    }
    if (method === 'POST' && path === '/v1/chats') {
      counts.chat++;
      chat = {id: 'chat_' + '1'.repeat(32), workspace_id: WORKSPACE, user_id: session.user.id,
        project_id: 'project_composer', title: 'New chat', title_source: 'automatic', created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(), last_used_at: new Date().toISOString(), memory_tier: 'short_term', turn_count: 0, revision: 0};
      return reply(chat, 201);
    }
    if (chat && method === 'POST' && path === '/v1/chats/' + chat.id + '/turns') {
      counts.turn++;
      const body = req.postDataJSON();
      const turn = {id: 'turn_composer_' + counts.turn, ordinal: counts.turn, prompt: body.prompt, mode: body.mode,
        capability_id: body.capability_id, job_id: null, created_at: new Date().toISOString(), content_state: 'available'} as ChatTurn;
      turns.push(turn); chat.turn_count = turns.length; chat.title = body.prompt;
      return reply({chat, turn}, 201);
    }
    if (method === 'POST' && path === '/v1/quotes' && chat) {
      counts.quote++;
      const body = req.postDataJSON(); quoteBodies.push(body);
      if (holdQuote) await pendingQuote;
      const rule = autoRoutes.find(item => item.mode_group === body.mode_group && item.difficulty === body.difficulty)!;
      const selected = capabilities.find(item => item.id === (body.capability_id === 'auto' ? rule.capability_id : body.capability_id))!;
      const quote = {schema_version: '1.0.0', id: 'quote_composer_' + counts.quote, workspace_id: WORKSPACE,
        project_id: chat.project_id, capability_id: selected.id, model_id: selected.model_id, release_id: selected.release_id,
        route: selected.route, mode: selected.mode, input: body.input, parameters: body.parameters, limits: selected.limits,
        retention_days: selected.retention_days, max_credits: selected.price_credits, price_version: feed.price_version,
        cancel_terms: selected.cancel_terms, partial_terms: selected.partial_terms, expires_at: new Date(Date.now() + 600000).toISOString(),
        routing: {...rule, selection: body.selection, version: feed.routing.version},
        chat: {chat_id: chat.id, turn_id: body.chat_turn_id, prompt_sha256: promptDigest(body.input.prompt), request_sha256: digest(body)}};
      quotes.set(quote.id, quote); return reply(quote);
    }
    if (method === 'POST' && path === '/v1/jobs' && chat) {
      counts.job++;
      const quote = quotes.get(req.postDataJSON().quote_id)!;
      const turn = turns.find(item => item.id === quote.chat.turn_id)!;
      const job = {...baseJob, ...quote, id: 'job_composer_' + counts.job, quote_id: quote.id, chat_id: chat.id,
        chat_turn_id: turn.id, state: 'completed', output_text: 'Synthetic composer response',
        result: {text: 'Synthetic composer response', assets: [], provenance: {environment_profile: 'cpu-dev', synthetic: true}},
        created_at: new Date().toISOString(), updated_at: new Date().toISOString(), event_cursor: ''};
      turn.job_id = job.id; jobs.set(job.id, job); return reply(job, 202);
    }
    unexpected.push(method + ' ' + path);
    return reply({detail: {code: 'unexpected_fixture_request', message: 'Real service calls are forbidden.'}}, 418);
  });
  await page.goto(WEB);
  await expect(page.locator('.chat-composer-bar')).toBeVisible();
  await expect(page.getByLabel('Prompt', {exact: true})).toBeEnabled();
  await expect(page.getByLabel('Model', {exact: true})).toBeEnabled();
  return {counts, unexpected, quoteBodies, capabilities, jobs, finishQuote: releaseQuote};
}

async function choose(page: Page, label: string) {
  await page.getByRole('button', {name: 'Add files and tools', exact: true}).click();
  await page.getByRole('menuitemradio', {name: label, exact: true}).click();
}

async function modelValues(page: Page) {
  return page.getByLabel('Model', {exact: true}).locator('option').evaluateAll(options => options.map(option => (option as HTMLOptionElement).value));
}

test('default composer is one compact bar with a model pill and collapsed settings', async ({page}) => {
  const f = await composerApp(page);
  const bar = page.locator('.chat-composer-bar');
  await expect(page.getByLabel('Prompt', {exact: true})).toHaveAttribute('placeholder', 'Ask Tulshe');
  await expect(page.getByLabel('Creation type', {exact: true})).toHaveCount(0);
  await expect(page.getByLabel('Task difficulty', {exact: true})).not.toBeVisible();
  await expect(bar.getByLabel('Model', {exact: true})).toHaveValue('auto');
  await expect(bar.getByRole('button', {name: 'Send', exact: true})).toBeDisabled();
  const height = await bar.evaluate(element => element.getBoundingClientRect().height);
  expect(height).toBeLessThanOrEqual(115);
  expect(f.counts).toEqual({chat: 0, turn: 0, quote: 0, job: 0});
  mkdirSync('/raid/arup/tulshe/.data/chat-composer-20261214/screenshots', {recursive: true, mode: 0o700});
  await page.screenshot({path: '/raid/arup/tulshe/.data/chat-composer-20261214/screenshots/default.png', fullPage: true});
  await page.getByRole('button', {name: 'Add files and tools', exact: true}).click();
  await page.screenshot({path: '/raid/arup/tulshe/.data/chat-composer-20261214/screenshots/tools-menu.png', fullPage: true});
  expect(f.unexpected).toEqual([]);
});

test('tool choices preserve the draft, reset Auto and show only compatible models', async ({page}) => {
  const f = await composerApp(page), prompt = page.getByLabel('Prompt', {exact: true});
  await prompt.fill('Keep this scene while I choose a task.');
  await page.getByLabel('Model', {exact: true}).selectOption('text-composer-explicit');
  for (const [label, expected] of [['Create image', ['auto', 'image-composer']], ['Create video', ['auto', 'video-composer']],
      ['Deep research', ['auto', 'research-composer-brief', 'research-composer-deep']], ['Create music', ['auto', 'music-composer']]] as const) {
    await choose(page, label);
    await expect(page.getByLabel('Model', {exact: true})).toHaveValue('auto');
    expect(await modelValues(page)).toEqual([...expected]);
    await expect(prompt).toHaveValue('Keep this scene while I choose a task.');
    await expect(page.getByRole('menu')).toHaveCount(0);
  }
  await choose(page, 'Text');
  expect(await modelValues(page)).toEqual(['auto', 'text-composer', 'text-composer-explicit','setup-provider:openai','setup-provider:anthropic','setup-provider:google']);
  expect(f.counts.chat).toBe(0);
  expect(f.unexpected).toEqual([]);
});

test('Deep research submits the advanced research route instead of a brief or text request', async ({page}) => {
  const f = await composerApp(page);
  await choose(page, 'Deep research');
  await page.getByLabel('Prompt', {exact: true}).fill('Compare the evidence for two synthetic approaches.');
  await page.getByRole('main').getByRole('button', {name: 'Send', exact: true}).click();
  await expect.poll(() => f.counts.job).toBe(1);
  expect(f.quoteBodies[0]).toMatchObject({capability_id: 'auto', mode_group: 'research', task_type: 'research', difficulty: 'advanced'});
  expect([...f.jobs.values()][0]).toMatchObject({capability_id: 'research-composer-deep', mode: 'deep_research'});
  expect(f.counts).toEqual({chat: 1, turn: 1, quote: 1, job: 1});
  expect(f.unexpected).toEqual([]);
});

test('the model pill keeps an explicit model for the submitted text task', async ({page}) => {
  const f = await composerApp(page);
  await page.getByLabel('Model', {exact: true}).selectOption('text-composer-explicit');
  await page.getByLabel('Prompt', {exact: true}).fill('Use the model I selected.');
  await page.getByRole('main').getByRole('button', {name: 'Send', exact: true}).click();
  await expect.poll(() => f.counts.job).toBe(1);
  expect(f.quoteBodies[0]).toMatchObject({capability_id: 'text-composer-explicit', mode_group: 'text', task_type: 'text', selection: 'explicit'});
  expect([...f.jobs.values()][0]).toMatchObject({capability_id: 'text-composer-explicit', mode: 'text'});
  expect(f.unexpected).toEqual([]);
});

test('the tools menu supports keyboard selection, Escape, outside click and return to text', async ({page}) => {
  const f = await composerApp(page), add = page.getByRole('button', {name: 'Add files and tools', exact: true});
  await add.focus(); await page.keyboard.press('ArrowDown');
  await expect(page.getByRole('menu')).toBeVisible();
  await page.keyboard.press('End'); await page.keyboard.press('Home');
  await expect(page.getByRole('menuitemradio', {name: 'Text', exact: true})).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByRole('menuitemradio', {name: 'Create image', exact: true})).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu')).toHaveCount(0); await expect(add).toBeFocused();
  await add.click(); await page.getByLabel('Prompt', {exact: true}).click();
  await expect(page.getByRole('menu')).toHaveCount(0);
  await choose(page, 'Create image');
  await page.getByRole('button', {name: /Remove .* task/}).click();
  expect(await modelValues(page)).toEqual(['auto', 'text-composer', 'text-composer-explicit','setup-provider:openai','setup-provider:anthropic','setup-provider:google']);
  expect(f.counts.chat).toBe(0); expect(f.unexpected).toEqual([]);
});

test('an open tools menu closes when the workspace changes', async ({page}) => {
  const f = await composerApp(page);
  await page.getByRole('button', {name: 'Choose workspace', exact: true}).click();
  await page.getByRole('button', {name: 'Add files and tools', exact: true}).click();
  await page.getByLabel('Switch workspace', {exact: true}).selectOption('workspace_beta');
  await expect(page.getByRole('menu')).toHaveCount(0);
  await expect(page.getByLabel('Model', {exact: true})).toHaveValue('auto');
  expect(f.counts.chat).toBe(0); expect(f.unexpected).toEqual([]);
});

test('the composer locks tools and model choice during an admitted submission', async ({page}) => {
  const f = await composerApp(page, {holdQuote: true});
  try {
    await page.getByLabel('Prompt', {exact: true}).fill('Hold the synthetic quote while controls are checked.');
    await page.getByRole('main').getByRole('button', {name: 'Send', exact: true}).click();
    await expect.poll(() => f.counts.quote).toBe(1);
    await expect(page.getByRole('button', {name: 'Add files and tools', exact: true})).toBeDisabled();
    await expect(page.getByLabel('Model', {exact: true})).toBeDisabled();
  } finally {f.finishQuote();}
  await expect.poll(() => f.counts.job).toBe(1);
  expect(f.unexpected).toEqual([]);
});

test('Shift Enter and composition do not send, while Enter submits one chat turn', async ({page}) => {
  const f = await composerApp(page), prompt = page.getByLabel('Prompt', {exact: true});
  await prompt.fill('First line'); await prompt.press('Shift+Enter'); await prompt.type('Second line');
  await expect(prompt).toHaveValue('First line\nSecond line');
  await prompt.dispatchEvent('keydown', {key: 'Enter', code: 'Enter', isComposing: true});
  expect(f.counts.chat).toBe(0);
  await prompt.press('Enter');
  await expect.poll(() => f.counts.job).toBe(1);
  expect(f.counts).toEqual({chat: 1, turn: 1, quote: 1, job: 1}); expect(f.unexpected).toEqual([]);
});

test('the compact bar and its menu fit mobile and enlarged text without overflow', async ({page}) => {
  const pageErrors:string[]=[];page.on('pageerror',error=>pageErrors.push(error.message));
  await page.addInitScript(()=>{(window as any).__composerErrors=[];window.addEventListener('error',event=>(window as any).__composerErrors.push(event.message));});
  const f = await composerApp(page);
  await page.setViewportSize({width: 390, height: 844});
  await page.evaluate(() => {document.documentElement.dataset.textSize = 'large';});
  const prompt=page.getByLabel('Prompt', {exact: true});
  await prompt.fill('A long scene description. '.repeat(100));
  await expect.poll(()=>prompt.evaluate(element=>getComputedStyle(element).overflowY)).toBe('auto');
  await prompt.fill('A short prompt');
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole('button', {name: 'Add files and tools', exact: true}).click();
  const menu = await page.getByRole('menu').boundingBox();
  expect(menu).not.toBeNull(); expect(menu!.x).toBeGreaterThanOrEqual(0); expect(menu!.x + menu!.width).toBeLessThanOrEqual(390);
  const accessibility = await new AxeBuilder({page}).include('.simple-studio').withTags(['wcag2a', 'wcag2aa']).analyze();
  expect(accessibility.violations).toEqual([]);
  expect(pageErrors).toEqual([]);
  expect(await page.evaluate(()=>(window as any).__composerErrors)).toEqual([]);
  expect(f.unexpected).toEqual([]);
});

test('Attach file opens the real file picker and unsupported research attachments stay disabled', async ({page}) => {
  const f = await composerApp(page);
  await page.getByRole('button', {name: 'Add files and tools', exact: true}).click();
  const chooser = page.waitForEvent('filechooser');
  await page.getByRole('menuitem', {name: 'Attach file', exact: true}).click();
  const filePicker = await chooser;
  expect(await filePicker.isMultiple()).toBe(false);
  await expect(page.getByRole('menu')).toHaveCount(0);
  await choose(page, 'Deep research');
  await page.getByRole('button', {name: 'Add files and tools', exact: true}).click();
  await expect(page.getByRole('menuitem', {name: /^Attach file/})).toBeDisabled();
  expect(f.counts).toEqual({chat: 0, turn: 0, quote: 0, job: 0});
  expect(f.unexpected).toEqual([]);
});


test('invalid Unicode shows one warning and never starts a chat or generation', async ({page}) => {
  const f=await composerApp(page),prompt=page.getByLabel('Prompt',{exact:true});
  // Construct the invalid UTF-16 unit inside the browser; protocol strings
  // normalize a supplied lone surrogate before it reaches the textarea.
  await prompt.evaluate(element=>{Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value')!.set!.call(element,String.fromCharCode(0xd800));element.dispatchEvent(new Event('input',{bubbles:true}));});
  expect(await prompt.evaluate(element=>(element as HTMLTextAreaElement).value.charCodeAt(0))).toBe(0xd800);
  await expect(page.getByRole('alert')).toHaveCount(1);
  await expect(page.getByRole('alert')).toHaveText('Enter valid Unicode text.');
  await expect(page.getByRole('button',{name:'Send',exact:true})).toBeDisabled();
  expect(f.counts).toEqual({chat:0,turn:0,quote:0,job:0});
  await prompt.fill('A valid message.');
  await expect(page.getByRole('alert')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Send',exact:true})).toBeEnabled();
  expect(f.unexpected).toEqual([]);
});
