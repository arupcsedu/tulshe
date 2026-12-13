import {beforeEach,describe,expect,it,vi} from 'vitest';
const mocks=vi.hoisted(()=>({request:vi.fn(),context:{userID:'user_chat',workspaceID:'workspace_chat'}}));
vi.mock('../src/api',()=>({request:mocks.request,requestContext:()=>({...mocks.context})}));
import {chatAPI} from '../src/chat/api';

const summary={id:'chat_1',user_id:'user_chat',workspace_id:'workspace_chat',project_id:'project_1',title:'An opening question.',title_source:'automatic',created_at:'2026-12-12T00:00:00Z',updated_at:'2026-12-12T00:00:00Z',last_used_at:'2026-12-12T00:00:00Z',memory_tier:'short_term',turn_count:0,revision:0};
const turn={id:'turn_1',ordinal:1,prompt:'An opening question. Follow up.',mode:'text',job_id:null,capability_id:null,created_at:'2026-12-12T00:00:00Z',content_state:'available'};
beforeEach(()=>{mocks.request.mockReset();mocks.context.userID='user_chat';mocks.context.workspaceID='workspace_chat';});
describe('chat API intent and privacy boundary',()=>{
 it('keeps list and background detail reads separate from explicit open',async()=>{
  mocks.request.mockResolvedValueOnce({items:[summary],next_cursor:'opaque+cursor=',policy:{}}).mockResolvedValueOnce({chat:summary,turns:[]}).mockResolvedValueOnce({chat:summary,turns:[]});
  await chatAPI.list({limit:7,cursor:'before+this='});await chatAPI.get('chat_1');await chatAPI.open('chat_1');
  expect(mocks.request.mock.calls[0]).toEqual(['/v1/chats?limit=7&cursor=before%2Bthis%3D']);expect(mocks.request.mock.calls[1]).toEqual(['/v1/chats/chat_1']);expect(mocks.request.mock.calls[2]).toEqual(['/v1/chats/chat_1/open',{method:'POST'}]);
 });
 it('preserves caller idempotency keys without automatically repeating uncertain writes',async()=>{
  mocks.request.mockResolvedValueOnce(summary);await chatAPI.create({},'same-original-chat-key');
  expect(mocks.request.mock.calls[0]).toEqual(['/v1/chats',{method:'POST',headers:{'Idempotency-Key':'same-original-chat-key'},body:'{}'}]);
  mocks.request.mockRejectedValueOnce(new Error('Unknown acknowledgement'));
  await expect(chatAPI.create({},'same-original-chat-key')).rejects.toThrow('Unknown acknowledgement');expect(mocks.request).toHaveBeenCalledTimes(2);
 });
 it('renames with the exact title and rejects a receipt for another chat',async()=>{
  mocks.request.mockResolvedValueOnce({...summary,title:'Renamed',title_source:'custom'});expect((await chatAPI.rename('chat_1','Renamed')).title).toBe('Renamed');
  expect(mocks.request.mock.calls[0]).toEqual(['/v1/chats/chat_1',{method:'PATCH',body:'{"title":"Renamed"}'}]);
  mocks.request.mockResolvedValueOnce({...summary,id:'chat_other'});await expect(chatAPI.rename('chat_1','Renamed')).rejects.toThrow('could not be verified');
 });
 it('sends only a user turn and requires matching owner and chat receipts',async()=>{
  mocks.request.mockResolvedValueOnce({chat:{...summary,turn_count:1},turn});const body={prompt:turn.prompt,mode:'text' as const};
  expect((await chatAPI.appendTurn('chat_1',body,'original-turn-key')).turn.job_id).toBeNull();
  expect(mocks.request.mock.calls[0][1].headers).toEqual({'Idempotency-Key':'original-turn-key'});
  mocks.request.mockResolvedValueOnce({chat:{...summary,user_id:'other'},turn});await expect(chatAPI.appendTurn('chat_1',body,'original-turn-key')).rejects.toThrow('could not be verified');
 });
 it('does not hydrate an arbitrary path or accept another conversation on open',async()=>{
  await expect(chatAPI.open('../chat_1')).rejects.toThrow('unavailable');expect(mocks.request).not.toHaveBeenCalled();
  mocks.request.mockResolvedValueOnce({chat:{...summary,id:'chat_other'},turns:[]});await expect(chatAPI.open('chat_1')).rejects.toThrow('could not be verified');
 });
 it('deletes once and verifies the exact deletion identity',async()=>{
  mocks.request.mockResolvedValueOnce({deleted:true,id:'chat_1'});await chatAPI.remove('chat_1');expect(mocks.request).toHaveBeenCalledWith('/v1/chats/chat_1',{method:'DELETE'});
  mocks.request.mockResolvedValueOnce({deleted:true,id:'chat_other'});await expect(chatAPI.remove('chat_1')).rejects.toThrow('could not be verified');
 });
 it('requires an authenticated workspace and bounded page size',async()=>{
  mocks.context.userID='';await expect(chatAPI.list()).rejects.toThrow('Connect your workspace');expect(mocks.request).not.toHaveBeenCalled();
  mocks.context.userID='user_chat';await expect(chatAPI.list({limit:101})).rejects.toThrow('between 1 and 100');expect(mocks.request).not.toHaveBeenCalled();
 });
});
