import ResourceReport from './ResourceReport';
import AccountCenter,{type AuthConfig} from './account/AccountCenter';
import ProjectDetail from './project/ProjectDetail';
import {useEffect,useRef,useState} from 'react';
import {api,request,apiURL,APIError,setSession as configureSession,setWorkspace as configureWorkspace,streamJob} from './api';
import {uploadFile,pendingUploads,synchronizePendingUploads,abortUpload,type PendingLocalUpload} from './uploads';
import {applyEvent,quoteExpired,safeSourceURL,stateCopy,terminal} from './state';
import {Icon} from './icons';
import {composerModel,creationType,restoreCreation,sameDisplayedTerms,supportsImageReferences,validateCreationParameters,imageInputError} from './composer';
import type {CreationType,Difficulty,PreparedCreation} from './composer';
import type {ArtifactManifest,Asset,Capabilities,Capability,CreditWallet,Job,Mode,Project,Quote,Session,Source} from './types';

type Section='create'|'projects'|'jobs'|'account';
type ModeGroup=CreationType;
const groups:{id:ModeGroup;label:string;icon:string;description:string}[]=[{id:'text',label:'Texts',icon:'text',description:'Give an idea its first words.'},{id:'music',label:'Music',icon:'music',description:'Find the sound of your next idea.'},{id:'image',label:'Images',icon:'image',description:'Give an idea a new shape.'},{id:'video',label:'Videos',icon:'video',description:'Move the story forward.'},{id:'research',label:'Research',icon:'research',description:'Follow a question somewhere useful.'}];
const modeGroup=creationType;
const credits=(n:number|undefined)=>new Intl.NumberFormat().format(n??0);
const date=(raw:string)=>new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}).format(new Date(raw));
const canCreate=(role?:string)=>!['viewer','billing_manager'].includes(role??'');
const labelFor=(c:Capability)=>c.name??c.model_id;
const downloadJSON=(data:unknown,filename:string)=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);};

function Dialog({title,children,onClose}:{title:string;children:React.ReactNode;onClose:()=>void}){
 const ref=useRef<HTMLDialogElement>(null);
 useEffect(()=>{const el=ref.current;const origin=document.activeElement as HTMLElement;el?.showModal();return ()=>{el?.close();origin?.focus();};},[]);
 return <dialog ref={ref} className="dialog" onCancel={e=>{e.preventDefault();onClose();}} aria-labelledby="dialog-title"><div className="dialog-header"><h2 id="dialog-title">{title}</h2><button className="icon-button" aria-label="Close dialog" onClick={onClose}><Icon name="close"/></button></div>{children}</dialog>;
}

