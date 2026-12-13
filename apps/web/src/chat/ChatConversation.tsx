import type {ReactNode} from 'react';
import ChatTitle from './ChatTitle';
import type {ChatSummary,ChatTurn} from './types';
import './chat.css';

export default function ChatConversation({chat,turns,loading=false,writable=true,busy=false,onRename,onNewChat,renderAssistant}:{chat:ChatSummary|null;turns:readonly ChatTurn[];loading?:boolean;writable?:boolean;busy?:boolean;onRename?:(title:string)=>Promise<unknown>|unknown;onNewChat?:()=>void;renderAssistant?:(turn:ChatTurn)=>ReactNode}){
 return <section className="chat-conversation" aria-label="Chat conversation" aria-busy={loading}>
  <header className="chat-conversation-heading"><ChatTitle key={chat?.id??'new'} id={chat?.id??'new'} title={chat?.title??'New chat'} writable={writable&&!!chat} busy={busy} onRename={onRename}/>{onNewChat&&<button type="button" className="secondary-button" disabled={busy||!writable} onClick={onNewChat}>New chat</button>}</header>
  {loading?<p className="chat-loading" role="status">Opening conversation…</p>:turns.length===0?<div className="chat-welcome"><p className="chat-welcome-title">What would you like to create?</p><p>Ask a question, explore an idea, or make something new.</p></div>:<ol className="chat-messages" aria-label="Conversation messages">{turns.map(turn=><li key={turn.id} className="chat-turn">
   <article className="chat-message chat-message-user" aria-label={`Your message ${turn.ordinal}`}><span className="chat-message-speaker">You</span>{turn.content_state==='available'?<div dir="auto" className="chat-prompt">{turn.prompt}</div>:<p className="chat-content-unavailable">{turn.content_state==='expired'?'This message expired.':'This message was removed.'}</p>}</article>
   <article className="chat-message chat-message-assistant" aria-label={`Assistant response ${turn.ordinal}`}><span className="chat-message-speaker">Tulshe</span>{turn.content_state==='available'?(renderAssistant?.(turn)??<p className="chat-response-pending">{turn.job_id?'Loading response…':'Ready to continue when you are.'}</p>):<p className="chat-content-unavailable">The response is no longer available.</p>}</article>
  </li>)}</ol>}
 </section>;
}
