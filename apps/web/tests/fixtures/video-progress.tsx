import {useState} from 'react';
import {createRoot} from 'react-dom/client';
import JobProgress from '../../src/JobProgress';
import type {Job} from '../../src/types';
import '../../src/styles.css';
const startedAt=new Date(Date.now()-120000).toISOString();
function Fixture(){
 const [state,setState]=useState<Job['state']>('processing'),[native,setNative]=useState(false),[completed,setCompleted]=useState(8);
 const active=['queued','processing','validating'].includes(state);
 return <div className="main-shell" style={{margin:0,width:'100%'}}><main><h1>Owned circular video progress fixture</h1><p>All progress here is synthetic. No model or backend is contacted.</p><div className="settings-grid"><label>Fixture job state<select aria-label="Fixture job state" value={state} onChange={event=>setState(event.target.value as Job['state'])}>{['queued','processing','validating','completed','failed','cancelled','partial'].map(value=><option key={value}>{value}</option>)}</select></label><label><input type="checkbox" checked={native} onChange={event=>setNative(event.target.checked)}/>Native pass counts</label><label>Completed fixture passes<input aria-label="Completed fixture passes" type="number" min={0} max={80} value={completed} onChange={event=>setCompleted(Number(event.target.value))}/></label></div><JobProgress mode="video" state={state} active={active} value={native?{phase:state==='validating'?'encoding':'denoising',completed_units:completed,total_units:80}:undefined} startedAt={startedAt}/></main></div>;
}
createRoot(document.getElementById('root')!).render(<Fixture/>);
