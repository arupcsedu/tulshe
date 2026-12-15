import {useEffect,useId,useRef,useState,type KeyboardEvent,type ReactNode} from 'react';
import type {CreationType} from '../composer';
import {Icon} from '../icons';
import './ChatComposerBar.css';

export interface ChatComposerBarProps {
 group:CreationType;
 taskLabel:string;
 disabled:boolean;
 scopeKey:string;
 fileAllowed:boolean;
 fileDisabled:boolean;
 attachLabel:string;
 onAttach:()=>void;
 onModeChange:(type:CreationType)=>void;
 model:ReactNode;
 prompt:ReactNode;
 send:ReactNode;
}

const modes:{type:CreationType;label:string;icon:string}[]=[
 {type:'text',label:'Text',icon:'text'},
 {type:'image',label:'Create image',icon:'image'},
 {type:'video',label:'Create video',icon:'video'},
 {type:'research',label:'Deep research',icon:'research'},
 {type:'music',label:'Create music',icon:'music'},
];

/** A compact presentation layer; admission, routing and uploads stay in App. */
export default function ChatComposerBar({group,taskLabel,disabled,scopeKey,fileAllowed,fileDisabled,attachLabel,onAttach,onModeChange,model,prompt,send}:ChatComposerBarProps){
 const [open,setOpen]=useState(false);
 const root=useRef<HTMLDivElement>(null),trigger=useRef<HTMLButtonElement>(null),menu=useRef<HTMLDivElement>(null);
 const initialItem=useRef<'first'|'last'>('first');
 const menuID=useId();
 function close(returnFocus=false){setOpen(false);if(returnFocus)trigger.current?.focus();}
 function menuItems(){return Array.from(menu.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')??[]);}
 function reveal(position:'first'|'last'='first'){
  if(disabled)return;
  initialItem.current=position;setOpen(true);
 }
 useEffect(()=>{setOpen(false);},[disabled,scopeKey]);
 useEffect(()=>{
  if(!open)return;
  const items=menuItems();(initialItem.current==='last'?items.at(-1):items[0])?.focus();
  function outside(event:PointerEvent){if(event.target instanceof Node&&!menu.current?.contains(event.target)&&!trigger.current?.contains(event.target))setOpen(false);}
  function focusOutside(event:FocusEvent){if(event.target instanceof Node&&!menu.current?.contains(event.target)&&!trigger.current?.contains(event.target))setOpen(false);}
  document.addEventListener('pointerdown',outside,true);
  document.addEventListener('focusin',focusOutside,true);
  return()=>{document.removeEventListener('pointerdown',outside,true);document.removeEventListener('focusin',focusOutside,true);};
 },[open]);
 function menuKey(event:KeyboardEvent<HTMLDivElement>){
  if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close(true);return;}
  if(event.key==='Tab'){
   event.preventDefault();close(false);
   if(event.shiftKey){trigger.current?.focus();return;}
   // The next field is supplied by App; keep tab order independent of the
   // menu's transient DOM and do not move into an invisible menu item.
   const next=root.current?.querySelector<HTMLElement>('.chat-composer-prompt textarea:not(:disabled),.chat-composer-prompt input:not(:disabled),.chat-composer-model select:not(:disabled),.chat-composer-action button:not(:disabled)');
   (next??trigger.current)?.focus();return;
  }
  if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;
  event.preventDefault();const items=menuItems();if(!items.length)return;
  const index=items.indexOf(document.activeElement as HTMLButtonElement);
  const next=event.key==='Home'?0:event.key==='End'?items.length-1:event.key==='ArrowDown'?(index+1)%items.length:(index-1+items.length)%items.length;
  items[next]?.focus();
 }
 function choose(type:CreationType){if(disabled)return;close(false);onModeChange(type);}
 const task=modes.find(item=>item.type===group);
 return <div className="chat-composer-shell" ref={root} onBlur={event=>{if(event.relatedTarget instanceof Node&&!event.currentTarget.contains(event.relatedTarget))close(false);}}>
  {group!=='text'&&<div className="chat-composer-task"><span><Icon name={task?.icon??'spark'} size={16}/>{taskLabel}</span><button type="button" aria-label={`Remove ${taskLabel} task`} disabled={disabled} onClick={()=>choose('text')}><Icon name="close" size={15}/></button></div>}
  <div className="chat-composer-bar">
   <button ref={trigger} type="button" className="chat-composer-add" aria-label="Add files and tools" aria-haspopup="menu" aria-expanded={open} aria-controls={open?menuID:undefined} disabled={disabled} onClick={()=>open?close(false):reveal()} onKeyDown={event=>{if(event.key==='ArrowDown'||event.key==='ArrowUp'){event.preventDefault();reveal(event.key==='ArrowUp'?'last':'first');}else if(event.key==='Escape'&&open){event.preventDefault();close(true);}}}><Icon name="plus" size={27}/></button>
   <div className="chat-composer-prompt">{prompt}</div>
   <div className="chat-composer-model">{model}<span className="chat-composer-chevron"><Icon name="chevron" size={20}/></span></div>
   <div className="chat-composer-action">{send}</div>
  </div>
  {open&&<div className="chat-composer-menu" ref={menu} id={menuID} role="menu" aria-label="Creation tools" onKeyDown={menuKey}>
   <p className="chat-composer-menu-heading" aria-hidden="true">Create something</p>
   {modes.map(item=><button key={item.type} type="button" role="menuitemradio" aria-checked={group===item.type} tabIndex={-1} disabled={disabled} onClick={()=>choose(item.type)}><Icon name={item.icon} size={19}/><span>{item.label}</span>{group===item.type&&<Icon name="check" size={18}/>}</button>)}
   <div className="chat-composer-menu-divider" role="separator"/>
   <button type="button" role="menuitem" tabIndex={-1} disabled={disabled||fileDisabled||!fileAllowed} onClick={()=>{close(true);onAttach();}}><Icon name="paperclip" size={19}/><span>{fileAllowed?attachLabel:'Attach file'}{!fileAllowed&&<small>Choose a compatible task or model</small>}</span></button>
  </div>}
 </div>;
}
