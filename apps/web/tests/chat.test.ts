import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import ChatConversation from '../src/chat/ChatConversation';
import ChatHistoryPage from '../src/chat/ChatHistoryPage';
import HistoryNav from '../src/chat/HistoryNav';
import {memoryTierLabel,parseChatDetail,parseChatPage,parseChatSummary,parseChatTurn,recentChats,type ChatSummary,type ChatTurn} from '../src/chat/types';

const scope={workspaceID:'workspace_chat',userID:'user_chat'};
const NOW=Date.parse('2026-12-12T18:00:00Z');
const chat=(index=1,changes:Partial<ChatSummary>={}):ChatSummary=>({id:`chat_${index}`,workspace_id:scope.workspaceID,user_id:scope.userID,project_id:'project_chat',title:`Conversation ${index}.`,title_source:'automatic',created_at:'2026-12-01T00:00:00Z',updated_at:new Date(NOW-index*1000).toISOString(),last_used_at:new Date(NOW-index*1000).toISOString(),memory_tier:'short_term',turn_count:1,revision:0,...changes});
const turn=(changes:Partial<ChatTurn>={}):ChatTurn=>({id:'turn_1',ordinal:1,prompt:'Explain the tides. Then suggest an illustration.',mode:'text',capability_id:'text-qwen35-9b',job_id:'job_1',created_at:'2026-12-12T17:59:00Z',content_state:'available',...changes});
const html=(node:Parameters<typeof renderToStaticMarkup>[0])=>renderToStaticMarkup(node);

describe('private conversation receipts',()=>{
 it('picks only authenticated owner/workspace fields and returns independent objects',()=>{
  const raw={...chat(),internal_storage_path:'/must/not/display'};const parsed=parseChatSummary(raw,scope)!;
  expect(parsed).toEqual(chat());expect(parsed).not.toHaveProperty('internal_storage_path');raw.title='Changed';expect(parsed.title).toBe('Conversation 1.');
  expect(parseChatSummary(chat(1,{workspace_id:'foreign'}),scope)).toBeNull();expect(parseChatSummary(chat(1,{user_id:'other_user'}),scope)).toBeNull();
 });
 it.each([null,[],{},true,{...chat(),title:''},{...chat(),title:'x'.repeat(161)},{...chat(),title:'bad\0title'},
  {...chat(),title:'\ud800'},{...chat(),memory_tier:'cheap'},{...chat(),last_used_at:'not a date'},
  {...chat(),revision:-1},{...chat(),turn_count:1.5},{...chat(),id:'../private'}])('rejects malformed chat metadata %j',raw=>{
  expect(parseChatSummary(raw,scope)).toBeNull();
 });
 it('accepts Unicode titles and all three memory policies',()=>{
  for(const memory_tier of ['short_term','intermediate','long_term'] as const){expect(parseChatSummary(chat(1,{title:'বাংলায় নতুন আলোচনা। 🌙',memory_tier}),scope)?.memory_tier).toBe(memory_tier);expect(memoryTierLabel(memory_tier)).toBeTruthy();}
 });
 it('does not expose expired or removed prompt bytes',()=>{
  for(const content_state of ['expired','removed'] as const)expect(parseChatTurn(turn({prompt:'private original',content_state}))?.prompt).toBe('');
 });
 it('accepts the published long-context prompt bound without truncation',()=>{
  const prompt='x'.repeat(262144);expect(parseChatTurn(turn({prompt}))?.prompt).toBe(prompt);expect(parseChatTurn(turn({prompt:prompt+'x'}))).toBeNull();
 });
 it('requires ordered, unique turns bound to the requested conversation',()=>{
  const raw={chat:chat(),turns:[turn(),turn({id:'turn_2',ordinal:2,job_id:null})]};expect(parseChatDetail(raw,scope,'chat_1')?.turns).toHaveLength(2);
  expect(parseChatDetail(raw,scope,'chat_other')).toBeNull();expect(parseChatDetail({...raw,turns:[turn(),turn()]},scope)).toBeNull();
  expect(parseChatDetail({...raw,turns:[turn({ordinal:2}),turn({id:'turn_2',ordinal:1})]},scope)).toBeNull();
  expect(parseChatDetail({...raw,turns:[turn({job_id:'../../secret'})]},scope)).toBeNull();
 });
 it('rejects mixed-account lists, duplicate IDs and invalid cursors',()=>{
  expect(parseChatPage({items:[chat()],next_cursor:null,policy:{idle_days:7}},scope)?.items).toHaveLength(1);
  for(const raw of [{items:[chat(),chat()],next_cursor:null},{items:[chat(1,{user_id:'other'})],next_cursor:null},
   {items:[chat()],next_cursor:42},{items:[chat()],next_cursor:''}])expect(parseChatPage(raw,scope)).toBeNull();
 });
});

