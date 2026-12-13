import {request,requestContext} from '../api';
import {parseChatDetail,parseChatPage,parseChatSummary,parseChatTurn,type ChatDetail,type ChatMode,type ChatPage,type ChatScope,type ChatSummary,type ChatTurn} from './types';

const scope=():ChatScope=>{const current=requestContext();if(!current.userID||!current.workspaceID)throw new Error('Connect your workspace to use chat history.');return current;};
const path=(id:string)=>{if(!/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/.test(id))throw new Error('This conversation is unavailable.');return '/v1/chats/'+encodeURIComponent(id);};
const verified=<T>(value:T|null):T=>{if(value===null)throw new Error('The conversation could not be verified. Refresh chat history and try again.');return value;};
const key=(value:string)=>{if(!value||value.length>128)throw new Error('A stable request key is required.');return {'Idempotency-Key':value};};

/** No hidden retries. Only open() or appendTurn() may advance conversation LRU. */
export const chatAPI={
 async list({limit=30,cursor}:{limit?:number;cursor?:string|null}={}):Promise<ChatPage>{
  const expected=scope();if(!Number.isSafeInteger(limit)||limit<1||limit>100)throw new Error('Choose between 1 and 100 conversations.');
  const query=new URLSearchParams({limit:String(limit)});if(cursor)query.set('cursor',cursor);
  return verified(parseChatPage(await request('/v1/chats?'+query),expected));
 },
 async create(body:{project_id?:string}={},requestKey:string):Promise<ChatSummary>{
  const expected=scope();return verified(parseChatSummary(await request('/v1/chats',{method:'POST',headers:key(requestKey),body:JSON.stringify(body)}),expected));
 },
 async get(id:string):Promise<ChatDetail>{const expected=scope();return verified(parseChatDetail(await request(path(id)),expected,id));},
 async open(id:string):Promise<ChatDetail>{const expected=scope();return verified(parseChatDetail(await request(path(id)+'/open',{method:'POST'}),expected,id));},
 async rename(id:string,title:string):Promise<ChatSummary>{
  const expected=scope();const result=verified(parseChatSummary(await request(path(id),{method:'PATCH',body:JSON.stringify({title})}),expected));
  if(result.id!==id)throw new Error('The renamed conversation could not be verified.');return result;
 },
 async remove(id:string):Promise<void>{
  scope();const result=await request<{deleted?:unknown;id?:unknown}>(path(id),{method:'DELETE'});
  if(result?.deleted!==true||result.id!==id)throw new Error('The deleted conversation could not be verified.');
 },
 async appendTurn(id:string,body:{prompt:string;mode:ChatMode;capability_id?:string|null},requestKey:string):Promise<{chat:ChatSummary;turn:ChatTurn}>{
  const expected=scope();const result=await request<{chat?:unknown;turn?:unknown}>(path(id)+'/turns',{method:'POST',headers:key(requestKey),body:JSON.stringify(body)});
  const chat=verified(parseChatSummary(result?.chat,expected)),turn=verified(parseChatTurn(result?.turn));
  if(chat.id!==id)throw new Error('The conversation message could not be verified.');return {chat,turn};
 },
};
