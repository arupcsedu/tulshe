import {useState} from 'react';
import {createRoot} from 'react-dom/client';
import ChatConversation from '../../src/chat/ChatConversation';
import ChatHistoryPage from '../../src/chat/ChatHistoryPage';
import HistoryNav from '../../src/chat/HistoryNav';
import type {ChatSummary,ChatTurn} from '../../src/chat/types';
import '../../src/styles.css';
const NOW=Date.now();
const initial:ChatSummary[]=Array.from({length:12},(_,index)=>({id:'chat_fixture_'+(index+1),user_id:'user_fixture',workspace_id:'workspace_fixture',project_id:'project_fixture',title:`Synthetic conversation ${index+1}.`,title_source:'automatic',created_at:new Date(NOW-40*86400000).toISOString(),updated_at:new Date(NOW-index*2*86400000).toISOString(),last_used_at:new Date(NOW-index*2*86400000).toISOString(),memory_tier:index>7?'long_term':index>3?'intermediate':'short_term',turn_count:1,revision:0}));
const turn=(id:string):ChatTurn=>({id:'turn_'+id,ordinal:1,prompt:id==='chat_fixture_2'?'Secret expired fixture prompt':'A synthetic opening prompt. More detail follows.',mode:'text',capability_id:'text-fixture',job_id:'job_'+id,created_at:new Date(NOW).toISOString(),content_state:id==='chat_fixture_2'?'expired':'available'});
function Fixture(){
 const [chats,setChats]=useState(initial),[active,setActive]=useState<string|null>(null),[history,setHistory]=useState(true),[readonly,setReadonly]=useState(false),[next,setNext]=useState(13);
 const open=(id:string)=>{setChats(values=>values.map(chat=>chat.id===id?{...chat,last_used_at:new Date().toISOString(),memory_tier:'short_term'}:chat));setActive(id);setHistory(false);};
 const fresh=()=>{const chat={...initial[0],id:'chat_fixture_'+next,title:'New chat',turn_count:0,last_used_at:new Date().toISOString()};setNext(value=>value+1);setChats(values=>[chat,...values]);setActive(chat.id);setHistory(false);};
 const rename=async(id:string,title:string)=>{setChats(values=>values.map(chat=>chat.id===id?{...chat,title,title_source:'custom'}:chat));};
 const current=chats.find(chat=>chat.id===active)??null;
 return <div className="app-shell"><aside className="sidebar"><p>Owned synthetic component fixture</p><label><input type="checkbox" checked={readonly} onChange={event=>setReadonly(event.target.checked)}/>Read-only fixture</label><HistoryNav chats={chats} activeChatID={active} selected={history} onHistory={()=>setHistory(true)} onOpen={open}/></aside><div className="main-shell"><main>{history?<ChatHistoryPage chats={chats} writable={!readonly} onOpen={open} onNewChat={fresh} onRename={rename} onDelete={async id=>{setChats(values=>values.filter(chat=>chat.id!==id));}}/>:<ChatConversation chat={current} turns={current?.turn_count?[turn(current.id)]:[]} writable={!readonly} onNewChat={fresh} onRename={title=>current&&rename(current.id,title)} renderAssistant={value=><p>{value.content_state==='available'?'Canonical synthetic response':'Secret expired fixture result'}</p>}/>}</main></div></div>;
}
createRoot(document.getElementById('root')!).render(<Fixture/>);