export default function App(){
 const [session,setSession]=useState<Session|null>(null),[authConfig,setAuthConfig]=useState<AuthConfig|null>(null),[sessionChecked,setSessionChecked]=useState(false),[workspaceID,setWorkspaceID]=useState('');
 const [section,setSection]=useState<Section>('create'),[group,setGroup]=useState<ModeGroup>('text');
 const [capabilities,setCapabilities]=useState<Capability[]>([]),[capabilityID,setCapabilityID]=useState('auto');
 const [catalog,setCatalog]=useState<Capabilities|null>(null),[difficulty,setDifficulty]=useState<Difficulty>('standard');
 const [submissionPhase,setSubmissionPhase]=useState<PreparedCreation['phase']|null>(null);
 const [projects,setProjects]=useState<Project[]>([]),[projectID,setProjectID]=useState(''),[jobs,setJobs]=useState<Job[]>([]),[wallet,setWallet]=useState<CreditWallet|null>(null);
 const [pendingFiles,setPendingFiles]=useState<PendingLocalUpload[]>([]);
 const resumeFile=useRef<PendingLocalUpload|null>(null);
 const [lyrics,setLyrics]=useState(''),[style,setStyle]=useState('');
 const [prompt,setPrompt]=useState(''),[parameters,setParameters]=useState<Record<string,unknown>>({}),[attachments,setAttachments]=useState<Asset[]>([]),[uploadStatus,setUploadStatus]=useState(''),[missingAttachments,setMissingAttachments]=useState<string[]>([]);
 const [quote,setQuote]=useState<Quote|null>(null),[activeJob,setActiveJob]=useState<Job|null>(null),[source,setSource]=useState<Source|null>(null);
 const [busy,setBusy]=useState(''),[error,setError]=useState(''),[notice,setNotice]=useState(''),[connected,setConnected]=useState(true),[loginOpen,setLoginOpen]=useState(false),[workspaceOpen,setWorkspaceOpen]=useState(false),[projectName,setProjectName]=useState('');
 const [confirmDelete,setConfirmDelete]=useState(false),[cancelPending,setCancelPending]=useState(false),[routeVersion,setRouteVersion]=useState(0),[providerConsent,setProviderConsent]=useState(false);
 const promptRef=useRef<HTMLTextAreaElement>(null),fileRef=useRef<HTMLInputElement>(null),draftLoaded=useRef('');
 const preparedRef=useRef<PreparedCreation|null>(null),creatingRef=useRef(false),draftRevision=useRef(0);
 const scope=useRef(0);
 const workspace=session?.workspaces.find(w=>w.id===workspaceID);
 const eligible=capabilities.filter(c=>modeGroup(c.mode)===group);
 const modelChoice=composerModel(catalog,group,difficulty,capabilityID);
 const selected=modelChoice.capability;
 const submissionLocked=submissionPhase==='submitting'||submissionPhase==='uncertain';
 const composerLocked=!!busy||submissionLocked;
 const displayedModel=quote?capabilities.find(c=>c.id===quote.capability_id&&c.model_id===quote.model_id):selected;
 const displayedCredits=quote?.max_credits??selected?.price_credits;
 const available=selected && selected.available!==false && selected.readiness!=='blocked';
 const selectedProject=projects.find(p=>p.id===projectID);
 function navigate(next:Section,resourceID?:string){setSection(next);setRouteVersion(value=>value+1);window.history.pushState({},'',`#/${next}${resourceID?'/'+encodeURIComponent(resourceID):''}`);}
 function openSource(value:Source){setSource(value);if(activeJob)window.history.replaceState({},'',`#/jobs/${encodeURIComponent(activeJob.id)}/sources/${encodeURIComponent(value.id)}`);}
 function report(error:unknown){if(error instanceof APIError&&error.code==='workspace_access_removed'){scope.current+=1;configureWorkspace('');setWorkspaceID('');setCapabilities([]);setCatalog(null);setProjects([]);setJobs([]);setWallet(null);setActiveJob(null);setPrompt('');setLyrics('');setStyle('');setAttachments([]);setMissingAttachments([]);setPendingFiles([]);setUploadStatus('');setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setSource(null);setProviderConsent(false);api.me().then(value=>{acceptSession(value);setNotice('Workspace access was removed. Choose another workspace.');}).catch(report);setError('Workspace access was removed. Choose another workspace.');return;}if(error instanceof APIError && error.status===401){configureSession(null);scope.current+=1;setSession(null);setCapabilities([]);setCatalog(null);setProjects([]);setJobs([]);setWallet(null);setActiveJob(null);setPrompt('');setLyrics('');setStyle('');setAttachments([]);setMissingAttachments([]);setPendingFiles([]);setUploadStatus('');setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setSource(null);setProviderConsent(false);setNotice('Your session ended. Sign in to continue. Your draft is saved in this workspace.');}setError(error instanceof Error?error.message:'Something interrupted the request. Try again.');}
 function invalidateQuote(){
  draftRevision.current+=1;setQuote(null);preparedRef.current=null;setSubmissionPhase(null);
  if(session&&workspaceID)sessionStorage.removeItem(`tulshe:submission:${session.user.id}:${workspaceID}`);
 }
 async function loadWorkspace(){
  const generation=scope.current;
  const results=await Promise.all([api.capabilities(),api.projects(),api.jobs(),api.credits()]);
  if(generation!==scope.current)return;
  setCapabilities(results[0].capabilities);setCatalog(results[0]);setProjects(results[1].items);setJobs(results[2].items);setWallet(results[3]);
  setProjectID(current=>preparedRef.current?.quote.project_id??(results[1].items.some(p=>p.id===current)?current:results[1].items.find(project=>!project.is_archived)?.id??''));
 }
 function acceptSession(value:Session){setSession(value);configureSession(value);const id=value.workspaces[0]?.id??'';configureWorkspace(id);setWorkspaceID(id);setLoginOpen(false);setSessionChecked(true);setNotice('Workspace connected. Your work stays private.');}
 useEffect(()=>{request<AuthConfig>('/v1/auth/config').then(setAuthConfig).catch(()=>{});api.me().then(acceptSession).catch(()=>setSessionChecked(true));const hash=window.location.hash.split('/')[1] as Section;if(['create','projects','jobs','account'].includes(hash))setSection(hash);},[]);
 useEffect(()=>{const changed=()=>{setRouteVersion(v=>v+1);const page=window.location.hash.split('/')[1] as Section;if(['create','projects','jobs','account'].includes(page))setSection(page);};window.addEventListener('popstate',changed);window.addEventListener('hashchange',changed);return ()=>{window.removeEventListener('popstate',changed);window.removeEventListener('hashchange',changed);};},[]);
 useEffect(()=>{if(!session||!workspaceID||!capabilities.length)return;const route=window.location.hash.split('/');const id=route[2]?decodeURIComponent(route[2]):'';const generation=scope.current;if(route[1]==='jobs'&&id){api.job(id).then(job=>{if(generation!==scope.current)return;setActiveJob(job);setSection('jobs');if(route[3]==='sources'){const evidence=job.result?.report?.sources.find(s=>s.id===decodeURIComponent(route[4]??''));if(evidence)setSource(evidence);}}).catch(e=>{if(generation===scope.current)report(e);});}else if(route[1]==='projects'&&id){const project=projects.find(p=>p.id===id);if(project){setProjectID(id);setNotice(`Selected ${project.name}.`);}else setError('This project is unavailable in the selected workspace.');}},[routeVersion,workspaceID,session?.user.id,capabilities.length]);
 useEffect(()=>{
  if(!session||!workspaceID)return;
  scope.current+=1;configureWorkspace(workspaceID);draftRevision.current+=1;
  setCapabilities([]);setCatalog(null);setProjects([]);setJobs([]);setWallet(null);setActiveJob(null);setProjectID('');
  setAttachments([]);setMissingAttachments([]);setPendingFiles([]);resumeFile.current=null;setProviderConsent(false);setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setError('');
  const generation=scope.current;const key=`tulshe:draft:${session.user.id}:${workspaceID}`;draftLoaded.current='';
  try{
   const draft=JSON.parse(sessionStorage.getItem(key)??'{}');
   setProjectID(draft.projectID??'');setPrompt(draft.prompt??'');setLyrics(draft.lyrics??'');setStyle(draft.style??'');setGroup(draft.group==='audio'?'music':draft.group??'text');setParameters(draft.parameters??{});
   setDifficulty(['simple','standard','advanced'].includes(draft.difficulty)?draft.difficulty:'standard');setCapabilityID(draft.capabilityID??'auto');
   if(Array.isArray(draft.attachment_ids)){const ids=draft.attachment_ids.slice(0,20) as string[];setMissingAttachments(ids);Promise.allSettled(ids.map(id=>api.asset(id))).then(results=>{if(generation===scope.current&&draftLoaded.current===key){setAttachments(results.flatMap(result=>result.status==='fulfilled'?[result.value]:[]));setMissingAttachments(ids.filter((_,index)=>results[index].status!=='fulfilled'));}});}
   const prepared=restoreCreation(sessionStorage.getItem(`tulshe:submission:${session.user.id}:${workspaceID}`),workspaceID);
   if(prepared){
    preparedRef.current=prepared;setQuote(prepared.quote);setSubmissionPhase(prepared.phase);setPrompt(prepared.quote.input.prompt);
    setGroup(creationType(prepared.quote.mode));setProjectID(prepared.quote.project_id);
    setCapabilityID(prepared.quote.routing?.selection==='auto'?'auto':prepared.quote.capability_id);
    setDifficulty((prepared.quote.routing?.difficulty??'standard') as Difficulty);
    if(prepared.phase==='uncertain')setNotice('Recover your previous submission with Retry creation. It uses the same job request.');
   }
  }catch{setPrompt('');setParameters({});setCapabilityID('auto');setDifficulty('standard');}
  draftLoaded.current=key;loadWorkspace().catch(report);
  synchronizePendingUploads().then(value=>{if(generation===scope.current)setPendingFiles(value);}).catch(error=>{if(generation===scope.current)report(error);});
 },[workspaceID,session?.user.id]);
 useEffect(()=>{
  if(!session||!workspaceID)return;
  const key=`tulshe:draft:${session.user.id}:${workspaceID}`;
  if(draftLoaded.current===key)sessionStorage.setItem(key,JSON.stringify({prompt,lyrics,style,group,projectID,parameters,difficulty,capabilityID,attachment_ids:[...new Set([...attachments.map(asset=>asset.id),...missingAttachments])]}));
 },[prompt,lyrics,style,group,projectID,parameters,difficulty,capabilityID,attachments,missingAttachments,session?.user.id,workspaceID]);
 useEffect(()=>{if(!session||!workspaceID)return;const update=()=>setPendingFiles(pendingUploads());window.addEventListener('tulshe:uploads',update);return ()=>window.removeEventListener('tulshe:uploads',update);},[session?.user.id,workspaceID]);
 useEffect(()=>{if(!attachments.some(asset=>['uploading','scanning'].includes(asset.state)))return;const generation=scope.current;const timer=setInterval(()=>{Promise.allSettled(attachments.filter(asset=>['uploading','scanning'].includes(asset.state)).map(asset=>api.asset(asset.id))).then(results=>{if(generation!==scope.current)return;setAttachments(current=>current.map(asset=>results.find(result=>result.status==='fulfilled'&&result.value.id===asset.id)?.status==='fulfilled'?(results.find(result=>result.status==='fulfilled'&&result.value.id===asset.id) as PromiseFulfilledResult<Asset>).value:asset));});},2000);return ()=>clearInterval(timer);},[attachments,workspaceID]);
 useEffect(()=>{if(!activeJob || terminal(activeJob.state))return;const id=activeJob.id,generation=scope.current;let disposed=false;const controller=new AbortController();setConnected(true);
  const refresh=async()=>{try{const job=await api.job(id);if(disposed || generation!==scope.current)return;setActiveJob(job);setJobs(items=>[job,...items.filter(i=>i.id!==job.id)]);if(terminal(job.state)){setCancelPending(false);api.credits().then(w=>{if(!disposed)setWallet(w);}).catch(()=>{});}}catch(e){if(!disposed)report(e);}};
  streamJob(id,activeJob.event_cursor??'',event=>{if(generation!==scope.current || disposed)return;setActiveJob(current=>current?.id===id?applyEvent(current,event):current);},controller.signal).catch(()=>{if(!disposed)setConnected(false);});
  const poll=setInterval(refresh,1500);return ()=>{disposed=true;controller.abort();clearInterval(poll);};
 },[activeJob?.id,activeJob && terminal(activeJob.state),workspaceID]);
 useEffect(()=>{if(activeJob && terminal(activeJob.state)){const generation=scope.current;setCancelPending(false);api.job(activeJob.id).then(job=>{if(generation!==scope.current)return;setActiveJob(job);setJobs(items=>[job,...items.filter(i=>i.id!==job.id)]);}).catch(e=>{if(generation===scope.current)report(e);});api.credits().then(value=>{if(generation===scope.current)setWallet(value);}).catch(e=>{if(generation===scope.current)report(e);});}},[activeJob?.id,activeJob && terminal(activeJob.state)]);
 async function login(userID:string){setBusy('login');setError('');try{acceptSession(await api.login(userID));}catch(e){report(e);}finally{setBusy('');}}
 async function logout(){try{await api.logout();}catch(e){report(e);return;}configureSession(null);scope.current+=1;setSession(null);setCapabilities([]);setCatalog(null);setProjects([]);setJobs([]);setWallet(null);setActiveJob(null);setPrompt('');setLyrics('');setStyle('');setAttachments([]);setMissingAttachments([]);setPendingFiles([]);setUploadStatus('');setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setSource(null);setProviderConsent(false);setNotice('Signed out.');}
 async function createProject(name=projectName){if(!name.trim())return;setBusy('project');try{const project=await api.createProject(name.trim());setProjects(items=>[project,...items]);setProjectID(project.id);setProjectName('');setNotice('Project created.');}catch(e){report(e);}finally{setBusy('');}}
 async function create(){
  if(!session){setLoginOpen(true);return;}
  if(creatingRef.current||!prompt.trim())return;
  if(!preparedRef.current&&!selected)return;
  if(!preparedRef.current){const invalid=validateCreationParameters(selected,parameters)||(group==='image'?imageInputError(selected,attachments):null);if(invalid){setError(invalid);return;}}
  if(selected?.external&&!providerConsent&&!preparedRef.current){setError('Accept the provider handling terms to create with this model.');return;}
  const generation=scope.current,revision=draftRevision.current;
  const storageKey=`tulshe:submission:${session.user.id}:${workspaceID}`;
  const isCurrent=()=>scope.current===generation&&draftRevision.current===revision;
  let prepared=preparedRef.current;
  const remember=(value:PreparedCreation)=>{preparedRef.current=value;setSubmissionPhase(value.phase);sessionStorage.setItem(storageKey,JSON.stringify(value));};
  const clear=()=>{sessionStorage.removeItem(storageKey);if(isCurrent()){preparedRef.current=null;setSubmissionPhase(null);setQuote(null);}};
  creatingRef.current=true;setBusy('create');setError('');setNotice('');
  try{
   if(prepared?.phase==='ready'&&quoteExpired(prepared.quote)){clear();prepared=null;}
   if(!prepared){
    let id=projectID;
    if(!id){const project=await api.createProject(prompt.trim().split(/\s+/).slice(0,5).join(' '));if(!isCurrent())return;setProjects(items=>[project,...items]);setProjectID(project.id);id=project.id;}
    const consent=selected!.external?{accepted:providerConsent,provider:selected!.provider??'',region:String(selected!.provider_details?.region??''),policy_version:String(selected!.provider_details?.policy_version??''),retention_policy:String(selected!.provider_details?.retention??''),accepted_at:new Date().toISOString()}:undefined;
    const fresh=await api.quote(id,capabilityID,prompt,parameters,attachments.map(asset=>asset.id),consent,{mode_group:group,difficulty,selection:capabilityID==='auto'?'auto':'explicit'},{...(selected?.inputs?.includes('lyrics')?{lyrics}:{}),...(selected?.inputs?.includes('style')?{style}:{})});
    if(!isCurrent())return;
    if(quoteExpired(fresh))throw new APIError(409,'stale_quote','The price expired before creation. Your draft is saved; try Create again.');
    if(capabilityID!=='auto'&&(fresh.capability_id!==capabilityID||fresh.model_id!==selected!.model_id))throw new APIError(409,'model_changed','The selected model changed. Refresh the page and choose a model to continue. Your draft is saved.');
    prepared={quote:fresh,key:crypto.randomUUID(),phase:'ready'};remember(prepared);
    if(!sameDisplayedTerms(fresh,selected!,catalog?.price_version,catalog?.routing?.version)){
     setQuote(fresh);setNotice('The model or credit terms changed. The updated details are shown below. Click Create to use them.');return;
    }
   }
   if(!isCurrent())return;
   const latestWallet=wallet;
   const eligibleCredits=prepared.quote.funding_source==='paid'&&selected?.external?latestWallet?.paid_credits:latestWallet?.available_credits;
   if(prepared.phase==='ready'&&eligibleCredits!==undefined&&eligibleCredits<prepared.quote.max_credits){
    clear();throw new APIError(402,'insufficient_credits','This workspace has insufficient credits. Your draft is saved.');
   }
   prepared={...prepared,phase:'submitting'};remember(prepared);
   const job=await api.submit(prepared.quote.id,prepared.key);
   clear();if(!isCurrent())return;
   setActiveJob(job);navigate('jobs',job.id);setJobs(items=>[job,...items.filter(item=>item.id!==job.id)]);
   setNotice('Creation started. You can return to this job at any time.');
   api.credits().then(value=>{if(generation===scope.current)setWallet(value);}).catch(error=>{if(generation===scope.current)report(error);});
  }catch(error){
   if(prepared?.phase==='submitting'){
    const definite=error instanceof APIError&&error.status>=400&&error.status<500&&![401,403,408].includes(error.status);
    if(definite)clear();
    else{
     const uncertain:PreparedCreation={...prepared,phase:'uncertain'};sessionStorage.setItem(storageKey,JSON.stringify(uncertain));
     if(isCurrent()){preparedRef.current=uncertain;setQuote(uncertain.quote);setSubmissionPhase('uncertain');}
    }
   }
   if(!isCurrent())return;
   if(prepared?.phase==='submitting'&&!(error instanceof APIError))setError('Connection interrupted. Retry creation to recover the same job without a second charge.');
   else report(error);
  }finally{creatingRef.current=false;if(generation===scope.current)setBusy('');else setBusy(value=>value==='create'?'':value);}
 }
 async function cancel(stop=false){if(!activeJob)return;setCancelPending(true);try{setActiveJob(await (stop?api.stop(activeJob.id):api.cancel(activeJob.id)));setNotice(stop?'Stop requested. Saving the available text.':'Cancellation requested. Waiting for the server.');}catch(e){report(e);setCancelPending(false);}}
 async function attach(file?:File){
  if(!file)return;
  if(group==='image'&&(!supportsImageReferences(selected)||!['image/png','image/jpeg'].includes(file.type))){setError('This route does not accept that reference image. Use a compatible text-to-image prompt.');return;}
  const generation=scope.current;setError('');
  try{
   let id=resumeFile.current?.reservation.asset.project_id??projectID;
   if(!id){const project=await api.createProject('Untitled creation');if(generation!==scope.current)return;setProjects(items=>[project,...items]);setProjectID(project.id);id=project.id;}
   const asset=await uploadFile(file,id,status=>{if(generation===scope.current)setUploadStatus(status);},catalog?.uploads,resumeFile.current??undefined);
   if(generation!==scope.current)return;setAttachments(items=>[...items.filter(item=>item.id!==asset.id),asset]);invalidateQuote();
  }catch(error){if(generation===scope.current){if(error instanceof APIError&&error.code==='upload_aborted')setNotice('Upload cancelled. Your prompt is preserved.');else report(error);}}
  finally{if(generation===scope.current){setUploadStatus('');setPendingFiles(pendingUploads());resumeFile.current=null;if(fileRef.current)fileRef.current.value='';}}
 }
 function chooseGroup(value:ModeGroup){setProviderConsent(false);setGroup(value);setCapabilityID('auto');setParameters({});invalidateQuote();promptRef.current?.focus();}
 async function openJob(job:Job){setBusy('job');setError('');try{setActiveJob(await api.job(job.id));navigate('jobs',job.id);}catch(e){report(e);}finally{setBusy('');}}
 async function openDownload(asset:ArtifactManifest){try{const result=await api.assetLink(asset.asset_id);const safe=safeSourceURL(new URL(result.url,location.origin).href);if(safe)window.open(safe,'_blank','noopener,noreferrer');}catch(e){report(e);}}
 return <div className="app-shell"><a className="skip-link" href="#main-content">Skip to content</a>
  <aside className="sidebar" aria-label="Primary navigation"><a href="#/create" className="brand" onClick={()=>navigate('create')} aria-label="Tulshe home"><span className="brand-mark">t<span>✳</span></span><span>tulshe<span className="brand-dot">.</span></span></a>
   <button className="workspace-control" aria-label="Choose workspace" aria-expanded={workspaceOpen} onClick={()=>session?setWorkspaceOpen(!workspaceOpen):setLoginOpen(!loginOpen)}><span className="workspace-avatar">{workspace?.name?.slice(0,1)??'Y'}</span><span><strong>{workspace?.name??'Your workspace'}</strong><small>{session?(workspace?.role??'Personal workspace'):'Connect to get started'}</small></span><Icon name="chevron" size={16}/></button>
   {session && workspaceOpen && <div className="workspace-menu"><label htmlFor="workspace-selector">Switch workspace</label><select id="workspace-selector" autoFocus value={workspaceID} onChange={e=>{setWorkspaceID(e.target.value);setWorkspaceOpen(false);}}>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></div>}
   <div className="nav-caption">WORKSPACE</div><nav>{[{id:'create',label:'Create',icon:'spark'},{id:'projects',label:'Projects',icon:'folder'},{id:'jobs',label:'Jobs',icon:'jobs'},{id:'account',label:'Account',icon:'account'}].map(item=><button key={item.id} aria-label={item.label} className={`nav-item ${section===item.id?'selected':''}`} aria-current={section===item.id?'page':undefined} onClick={()=>navigate(item.id as Section)}><Icon name={item.icon}/><span>{item.label}</span>{item.id==='jobs' && jobs.filter(j=>!terminal(j.state)).length>0 && <span className="count">{jobs.filter(j=>!terminal(j.state)).length}</span>}</button>)}</nav>
   <div className="sidebar-bottom"><div className="credit-card"><span className="credit-card-title"><Icon name="spark" size={15}/> Room to create</span><strong>{wallet?credits(wallet.available_credits):'—'}<span> credits available</span></strong><button onClick={()=>navigate('account')}>View balance <Icon name="arrow" size={15}/></button></div><div className="environment"><span className="status-dot"/> Local development <span className="tooltip" title="Local and staging routes display their current readiness and provenance."><Icon name="info" size={14}/></span></div><button className="profile" aria-label={session?'Account settings':'Connect account'} onClick={()=>session?navigate('account'):setLoginOpen(!loginOpen)}><span className="user-avatar">{session?.user.name?.slice(0,1)??'A'}</span><span><strong>{session?.user.name??'Welcome to Tulshe'}</strong><small>{session?'Account settings':'Sign in to your workspace'}</small></span><Icon name="chevron" size={16}/></button></div>
  </aside>
  <div className="main-shell"><header className="topbar"><div className="breadcrumb">Workspace <span>/</span> <strong>{section.slice(0,1).toUpperCase()+section.slice(1)}</strong></div><div className="topbar-right"><span className="private-label"><span className="status-dot"/> Private by default</span>{session?<button className="subtle-button" onClick={logout}>Sign out <Icon name="logout" size={15}/></button>:<button className="subtle-button" onClick={()=>setLoginOpen(!loginOpen)}>Connect workspace <Icon name="arrow" size={15}/></button>}</div></header>
   <main id="main-content" tabIndex={-1}><div aria-live="polite" className="sr-only">{notice}</div>{error && <div className="alert" role="alert"><Icon name="info"/><span>{error}</span><button onClick={()=>setError('')} aria-label="Dismiss error"><Icon name="close" size={16}/></button></div>}
    {!session && sessionChecked && loginOpen && <section className="connect-panel" aria-labelledby="connect-heading"><div><span className="eyebrow">{authConfig?.fixture_login_enabled?'LOCAL FIXTURE ACCOUNTS':'YOUR ACCOUNT'}</span><h2 id="connect-heading">A workspace for what comes next.</h2><p>Sign in to access your projects, creations and shared history.</p></div>{authConfig?.oidc_enabled&&<a className="primary-button" href={apiURL(authConfig.web_sign_in_url+'?return_to='+encodeURIComponent(location.pathname+location.hash))}>Sign in with identity provider</a>}{authConfig?.fixture_login_enabled&&<div className="account-options"><button disabled={!!busy} onClick={()=>login('user_alice')}>Alice <span>Owner · Alpha</span><Icon name="arrow" size={18}/></button><button disabled={!!busy} onClick={()=>login('user_bob')}>Bob <span>Owner · Beta</span><Icon name="arrow" size={18}/></button><button disabled={!!busy} onClick={()=>login('user_viewer')}>Viewer <span>Read only · Alpha</span><Icon name="arrow" size={18}/></button></div>}</section>}
    {session&&!workspaceID&&<section className="panel"><h2>Create your workspace</h2><form className="new-project-form" onSubmit={async event=>{event.preventDefault();try{await request('/v1/workspaces',{method:'POST',body:JSON.stringify({name:projectName.trim()})});acceptSession(await api.me());setProjectName('');}catch(error){report(error);}}}><label>Workspace name<input value={projectName} maxLength={160} onChange={event=>setProjectName(event.target.value)}/></label><button className="primary-button" disabled={!projectName.trim()}>Create workspace</button></form></section>}{section==='create' && <>
     <section className="page-heading simple-heading"><h1>Start with an idea.</h1><p>Choose a task, write a prompt, and create.</p></section>
     <section className="studio simple-studio" aria-label="Creation studio" onDragOver={event=>{if(!composerLocked&&canCreate(workspace?.role)&&(group!=='image'||supportsImageReferences(selected)))event.preventDefault();}} onDrop={event=>{event.preventDefault();if(composerLocked||!session||!!uploadStatus||!canCreate(workspace?.role))return;if(event.dataTransfer.files.length!==1){setError('Add one file at a time so each upload can be checked and resumed.');return;}attach(event.dataTransfer.files[0]);}}>
      <div className="studio-controls">
       <label className="studio-control"><span>Task</span><select aria-label="Creation type" value={group} disabled={composerLocked} onChange={e=>chooseGroup(e.target.value as ModeGroup)}>{groups.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
       <label className="studio-control model-control"><span>Model</span><select aria-label="Model" value={capabilityID} disabled={composerLocked||!session||!eligible.length} onChange={e=>{setCapabilityID(e.target.value);setProviderConsent(false);setParameters({});invalidateQuote();}}><option value="auto">Auto</option>{eligible.map(model=><option key={model.id} value={model.id} disabled={model.available===false||model.readiness==='blocked'}>{labelFor(model)}{model.available===false||model.readiness==='blocked'?' · unavailable':''}</option>)}</select></label>
       <label className="studio-control"><span>Difficulty</span><select aria-label="Task difficulty" value={difficulty} disabled={composerLocked} onChange={e=>{setDifficulty(e.target.value as Difficulty);setParameters({});invalidateQuote();}}>{(catalog?.routing?.difficulty_levels??[{id:'simple',label:'Simple'},{id:'standard',label:'Standard'},{id:'advanced',label:'Advanced'}]).map(level=><option key={level.id} value={level.id}>{level.label}</option>)}</select></label>
      </div>
      <div className="composer">
       <label htmlFor="prompt" className="prompt-label">Prompt</label>
       <textarea ref={promptRef} id="prompt" dir="auto" maxLength={32000} disabled={composerLocked} placeholder={group==='research'?'What would you like to research?':group==='music'?'Describe the sound, speech or music you want…':group==='image'?'Describe the image you want to create…':group==='video'?'Describe the video you want to make…':'What would you like to write?'} value={prompt} onChange={e=>{setPrompt(e.target.value);invalidateQuote();}} aria-describedby="prompt-help"/>
       {selected?.inputs?.includes('lyrics')&&<label className="song-input">Lyrics(optional; leave blank for instrumental)<textarea aria-label="Song lyrics" disabled={composerLocked} maxLength={8000} value={lyrics} onChange={event=>{setLyrics(event.target.value);invalidateQuote();}}/></label>}
       {selected?.inputs?.includes('style')&&<label className="song-input">Musical style(optional)<input aria-label="Musical style" disabled={composerLocked} maxLength={500} value={style} onChange={event=>{setStyle(event.target.value);invalidateQuote();}}/></label>}
       {selected?.inputs?.includes('lyrics')&&<p className="song-input-note">{lyrics.trim()?'Your lyrics will be sent to this music model.':'Blank lyrics creates instrumental music.'}</p>}
       {group==='music'&&(lyrics||style)&&!selected?.inputs?.includes('lyrics')&&!selected?.inputs?.includes('style')&&<p className="song-input-note">This model uses your prompt. Saved lyrics and musical style are retained for compatible models and are excluded here.</p>}
       <div className="attachments">{attachments.map(asset=><span className="attachment" key={asset.id}><Icon name="paperclip" size={14}/>{asset.filename??asset.id.slice(0,12)} · {asset.state}{asset.rejection_reason?` · ${asset.rejection_reason}`:''}<button disabled={composerLocked} aria-label="Remove attachment" onClick={()=>{setAttachments(items=>items.filter(a=>a.id!==asset.id));invalidateQuote();}}><Icon name="close" size={13}/></button></span>)}{missingAttachments.map(id=><span className="attachment" key={id}>Attachment unavailable · {id}<button disabled={composerLocked} onClick={()=>{setMissingAttachments(items=>items.filter(item=>item!==id));invalidateQuote();}}>Remove unavailable attachment</button></span>)}{uploadStatus&&<span role="status" className="attachment">{uploadStatus}…</span>}</div>
       {pendingFiles.length>0&&<div className="pending-uploads" aria-label="Unfinished uploads">{pendingFiles.map(item=><div key={item.reservation.asset.id}><span>{item.reservation.asset.filename} · upload paused</span><button className="text-button" disabled={composerLocked||!!uploadStatus||!canCreate(workspace?.role)} onClick={()=>{resumeFile.current=item;setProjectID(item.reservation.asset.project_id);fileRef.current?.click();}}>Choose original file to resume</button><button className="text-button" disabled={composerLocked||!canCreate(workspace?.role)} onClick={async()=>{try{await abortUpload(item);setPendingFiles(pendingUploads());}catch(error){report(error);}}}>Cancel upload</button></div>)}</div>}
       <div className="composer-toolbar">
        <div className="composer-options" hidden={group==='image'&&!supportsImageReferences(selected)}><input ref={fileRef} aria-label="Attach a file" accept={catalog?.uploads?.allowed_mime_types.join(',')} type="file" className="sr-only" tabIndex={-1} onChange={e=>attach(e.target.files?.[0])}/><button className="icon-button" disabled={composerLocked||!session||!!uploadStatus||!canCreate(workspace?.role)} onClick={()=>fileRef.current?.click()} aria-label="Attach file"><Icon name="paperclip"/></button><span className="attach-label">Add a file</span></div>
        <button className="primary-button" disabled={!!busy||!!uploadStatus||!prompt.trim()||(!!session&&(!canCreate(workspace?.role)||(!preparedRef.current&&(!available||selectedProject?.is_archived||(selected?.external&&!providerConsent)))))||(missingAttachments.length>0||attachments.some(asset=>asset.state!=='ready'||asset.project_id!==projectID))} onClick={create}>{busy==='create'?'Creating…':session?submissionPhase==='uncertain'?'Retry creation':'Create':'Connect to create'}<Icon name="arrow" size={18}/></button>
       </div>
      </div>
      <div className="creation-details" role="region" aria-label="Creation details" aria-live="polite">
       <p id="prompt-help">{displayedCredits!==undefined?<><strong>{credits(displayedCredits)} credits maximum</strong><span> · {selected?.external?'Purchased credits only':'Uses workspace credits'}</span></>:session?(catalog?'No compatible model is available.':'Loading the automatic model…'):'Connect your workspace to start.'}</p>
       {displayedModel&&<p>{capabilityID==='auto'?'Auto selected':'Selected model'}: <strong>{labelFor(displayedModel)}</strong>{!displayedModel.qualified&&<span className="fixture-badge">{displayedModel.route.includes('fixture')?'Local fixture':'Unqualified route'}</span>}</p>}
       {quote&&!displayedModel&&<p>Selected model: {quote.model_id}</p>}
       {selected?.limitation&&<p>{selected.limitation}</p>}{(quote?.data_handling_terms??selected?.data_handling_terms)&&<p className="data-handling-terms">{quote?.data_handling_terms??selected?.data_handling_terms}</p>}{capabilityID==='auto'&&modelChoice.route?.available===false&&<p className="inline-error">{modelChoice.route.reason}</p>}
       {capabilityID==='auto'&&difficulty==='advanced'&&modelChoice.route?.limitation&&<p>{modelChoice.route.limitation}</p>}
       {attachments.some(asset=>asset.project_id!==projectID)&&<p className="inline-error">An attachment belongs to a different project. Return to its project or remove it before creating.</p>}{group==='image'&&imageInputError(selected,attachments)&&<p className="inline-error">{imageInputError(selected,attachments)}</p>}
       {submissionPhase==='uncertain'&&<p className="composer-message">Your submission may already be running. Retry creation to recover the same job.</p>}
       {quote&&submissionPhase==='ready'&&notice&&<p className="composer-message">{notice}</p>}
      </div>
      {selected?.external&&<fieldset className="provider-consent"><legend>Provider handling</legend><p>{String(selected.provider_details?.name??selected.provider)} · {String(selected.provider_details?.region??'Destination unavailable')}</p><p>{String(selected.provider_details?.retention??'Retention terms unavailable')}</p><label><input type="checkbox" checked={providerConsent} disabled={composerLocked} onChange={e=>{setProviderConsent(e.target.checked);invalidateQuote();}}/> Allow this provider to receive the prompt and approved assets for this job.</label></fieldset>}
      {session&&<details className="advanced-options"><summary>Options and details</summary>
       <div className="settings-grid"><label>Save to project<select aria-label="Save to project" value={projectID} disabled={composerLocked} onChange={e=>{setProjectID(e.target.value);invalidateQuote();}}><option value="">New project</option>{projects.map(project=><option key={project.id} value={project.id}>{project.name}</option>)}</select></label>
        {selected&&Object.entries(selected.parameters??{}).map(([key,value])=>{const spec=typeof value==='object'&&value!==null?value as Record<string,unknown>:{};const options=spec.enum as string[]|undefined;return <label key={key}>{String(spec.title??key.replaceAll('_',' '))}{options?<select disabled={composerLocked} value={String(parameters[key]??spec.default??options[0])} onChange={e=>{setParameters(p=>({...p,[key]:e.target.value}));invalidateQuote();}}>{options.map(option=><option key={option}>{option}</option>)}</select>:<input disabled={composerLocked} type={spec.type==='integer'||spec.type==='number'?'number':'text'} step={typeof spec.multipleOf==='number'?spec.multipleOf:spec.type==='integer'?1:undefined} min={typeof spec.minimum==='number'?spec.minimum:undefined} max={typeof spec.maximum==='number'?spec.maximum:undefined} value={String(parameters[key]??spec.default??'')} onChange={e=>{setParameters(p=>({...p,[key]:spec.type==='integer'||spec.type==='number'?Number(e.target.value):e.target.value}));invalidateQuote();}}/>}</label>;})}
       </div>
       {capabilityID==='auto'&&modelChoice.route?.reason&&<p>{modelChoice.route.reason}</p>}
       {capabilityID==='auto'&&modelChoice.route?.limitation&&<p>{modelChoice.route.limitation}</p>}
       {capabilityID!=='auto'&&<p>Your selected model stays selected at every difficulty level.</p>}
       {(quote?.cancel_terms??selected?.cancel_terms)&&<p>{quote?.cancel_terms??selected?.cancel_terms}</p>}
       {(quote?.partial_terms??selected?.partial_terms)&&<p>{quote?.partial_terms??selected?.partial_terms}</p>}
      </details>}
     </section>
     {activeJob && <JobDetail onError={report} job={activeJob} connected={connected} cancelPending={cancelPending} onCancel={cancel} onSource={openSource} onDownload={openDownload} onClose={()=>setActiveJob(null)}/>}
    </>}
    {section==='projects' && <>
     <PageTitle eyebrow="YOUR CREATIVE SHELF" title="All your beginnings." description="Keep drafts, takes and finished work in one place."/>
     {!session?<Empty title="Connect your workspace" body="Your private projects will appear here." action="Connect workspace" onAction={()=>setLoginOpen(true)}/>:window.location.hash.startsWith('#/projects/')&&selectedProject?<><button className="text-button" onClick={()=>navigate('projects')}>← All projects</button><ProjectDetail key={`${session.user.id}:${workspaceID}:${selectedProject.id}`} project={selectedProject} jobs={jobs} catalog={catalog} writable={canCreate(workspace?.role)} onJob={job=>{setActiveJob(job);setJobs(items=>[job,...items.filter(item=>item.id!==job.id)]);navigate('jobs',job.id);}} onUpdated={loadWorkspace} onCreate={()=>navigate('create')} onError={report}/></>:<><form className="new-project-form" onSubmit={e=>{e.preventDefault();createProject();}}><label htmlFor="project-name" className="sr-only">Project name</label><input id="project-name" placeholder="Name a new project" value={projectName} maxLength={160} onChange={e=>setProjectName(e.target.value)}/><button className="primary-button" disabled={!!busy||!projectName.trim()||!canCreate(workspace?.role)}><Icon name="plus" size={18}/> New project</button></form><div className="project-grid">{projects.map((p,i)=><button className="project-card" key={p.id} onClick={()=>{setProjectID(p.id);navigate('projects',p.id);setNotice(`Creating in ${p.name}.`);}}><div className={`project-cover cover-${i%3}`}><Icon name="folder" size={38}/><span>{jobs.filter(j=>j.project_id===p.id).length} jobs</span></div><strong>{p.name}{p.is_archived?' · Archived':''}</strong><span>{date(p.updated_at??p.created_at)}{p.revision?` · Version ${p.revision}`:''}</span></button>)}</div>{projects.length===0&&<Empty title="Everything starts somewhere." body="Create a project to collect your first ideas."/>}</>}
    </>}
    {section==='jobs' && <><PageTitle eyebrow="IN MOTION & IN THE MAKING" title="See how it’s coming." description="Every job, its result and its final charge. Ready when you are."/>{activeJob && <JobDetail onError={report} job={activeJob} connected={connected} cancelPending={cancelPending} onCancel={cancel} onSource={openSource} onDownload={openDownload} onClose={()=>setActiveJob(null)}/>}<JobList jobs={jobs} projects={projects} onOpen={openJob}/>{jobs.length===0&&<Empty title="A little quiet here." body="Your creations will arrive here, even if you start on another device." action="Make something" onAction={()=>navigate('create')}/>}</>}
    {section==='account' && <><PageTitle eyebrow="YOUR CORNER OF TULSHE" title="Room for your ideas." description="Account, workspace and every credit, clearly accounted for."/>{session&&workspace?<AccountCenter key={`${session.user.id}:${workspaceID}`} session={session} workspace={workspace} wallet={wallet} onSession={value=>{configureSession(value);setSession(value);}} onError={report} onLogout={logout} onDelete={()=>setConfirmDelete(true)} onWorkspace={setWorkspaceID}/>:<Empty title="Make yourself at home." body="Connect your account to see your workspace and preferences." action="Connect workspace" onAction={()=>setLoginOpen(true)}/>}</>}
   </main></div>
  {source&&<Dialog title="Follow the evidence." onClose={()=>setSource(null)}><span className="eyebrow">SOURCE RECORD</span><h3>{source.title}</h3><blockquote>{source.passage??'No retained excerpt is available for this source.'}</blockquote><dl className="source-metadata">{source.published_at&&<><dt>Published</dt><dd>{date(source.published_at)}</dd></>}{source.retrieved_at&&<><dt>Retrieved</dt><dd>{date(source.retrieved_at)}</dd></>}{source.digest&&<><dt>Digest</dt><dd><code>{source.digest}</code></dd></>}</dl>{safeSourceURL(source.url)&&<a className="secondary-button source-link" href={safeSourceURL(source.url)!} target="_blank" rel="noopener noreferrer">Open original source <Icon name="external" size={16}/></a>}</Dialog>}
  {confirmDelete&&<Dialog title="Delete this account?" onClose={()=>setConfirmDelete(false)}><p>Private content becomes unavailable and cleanup is scheduled. Required financial audit records follow the server retention policy. Export any work you want to keep before continuing.</p><div className="dialog-actions"><button className="secondary-button" onClick={()=>setConfirmDelete(false)}>Keep account</button><button className="danger-button" onClick={async()=>{try{await api.deleteAccount();for(const key of Object.keys(sessionStorage)){if(key.startsWith(`tulshe:draft:${session?.user.id}:`))sessionStorage.removeItem(key);}configureSession(null);scope.current+=1;setSession(null);setCapabilities([]);setCatalog(null);setAttachments([]);setMissingAttachments([]);setPendingFiles([]);setUploadStatus('');setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setSource(null);setProjects([]);setJobs([]);setWallet(null);setActiveJob(null);setPrompt('');setConfirmDelete(false);setNotice('Account deletion requested.');}catch(e){report(e);}}}>Delete account</button></div></Dialog>}
 </div>;
}
function PageTitle({eyebrow,title,description}:{eyebrow:string;title:string;description:string}){return <section className="page-heading compact"><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></section>;}
function Empty({title,body,action,onAction}:{title:string;body:string;action?:string;onAction?:()=>void}){return <div className="empty-state"><Icon name="spark" size={32}/><h2>{title}</h2><p>{body}</p>{action&&<button className="secondary-button" onClick={onAction}>{action}<Icon name="arrow" size={16}/></button>}</div>;}
function JobList({jobs,projects,onOpen}:{jobs:Job[];projects:Project[];onOpen:(job:Job)=>void}){return <div className="job-list">{jobs.map(job=><button className="job-row" key={job.id} onClick={()=>onOpen(job)}><span className={`job-icon ${terminal(job.state)?'finished':''}`}><Icon name={job.mode==='text'?'text':job.mode==='image'?'image':job.mode==='video'?'video':job.mode?.includes('research')?'research':'music'} size={20}/></span><span className="job-title"><strong>{projects.find(p=>p.id===job.project_id)?.name??'Creation'}</strong><small>{job.mode?.replaceAll('_',' ')} · {date(job.created_at)}</small></span><span className={`state-pill state-${job.state}`}>{job.reconciling?'Awaiting reconciliation':stateCopy[job.state]??job.state}</span><span className="job-charge">{job.charge_state==='reserved'?`${credits(job.max_credits)} held`:`${credits(job.charged_credits)} credits`}</span><Icon name="arrow" size={17}/></button>)}</div>;}
function JobDetail({job,onError,connected,cancelPending,onCancel,onSource,onDownload,onClose}: {job:Job;onError:(error:unknown)=>void;connected:boolean;cancelPending:boolean;onCancel:(stop?:boolean)=>void;onSource:(source:Source)=>void;onDownload:(asset:ArtifactManifest)=>void;onClose:()=>void}){
 const output=job.result,report=output?.report;return <section className="job-detail" aria-label="Job result"><div className="job-detail-header"><div><span className="eyebrow">{job.mode?.replaceAll('_',' ')} · {job.id.slice(0,13)}</span><h2>{job.reconciling?'Checking with the provider':stateCopy[job.state]??job.state}</h2></div><div className="button-row">{!terminal(job.state)&&<button className="secondary-button" disabled={cancelPending} onClick={()=>onCancel(job.mode==='text')}>{cancelPending?'Request pending…':job.mode==='text'?'Stop and save':'Cancel job'}</button>}<button className="icon-button" aria-label="Close job details" onClick={onClose}><Icon name="close"/></button></div></div>{!connected&&!terminal(job.state)&&<p className="fixture-note">Live updates paused. Status refreshes automatically; your job continues on the server.</p>}{!output&&!terminal(job.state)&&<div className="processing-state"><span className="processing-orbit"/><span>{cancelPending?'Waiting for authoritative cancellation.':'A little something is taking shape.'}</span></div>}{job.error&&<p className="inline-error" role="alert">{job.error.message}</p>}{(output?.text??job.output_text)&&<div className="text-output" dir="auto">{output?.text??job.output_text}<button className="text-button" onClick={()=>navigator.clipboard.writeText(String(output?.text??job.output_text))}>Copy text</button></div>}{report&&<article className="research-report"><div className="eyebrow">{job.state==='partial'?'PARTIAL REPORT':'SOURCE-BACKED REPORT'}</div><h3>{report.title??'Research findings'}</h3>{report.summary&&<p>{report.summary}</p>}{report.claims?.map((claim,i)=><div className="claim" key={claim.id} id={`claim-${claim.id}`}><span className="claim-number">{String(i+1).padStart(2,'0')}</span><div><p>{claim.text}</p>{claim.conflict&&<span className="inline-error">Possible source disagreement</span>}<div className="claim-sources">{(claim.source_ids??[]).map(id=>{const s=report.sources.find(source=>source.id===id);return s?<button key={id} onClick={()=>onSource(s)}><Icon name="research" size={12}/>{s.title}</button>:<span key={id}>Evidence unavailable</span>;})}</div></div></div>)}{report.unresolved_questions?.length?<div className="unresolved"><h4>Still an open question</h4>{report.unresolved_questions.map(q=><p key={q}>{q}</p>)}</div>:null}{report.completion_reason&&<p className="fine-print">Completion: {report.completion_reason.replaceAll('_',' ')}</p>}<button className="secondary-button" onClick={()=>downloadJSON(report,'tulshe-research-report.json')}><Icon name="download" size={16}/> Export evidence report</button></article>}{output?.assets?.map(asset=><ArtifactPreview asset={asset} onDownload={onDownload} key={asset.asset_id}/>)}<ResourceReport id={job.id} onError={onError}/><div className="settlement"><span><strong>{credits(job.max_credits)}</strong> reserved</span><span><strong>{credits(job.charged_credits)}</strong> spent</span><span><strong>{credits(job.released_credits)}</strong> released</span><span className="charge-state">{job.charge_state}</span></div>{job.release_id&&<p className="provenance">Pinned release: {job.release_id}</p>}</section>;
}

function ArtifactPreview({asset,onDownload}:{asset:ArtifactManifest;onDownload:(asset:ArtifactManifest)=>void}) {
 const [url,setURL]=useState(''),[error,setError]=useState('');
 useEffect(()=>{let alive=true;api.assetLink(asset.asset_id).then(link=>{if(alive)setURL(link.url);}).catch(e=>{if(alive)setError(e.message);});return ()=>{alive=false;};},[asset.asset_id]);
 return <div className="asset-result">{url && (asset.mime_type.startsWith('image/')?<img className="image-preview" src={url} alt="Generated image result" width={asset.width} height={asset.height} onError={()=>setError('The preview link expired or could not load. Refresh it to try again.')}/>:asset.mime_type.startsWith('video/')?<video controls preload="metadata" src={url} aria-label="Generated video preview"><track kind="captions"/></video>:asset.mime_type.startsWith('audio/')?<audio controls preload="metadata" src={url} aria-label="Generated audio preview"/>:null)}<div><strong>Generated artifact</strong><span>{asset.mime_type} · {asset.width&&asset.height?`${asset.width} × ${asset.height}`:asset.duration_ms?`${asset.duration_ms/1000} seconds`:'Ready'}</span>{error&&<p>{error}</p>}<small>{asset.synthetic?'Synthetic development fixture':'Model output'} · {asset.release_id}</small></div><button className="text-button" onClick={async()=>{try{const link=await api.assetLink(asset.asset_id);setURL(link.url);setError('');}catch(e){setURL('');setError(e instanceof Error?e.message:'The artifact is unavailable.');}}}>Refresh preview</button><button className="secondary-button" onClick={()=>onDownload(asset)}><Icon name="download" size={15}/> Get download</button></div>;
}
