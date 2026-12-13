export type ChatMemoryTier='short_term'|'intermediate'|'long_term';
export type ChatMode='text'|'music'|'image'|'video'|'research';
export type ChatScope={workspaceID:string;userID:string};
export type ChatSummary={id:string;workspace_id:string;user_id:string;project_id:string|null;title:string;
 title_source:'automatic'|'custom';created_at:string;updated_at:string;last_used_at:string;
 memory_tier:ChatMemoryTier;turn_count:number;revision:number};
export type ChatTurn={id:string;ordinal:number;prompt:string;mode:ChatMode;capability_id:string|null;
 job_id:string|null;created_at:string;content_state:'available'|'expired'|'removed'};
export type ChatDetail={chat:ChatSummary;turns:ChatTurn[]};
export type ChatPage={items:ChatSummary[];next_cursor:string|null;policy:Record<string,unknown>|null};
export const CHAT_TITLE_LIMIT=160;
const record=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const unicode=(v:string)=>Array.from(v).every(c=>{const n=c.codePointAt(0)!;return n<0xd800||n>0xdfff;});
const text=(v:unknown,max:number,min=0):v is string=>typeof v==='string'&&v.length<=max*2&&unicode(v)&&!v.includes('\0')&&Array.from(v).length>=min&&Array.from(v).length<=max;
const id=(v:unknown):v is string=>text(v,160,1)&&/^[A-Za-z0-9][A-Za-z0-9_.:-]*$/.test(v);
const stamp=(v:unknown):v is string=>text(v,64,1)&&Number.isFinite(Date.parse(v));
const integer=(v:unknown):v is number=>Number.isSafeInteger(v)&&Number(v)>=0;
const member=<T extends string>(v:unknown,values:readonly T[]):v is T=>typeof v==='string'&&values.includes(v as T);

/** Pick validated display fields; never trust a receipt from another account. */
export function parseChatSummary(value:unknown,scope:ChatScope):ChatSummary|null {
 if(!record(value)||!id(value.id)||!id(value.workspace_id)||!id(value.user_id)||
  value.workspace_id!==scope.workspaceID||value.user_id!==scope.userID||
  !(value.project_id===null||id(value.project_id))||!text(value.title,CHAT_TITLE_LIMIT,1)||
  !member(value.title_source,['automatic','custom'] as const)||!stamp(value.created_at)||!stamp(value.updated_at)||!stamp(value.last_used_at)||
  !member(value.memory_tier,['short_term','intermediate','long_term'] as const)||!integer(value.turn_count)||!integer(value.revision))return null;
 return {id:value.id,workspace_id:value.workspace_id,user_id:value.user_id,project_id:value.project_id,title:value.title,
  title_source:value.title_source,created_at:value.created_at,updated_at:value.updated_at,last_used_at:value.last_used_at,
  memory_tier:value.memory_tier,turn_count:value.turn_count,revision:value.revision};
}
export function parseChatTurn(value:unknown):ChatTurn|null {
 if(!record(value)||!id(value.id)||!integer(value.ordinal)||value.ordinal<1||!text(value.prompt,262144)||
  !member(value.mode,['text','music','image','video','research'] as const)||!(value.capability_id===null||id(value.capability_id))||
  !(value.job_id===null||id(value.job_id))||!stamp(value.created_at)||!member(value.content_state,['available','expired','removed'] as const))return null;
 return {id:value.id,ordinal:value.ordinal,prompt:value.content_state==='available'?value.prompt:'',mode:value.mode,
  capability_id:value.capability_id,job_id:value.job_id,created_at:value.created_at,content_state:value.content_state};
}
export function parseChatDetail(value:unknown,scope:ChatScope,expectedID?:string):ChatDetail|null {
 if(!record(value)||!Array.isArray(value.turns)||value.turns.length>10000)return null;
 const chat=parseChatSummary(value.chat,scope);if(!chat||(expectedID!==undefined&&chat.id!==expectedID))return null;
 const turns:ChatTurn[]=[],seen=new Set<string>();
 for(const raw of value.turns){const turn=parseChatTurn(raw);if(!turn||turn.ordinal<=(turns.at(-1)?.ordinal??0)||seen.has(turn.id))return null;seen.add(turn.id);turns.push(turn);}
 return {chat,turns};
}
export function parseChatPage(value:unknown,scope:ChatScope):ChatPage|null {
 if(!record(value)||!Array.isArray(value.items)||value.items.length>100||!(value.next_cursor===null||text(value.next_cursor,2048,1)))return null;
 const items:ChatSummary[]=[];
 for(const raw of value.items){const chat=parseChatSummary(raw,scope);if(!chat||items.some(old=>old.id===chat.id))return null;items.push(chat);}
 return {items,next_cursor:value.next_cursor,policy:record(value.policy)?{...value.policy}:null};
}
/** Reading this list never mutates last_used_at or the caller's array. */
export function recentChats(chats:readonly ChatSummary[],scope?:ChatScope):ChatSummary[] {
 const seen=new Set<string>();
 return chats.slice().sort((a,b)=>Date.parse(b.last_used_at)-Date.parse(a.last_used_at)||b.id.localeCompare(a.id))
  .filter(chat=>(!scope||(chat.workspace_id===scope.workspaceID&&chat.user_id===scope.userID))&&!seen.has(chat.id)&&!!seen.add(chat.id)).slice(0,7);
}
export const memoryTierLabel=(tier:ChatMemoryTier)=>({short_term:'Short term',intermediate:'Intermediate term',long_term:'Long term'})[tier];
export const memoryTierDescription=(tier:ChatMemoryTier)=>({short_term:'Used within the last 7 days.',intermediate:'Unused for more than 7 days.',long_term:'Unused for more than 15 days.'})[tier];