describe('chat history presentation and least recent use',()=>{
 it('shows at most seven newest unique chats without touching the input timestamps or order',()=>{
  const values=Array.from({length:12},(_,index)=>chat(12-index));const before=JSON.stringify(values);
  expect(recentChats(values).map(v=>v.id)).toEqual(['chat_1','chat_2','chat_3','chat_4','chat_5','chat_6','chat_7']);expect(JSON.stringify(values)).toBe(before);
 });
 it('keeps the newest repeated snapshot and filters account scope',()=>{
  const old=chat(1,{last_used_at:'2026-10-01T00:00:00Z'}),current=chat(1,{title:'Current title'});
  expect(recentChats([old,chat(2,{user_id:'other'}),current],scope)).toEqual([current]);
 });
 it('renders the History menu and seven title submenu items, with the selected chat marked',()=>{
  const output=html(createElement(HistoryNav,{chats:Array.from({length:10},(_,index)=>chat(index+1)),activeChatID:'chat_3',onHistory:()=>{},onOpen:()=>{}}));
  expect(output).toContain('History');expect(output).toContain('aria-label="Recent chats"');expect(output).toContain('Conversation 7.');expect(output).not.toContain('Conversation 8.');expect(output).toContain('aria-current="page"');expect(output).not.toContain('Chat ID');
 });
 it('renders all supplied chat IDs and storage tiers on the main History page',()=>{
  const output=html(createElement(ChatHistoryPage,{chats:[chat(1),chat(2,{memory_tier:'intermediate'}),chat(3,{memory_tier:'long_term'})],hasMore:true,onLoadMore:()=>{},onOpen:()=>{},onRename:()=>{},onDelete:()=>{}}));
  for(const value of ['chat_1','chat_2','chat_3','Short term','Intermediate term','Long term','Load more chats','Rename','Delete'])expect(output).toContain(value);
  expect(output).toContain('more than 7 days');expect(output).toContain('after 15 days');
 });
 it('keeps titles and prompt HTML as text and does not invent a response',()=>{
  const output=html(createElement(ChatConversation,{chat:chat(1,{title:'<img src=x onerror=alert(1)>'}),turns:[turn({prompt:'<script>private()</script>'})]}));
  expect(output).toContain('&lt;img');expect(output).toContain('&lt;script&gt;');expect(output).not.toContain('<script>');expect(output).toContain('Loading response…');
 });
 it('renders canonical multimodal job output only through its response slot',()=>{
  const output=html(createElement(ChatConversation,{chat:chat(),turns:[turn({mode:'video'})],renderAssistant:value=>createElement('p',{},`Native response for ${value.job_id}`)}));
  expect(output).toContain('Native response for job_1');expect(output).toContain('Your message 1');expect(output).toContain('Assistant response 1');
 });
 it('never calls the assistant slot or renders content after removal/expiry',()=>{
  let calls=0;const output=html(createElement(ChatConversation,{chat:chat(),turns:[turn({prompt:'secret prompt',content_state:'expired'})],renderAssistant:()=>{calls++;return createElement('p',{},'secret result');}}));
  expect(calls).toBe(0);expect(output).not.toContain('secret');expect(output).toContain('This message expired.');
 });
 it('renders a blank new chat without an invented ID and hides rename actions for a viewer',()=>{
  const output=html(createElement(ChatConversation,{chat:null,turns:[],onNewChat:()=>{}}));expect(output).toContain('New chat');expect(output).toContain('What would you like to create?');expect(output).not.toContain('Rename chat');
  const viewer=html(createElement(ChatHistoryPage,{chats:[chat()],writable:false,onOpen:()=>{},onRename:()=>{},onDelete:()=>{}}));expect(viewer).not.toContain('>Rename<');expect(viewer).not.toContain('>Delete<');
 });
});
