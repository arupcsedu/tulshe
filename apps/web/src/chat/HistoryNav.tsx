import {useMemo} from 'react';
import {Icon} from '../icons';
import {recentChats,type ChatSummary} from './types';
import './chat.css';

export default function HistoryNav({chats,activeChatID,selected=false,loading=false,disabled=false,onHistory,onOpen}:{chats:readonly ChatSummary[];activeChatID?:string|null;selected?:boolean;loading?:boolean;disabled?:boolean;onHistory:()=>void;onOpen:(id:string)=>void}){
 const recent=useMemo(()=>recentChats(chats),[chats]);
 return <div className="chat-history-navigation"><button type="button" aria-label="History" className={`nav-item ${selected?'selected':''}`} aria-current={selected?'page':undefined} onClick={onHistory} disabled={disabled}><Icon name="clock"/><span>History</span></button>
  {loading&&recent.length===0?<p className="chat-history-nav-status" role="status">Loading chats…</p>:recent.length>0?<ul className="chat-history-submenu" aria-label="Recent chats">{recent.map(chat=><li key={chat.id}><button type="button" dir="auto" className={activeChatID===chat.id?'selected':''} aria-current={activeChatID===chat.id?'page':undefined} title={chat.title} disabled={disabled} onClick={()=>onOpen(chat.id)}>{chat.title}</button></li>)}</ul>:null}
 </div>;
}
