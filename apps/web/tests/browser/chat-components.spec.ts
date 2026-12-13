import {expect,test,type Page} from '@playwright/test';
test.skip(process.env.TULSHE_CHAT_UI_REGRESSION!=='1','Run only with the explicit owned5196 chat lane.');
async function fixture(page:Page){
 const forbidden:string[]=[];
 await page.route('**/*',async route=>{const url=new URL(route.request().url());if(!['http:','https:'].includes(url.protocol))return route.continue();if(url.origin!=='http://127.0.0.1:5196'||url.pathname.startsWith('/v1/')){forbidden.push(route.request().method()+' '+url.pathname);return route.abort('blockedbyclient');}return route.continue();});
 await page.goto('/tests/fixtures/chat-components.html');await expect(page.getByRole('heading',{name:'History',exact:true})).toBeVisible();
 return forbidden;
}
test('History has seven recent titles, while the main page lists all IDs and reopens old chats',async({page})=>{
 const forbidden=await fixture(page);const recent=page.getByRole('list',{name:'Recent chats'});
 await expect(recent.getByRole('button')).toHaveCount(7);await expect(recent).not.toContainText('Synthetic conversation 8.');
 const all=page.getByRole('list',{name:'All chats'});await expect(all.getByRole('listitem')).toHaveCount(12);await expect(all).toContainText('chat_fixture_12');
 await all.getByRole('button',{name:/^Synthetic conversation 12\./}).click();
 await expect(page.getByRole('heading',{name:'Synthetic conversation 12.',exact:true})).toBeVisible();await expect(recent.getByRole('button',{name:'Synthetic conversation 12.',exact:true})).toHaveAttribute('aria-current','page');
 await expect(page.getByRole('region',{name:'Chat conversation'})).toContainText('Canonical synthetic response');expect(forbidden).toEqual([]);
});
test('renaming a chat keeps its ID and returns keyboard focus to the title action',async({page})=>{
 const forbidden=await fixture(page);await page.getByRole('list',{name:'Recent chats'}).getByRole('button',{name:'Synthetic conversation 1.',exact:true}).click();
 const rename=page.getByRole('button',{name:'Rename chat',exact:true});await rename.click();const input=page.getByLabel('Chat title',{exact:true});await expect(input).toBeFocused();await input.fill('বাংলায় চাঁদের আলোচনা।');await input.press('Enter');
 await expect(page.getByRole('heading',{name:'বাংলায় চাঁদের আলোচনা।',exact:true})).toBeVisible();await expect(rename).toBeFocused();
 await page.getByRole('button',{name:'History',exact:true}).click();const row=page.getByRole('list',{name:'All chats'}).getByRole('listitem').filter({has:page.getByRole('button',{name:/বাংলায় চাঁদের আলোচনা/})});await expect(row).toContainText('chat_fixture_1');
 expect(forbidden).toEqual([]);
});
test('new chats have separate IDs and expired content never reaches the assistant renderer',async({page})=>{
 const forbidden=await fixture(page);await page.getByRole('list',{name:'Recent chats'}).getByRole('button',{name:'Synthetic conversation 2.',exact:true}).click();
 await expect(page.getByRole('region',{name:'Chat conversation'})).toContainText('This message expired.');await expect(page.locator('body')).not.toContainText('Secret expired fixture');
 await page.getByRole('main').getByRole('button',{name:'New chat',exact:true}).click();await expect(page.getByRole('heading',{name:'New chat',exact:true})).toBeVisible();await expect(page.getByText('What would you like to create?',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'History',exact:true}).click();await expect(page.getByRole('list',{name:'All chats'})).toContainText('chat_fixture_13');
 await page.getByRole('main').getByRole('button',{name:'New chat',exact:true}).click();await page.getByRole('button',{name:'History',exact:true}).click();await expect(page.getByRole('list',{name:'All chats'})).toContainText('chat_fixture_14');expect(forbidden).toEqual([]);
});
test('rename validation, deletion confirmation and read-only controls remain explicit',async({page})=>{
 const forbidden=await fixture(page);const row=page.getByRole('list',{name:'All chats'}).getByRole('listitem').filter({has:page.getByRole('button',{name:/Synthetic conversation 3\./})});await row.getByRole('button',{name:'Rename Synthetic conversation 3.',exact:true}).click();await row.getByLabel('Chat title',{exact:true}).fill(' ');await expect(row.getByRole('button',{name:'Save title',exact:true})).toBeDisabled();await row.getByRole('button',{name:'Cancel',exact:true}).click();
 await row.getByRole('button',{name:'Delete Synthetic conversation 3.',exact:true}).click();await expect(row.getByText('Delete this conversation? This removes its chat history.',{exact:true})).toBeVisible();await row.getByRole('button',{name:'Keep chat',exact:true}).click();await expect(row).toContainText('chat_fixture_3');
 await row.getByRole('button',{name:'Delete Synthetic conversation 3.',exact:true}).click();await row.getByRole('button',{name:'Delete conversation',exact:true}).click();await expect(page.getByRole('list',{name:'All chats'})).not.toContainText('chat_fixture_3');
 await page.getByLabel('Read-only fixture',{exact:true}).check();await expect(page.getByRole('main').getByRole('button',{name:'New chat',exact:true})).toBeDisabled();await expect(page.getByRole('list',{name:'All chats'}).getByRole('button',{name:/^Rename /})).toHaveCount(0);expect(forbidden).toEqual([]);
});
