import {useEffect,useRef,useState} from 'react';
import {CHAT_TITLE_LIMIT} from './types';

/** A rename is explicit and does not count as opening a conversation. */
export default function ChatTitle({id,title,writable=true,busy=false,onRename}:{id:string;title:string;writable?:boolean;busy?:boolean;onRename?:(title:string)=>Promise<unknown>|unknown}){
 const [editing,setEditing]=useState(false),[value,setValue]=useState(title),[saving,setSaving]=useState(false),[error,setError]=useState('');
 const input=useRef<HTMLInputElement>(null),button=useRef<HTMLButtonElement>(null),owner=useRef(id),returnFocus=useRef(false);owner.current=id;
 const close=()=>{returnFocus.current=true;setEditing(false);};
 useEffect(()=>{setEditing(false);setValue(title);setError('');setSaving(false);},[id,title]);
 useEffect(()=>{if(editing){input.current?.focus();input.current?.select();}else if(returnFocus.current){returnFocus.current=false;button.current?.focus();}},[editing]);
 const invalid=!value.trim()||Array.from(value.trim()).length>CHAT_TITLE_LIMIT||value.includes('\0');
 async function save(){
  if(invalid||saving||busy||!onRename)return;
  const original=id;setSaving(true);setError('');
  try{await onRename(value.trim());if(owner.current===original)close();}
  catch{if(owner.current===original)setError('The chat could not be renamed. Try again.');}
  finally{if(owner.current===original)setSaving(false);}
 }
 return <div className="chat-title-control">{editing?<form onSubmit={event=>{event.preventDefault();void save();}}>
  <label htmlFor={`chat-title-${id}`}>Chat title</label><input ref={input} id={`chat-title-${id}`} value={value} disabled={busy||saving} onChange={event=>setValue(event.target.value)} aria-describedby={invalid?`chat-title-help-${id}`:undefined} onKeyDown={event=>{if(event.key==='Escape'&&!saving){event.preventDefault();close();setError('');}}}/>
  {invalid&&<span id={`chat-title-help-${id}`} className="chat-form-error">Enter 1–{CHAT_TITLE_LIMIT} characters.</span>}
  <div className="button-row"><button type="submit" className="secondary-button" disabled={invalid||busy||saving}>{saving?'Saving…':'Save title'}</button><button type="button" className="text-button" disabled={saving} onClick={()=>{close();setValue(title);setError('');}}>Cancel</button></div>
 </form>:<><h1 dir="auto">{title}</h1>{writable&&onRename&&<button ref={button} type="button" className="text-button" disabled={busy} onClick={()=>{setValue(title);setError('');setEditing(true);}}>Rename chat</button>}</>}{error&&<p role="alert" className="chat-form-error">{error}</p>}</div>;
}
