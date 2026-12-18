import {HistoryNav,ChatHistoryPage,ChatConversation,chatAPI,type ChatSummary,type ChatDetail,type ChatTurn} from './chat';
import {canPrepare,mayStartPreparation,refreshPreparationReady,newPreparation,restorePreparation,acceptPreparation,preparationPending,preparationDeadline,preparationContinuesCreation,preparationMessage,preparationKey,autoPreparationCurrent,type AutoPreparationIntent,type PreparationDraft} from './modelPreparation';
import ChatComposerBar from './chat/ChatComposerBar';
import SourceMetadata from './SourceMetadata';
import ImageReferenceControl from './ImageReferenceControl';
import ExternalTextModels,{ExternalTextModelOptions} from './ExternalTextModels';
import {HOSTED_TEXT_PROVIDERS,hostedTextChoices,setupTextProvider,type HostedTextProviderID} from './externalTextModels';
import {promptMaxLength,promptEnvelopeError} from './promptEnvelope';
import {originFromDraft,readDraftOrigin,draftOriginError,type DraftOrigin} from './inputDraft';
import ResourceReport from './ResourceReport';
import StructuredOutput,{hasJSONOutput} from './StructuredOutput';
import ResearchReportView from './ResearchReportView';
import WorkspaceSourceRecord from './WorkspaceSourceRecord';
import ProjectTextPicker,{projectTextAssetError} from './ProjectTextPicker';
import AvailabilityDetails from './AvailabilityDetails';
import {DOCUMENT_ROUTE,sameDocumentInputs} from './workspaceDocuments';
import CalculatorOutput,{hasCalculatorOutput} from './CalculatorOutput';
import {identityErrorMessage} from './auth';
import AssetViewer from './AssetViewer';
import UsageDetails from './UsageDetails';
import JobProgress,{GenerationLimit} from './JobProgress';
import AgentActivity from './AgentActivity';
import {activityHidden} from './agentActivity';
import {modelChoices,nativeModelList} from './modelChoices';
import {executionLimit} from './progress';
import {storeAccountValue,clearAccountStorage} from './localPrivacy';
import SafetyCase from './SafetyCase';
import VideoDurationControl,{type DurationValidity} from './VideoDurationControl';
import VideoFormatControl from './VideoFormatControl';
import {hasVideoFormats,selectedVideoFormat,videoFormatError} from './videoFormats';
import VideoPromptGuidance from './VideoPromptGuidance';
import VideoReferenceQuality from './VideoReferenceQuality';
import {ltxReferenceQuality} from './videoReferenceQuality';
import VideoPlanningProposal from './VideoPlanningProposal';
import {useVideoPromptPlan} from './useVideoPromptPlan';
import type {VideoPlan} from './videoPlanning';
import {parseVideoPromptGuidance,videoPromptSuggestionError,type VideoPromptGuidanceResponse} from './videoPromptGuidance';
import {conditioningInput,conditioningError,conditioningDescription,conditioningClipMilliseconds,emptyConditioning,storyReferenceModel,referenceDimensions,canCreateReferenceCopy,compatibleReferenceCopy} from './conditioning';
import AccountCenter,{type AuthConfig} from './account/AccountCenter';
import ProjectDetail from './project/ProjectDetail';
import {resolveProjectRoute,composerProjectAfterLoad} from './project/route';
import {projectAssetPage,hydrateProjectAssets,mergeProjectAssets} from './project/assets';
import StaffWorkspace from './admin/StaffWorkspace';
import ModelLab from './modelLab/ModelLab';
import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {api,request,apiURL,APIError,definiteAdmissionRejection,setSession as configureSession,setWorkspace as configureWorkspace,streamJob} from './api';
import {uploadFile,pendingUploads,synchronizePendingUploads,abortUpload,pauseUpload,activeUploadIDs,type PendingLocalUpload} from './uploads';
import {applyEvent,mergeJobSnapshot,quoteExpired,safeSourceURL,stateCopy,terminal} from './state';
import {Icon} from './icons';
import {composerModel,providerConsentTerms,sameProviderTransferTerms,creationType,creationTask,defaultTask,restoreCreation,sameDisplayedTerms,preparedAvailabilityValid,preparedNeedsRefresh,supportsImageReferences,creationParameters,videoDurationOptions,preparationParameterTerms,validateCreationParameters,imageInputError,supportsPromptFiles,promptFileError,isPairImage,imageReferenceLabel,pairUploadError,samePairInputs,isSingleReferenceImage,singleReferenceImageModel,singleImageReferenceError,pairSubmissionRecovery,restoredPairAssetIDs} from './composer';
import type {CreationType,Difficulty,PreparedCreation} from './composer';
import type {ArtifactManifest,Asset,Capabilities,Capability,CreditWallet,Job,Mode,Project,Quote,Session,Source} from './types';

type Section='create'|'history'|'projects'|'jobs'|'account'|'staff'|'model-lab';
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
 const [recentChats,setRecentChats]=useState<ChatSummary[]>([]),[historyChats,setHistoryChats]=useState<ChatSummary[]>([]),[historyCursor,setHistoryCursor]=useState<string|null>(null);
 const [chatDetail,setChatDetail]=useState<ChatDetail|null>(null),[chatLoading,setChatLoading]=useState(false),[historyLoading,setHistoryLoading]=useState(false),[historyMore,setHistoryMore]=useState(false);
 const chatEpoch=useRef(0),chatPending=useRef(false),chatSend=useRef(false),[chatSendVersion,setChatSendVersion]=useState(0);
 const chatBinding=useRef<ChatDetail|null>(null),chatOpening=useRef<string|null>(null);
 const chatTurn=useRef<{chatID:string;turnID:string;key:string;prompt:string;projectID:string}|null>(null);

 const [catalog,setCatalog]=useState<Capabilities|null>(null),[difficulty,setDifficulty]=useState<Difficulty>('standard');
 const chatEnabled=(catalog as (Capabilities&{chat?:{enabled?:boolean}})|null)?.chat?.enabled===true;
 const [draftOrigin,setDraftOrigin]=useState<DraftOrigin|null>(null);
 const [submissionPhase,setSubmissionPhase]=useState<PreparedCreation['phase']|null>(null);
 const [projectsScope,setProjectsScope]=useState('');
 const [projects,setProjects]=useState<Project[]>([]),[projectID,setProjectID]=useState(''),[jobs,setJobs]=useState<Job[]>([]),[wallet,setWallet]=useState<CreditWallet|null>(null);
 const [pendingFiles,setPendingFiles]=useState<PendingLocalUpload[]>([]),[activeUploads,setActiveUploads]=useState<string[]>([]),[online,setOnline]=useState(navigator.onLine);
 const resumeFile=useRef<PendingLocalUpload|null>(null);
 const projectAssetFeed=useRef(0),projectAssetAbort=useRef<AbortController|null>(null);
 const referenceCopyOwner=useRef<object|null>(null),referenceCopyKeys=useRef(new Map<string,string>()),liveReferenceCopyContext=useRef(''),referenceCopyCache=useRef(new Map<string,Asset>());
 const [referenceCopyResult,setReferenceCopyResult]=useState<{context:string;asset?:Asset;pending?:boolean;failed?:boolean}|null>(null);
 const [projectAssetsCursor,setProjectAssetsCursor]=useState<string|null>(null),[projectAssetsLoading,setProjectAssetsLoading]=useState(false),[projectAssetsError,setProjectAssetsError]=useState(''),[projectAssetsRevision,setProjectAssetsRevision]=useState(0);
 const [lyrics,setLyrics]=useState(''),[style,setStyle]=useState(''),[conditioning,setConditioning]=useState(emptyConditioning),[projectAssets,setProjectAssets]=useState<Asset[]>([]),[safetyCaseID,setSafetyCaseID]=useState('');
 const [prompt,setPrompt]=useState(''),[parameters,setParameters]=useState<Record<string,unknown>>({}),[attachments,setAttachments]=useState<Asset[]>([]),[uploadStatus,setUploadStatus]=useState(''),[missingAttachments,setMissingAttachments]=useState<string[]>([]);
 const [videoGuidance,setVideoGuidance]=useState<VideoPromptGuidanceResponse|null>(null),[suggestedVideoPrompt,setSuggestedVideoPrompt]=useState('');
 const [videoDurationValidity,setVideoDurationValidity]=useState<DurationValidity>({valid:true,raw:'',value:null,error:null});
 const videoDurationState=useRef<{key:string;state:DurationValidity}>({key:'',state:videoDurationValidity});
 const [semanticIntentVersion,setSemanticIntentVersion]=useState(0);
 const semanticApproved=useRef<{plan:VideoPlan;context:string;revision:number;pending:boolean}|null>(null);
 const videoPromptCheck=useRef<{controller:AbortController;generation:number}|null>(null);
 const videoPromptAnalysis=useRef<{context:string;result:VideoPromptGuidanceResponse}|null>(null),liveVideoDraft=useRef('');
 const videoApproval=useRef<{context:string;revision:number}|null>(null),[videoApprovalVersion,setVideoApprovalVersion]=useState(0);
 const [quote,setQuote]=useState<Quote|null>(null),[activeJob,setActiveJob]=useState<Job|null>(null),[source,setSource]=useState<Source|null>(null);
 const [preparationPollVersion,setPreparationPollVersion]=useState(0);
 const [preparationInvalid,setPreparationInvalid]=useState(false),[preparationCatalogLoading,setPreparationCatalogLoading]=useState(false);
 const [modelPreparation,setModelPreparation]=useState<PreparationDraft|null>(null);
 const [busy,setBusy]=useState(''),[error,setError]=useState(''),[notice,setNotice]=useState(''),[connected,setConnected]=useState(true),[loginOpen,setLoginOpen]=useState(false),[workspaceOpen,setWorkspaceOpen]=useState(false),[projectName,setProjectName]=useState('');
 const [providerSetup,setProviderSetup]=useState<HostedTextProviderID|null>(null);
 const [textProviderConsent,setTextProviderConsent]=useState<{context:string}|null>(null);
 const [confirmDelete,setConfirmDelete]=useState(false),[cancelPending,setCancelPending]=useState(false),[routeVersion,setRouteVersion]=useState(0),[mediaProviderConsent,setMediaProviderConsent]=useState(false);
 const promptRef=useRef<HTMLTextAreaElement>(null),fileRef=useRef<HTMLInputElement>(null),draftLoaded=useRef('');
 const preparationOwner=useRef<object|null>(null);
 const autoPreparationIntent=useRef<AutoPreparationIntent|null>(null);
 const preparedRef=useRef<PreparedCreation|null>(null),creatingRef=useRef(false),draftRevision=useRef(0);
 const scope=useRef(0);
 const workspace=session?.workspaces.find(w=>w.id===workspaceID);
 const modelChoice=composerModel(catalog,group,difficulty,capabilityID,group==='research'&&attachments.length>0,group==='image'&&!!conditioning.reference);
 const selected=modelChoice.capability;
 const hostedTextSelected=selected?.mode==='text'&&selected.external===true;
 // First-chat/project creation binds the same reply. A new chat epoch, edited
 // input or changed provider identity requires fresh transfer approval.
 const textConsentContext=JSON.stringify({generation:scope.current,user:session?.user.id,workspaceID,chatEpoch:chatEpoch.current,
  provider:providerConsentTerms(selected),prompt,parameters,attachments:attachments.map(asset=>({id:asset.id,sha256:asset.sha256})),missingAttachments});
 const providerConsent=hostedTextSelected?textProviderConsent?.context===textConsentContext:mediaProviderConsent;
 function setProviderConsent(accepted:boolean){setMediaProviderConsent(accepted);setTextProviderConsent(accepted&&hostedTextSelected?{context:textConsentContext}:null);}
 useEffect(()=>{if(textProviderConsent&&textProviderConsent.context!==textConsentContext)setTextProviderConsent(null);},[textConsentContext,textProviderConsent]);
 const oneImageReference=group==='image'&&!!conditioning.reference&&!isPairImage(selected);
 const eligible=modelChoices(catalog,group).filter(capability=>!oneImageReference||isSingleReferenceImage(capability));
 const hostedText=group==='text'?hostedTextChoices(catalog,eligible):[];
 const shownModels=group==='text'?[...eligible.filter(capability=>capability.external!==true),...hostedText]:eligible;
 const imageReferenceModel=singleReferenceImageModel(catalog);
 const simpleImageReference=group==='image'&&!isPairImage(selected)&&(!!imageReferenceModel||oneImageReference);
 const imageFilesAllowed=group==='image'&&(simpleImageReference||supportsImageReferences(modelChoice.capability));
 const videoDurations=videoDurationOptions(selected);
 const selectedVideoParameters=creationParameters(selected,parameters);
 const selectedVideoDuration=selectedVideoParameters.duration_seconds;
 const invalidVideoFormat=group==='video'?videoFormatError(selected,selectedVideoParameters):null;
 const currentVideoFormat=selectedVideoFormat(selected,selectedVideoParameters);
 const publishedVideoPromptLimit=selected?.limits?.max_input_characters;
 const videoPromptLimit=typeof publishedVideoPromptLimit==='number'&&Number.isSafeInteger(publishedVideoPromptLimit)&&publishedVideoPromptLimit>0?Math.min(promptMaxLength(selected),publishedVideoPromptLimit):promptMaxLength(selected);
 const videoDurationResetKey=`${scope.current}:${session?.user.id??''}:${workspaceID}:${capabilityID}:${selected?.id??''}:${difficulty}`;
 const invalidVideoDuration=group==='video'&&videoDurations.length>0&&!videoDurationValidity.valid;
 const sourceClipMilliseconds=conditioningClipMilliseconds(selected,parameters);
 const selectedReference=projectAssets.find(asset=>asset.id===conditioning.reference),selectedReferenceDimensions=selectedReference?referenceDimensions(selectedReference):null;
 const referenceCopyContext=JSON.stringify({generation:scope.current,user:session?.user.id,workspaceID,projectID,chatID:chatDetail?.chat.id??null,capability:selected?.id,reference:conditioning.reference,sha256:selectedReference?.sha256});
 liveReferenceCopyContext.current=referenceCopyContext;
 const videoReferenceScope=JSON.stringify([referenceCopyContext,currentVideoFormat,parameters.resolution,parameters.aspect_ratio]);
 const videoReferenceQuality=ltxReferenceQuality(selected,selectedReference,selectedVideoParameters);
 const referenceCopyAvailable=canCreateReferenceCopy(selected,selectedReference,projectID,workspaceID),referenceCopyAttempted=referenceCopyKeys.current.has(referenceCopyContext);
 const visibleReferenceCopy=referenceCopyResult?.context===referenceCopyContext?referenceCopyResult:null;
 const referencePreparationError=referenceCopyAvailable?visibleReferenceCopy?.failed
  ?'Reference preparation could not be confirmed. Retry image preparation before creating.'
  :visibleReferenceCopy?.asset?.state==='rejected'?'The prepared reference did not pass safety checks. Choose another image.'
  :visibleReferenceCopy?.asset?.state==='scanning'?'Your reference image is being checked automatically.'
  :'Preparing your reference image automatically…':null;
 const autoWorkspaceFiles=group==='research'&&capabilityID==='auto'&&capabilities.some(cap=>cap.route===DOCUMENT_ROUTE&&cap.available===true&&cap.readiness!=='blocked');
 const savedTextModel=group==='research'?composerModel(catalog,group,difficulty,capabilityID,true).capability:undefined;
 const savedTextAllowed=savedTextModel?.route===DOCUMENT_ROUTE&&savedTextModel.available===true&&savedTextModel.readiness!=='blocked';
 const filesAllowed=autoWorkspaceFiles||supportsPromptFiles(selected,parameters);
 const selectedOutputPreset=selected?.output_presets?.find(preset=>preset.preset_id===parameters.output_preset);
 const selectedToolPreset=selected?.tool_presets?.find(preset=>preset.preset_id===parameters.tool_preset);
 const submissionLocked=submissionPhase==='submitting'||submissionPhase==='uncertain';
 const preparingModel=preparationPending(modelPreparation)||preparationCatalogLoading;
 const composerLocked=!!busy||submissionLocked||preparingModel;
 const displayedModel=quote?capabilities.find(c=>c.id===quote.capability_id&&c.model_id===quote.model_id):selected;
 const displayedCredits=quote?.max_credits??selected?.price_credits;
 const hiddenSelection=capabilityID!=='auto'&&nativeModelList(catalog)&&!eligible.some(model=>model.id===capabilityID);
 const available=selected && !hiddenSelection && selected.available!==false && selected.readiness!=='blocked';
 const preparable=!preparationInvalid&&canPrepare(selected,parameters);
 const preparationRecovery=!!modelPreparation&&modelPreparation.body.capability_id===selected?.id&&['unknown','uncertain'].includes(modelPreparation.state);
 const preparationAction=!preparedRef.current&&(preparable||preparationRecovery);
 const continueAfterPreparation=preparationContinuesCreation(group,capabilityID);
 const backgroundChatJobs=chatEnabled&&section==='create'?JSON.stringify((chatDetail?.turns??[]).flatMap(turn=>{const job=jobs.find(value=>value.id===turn.job_id);return job&&job.id!==activeJob?.id&&!terminal(job.state)?[job.id]:[];}).slice(0,10)): '[]';
 const selectedProject=projects.find(p=>p.id===projectID);
 const workspaceProjectsScope=session&&workspaceID?`${session.user.id}:${workspaceID}`:'';
 const projectRoute=resolveProjectRoute(window.location.hash,projects,workspaceID,!!workspaceProjectsScope&&projectsScope===workspaceProjectsScope);
 const routedProject=projectRoute.kind==='project'?projectRoute.project:undefined;
 const originError=draftOriginError(draftOrigin,projectID,group,selected);
 const imageReferenceError=group==='image'?singleImageReferenceError(selected,conditioning.reference):null;
 const imageError=group==='image'?imageInputError(selected,attachments,{projectID,workspaceID}):null;
 const pairRecovery=pairSubmissionRecovery(preparedRef.current);
 const freshInputError=(invalidVideoDuration?videoDurationValidity.error??'Choose a supported duration in whole seconds.':null)??originError??imageReferenceError??promptEnvelopeError(selected,prompt)??validateCreationParameters(selected,creationParameters(selected,parameters))??imageError??promptFileError(selected,attachments,parameters)??referencePreparationError??conditioningError(selected,conditioning,projectAssets,projectID,creationParameters(selected,parameters))
  ??(missingAttachments.length||attachments.some(asset=>asset.state!=='ready'||asset.project_id!==projectID)?'Finish or remove unavailable attachments before creating.':null)
  ??(selectedProject?.is_archived?'Choose an active project before creating.':null);
 function preparationDraft(promptValue=prompt,projectValue=projectID){
  // Readiness itself changes while loading; all generation inputs and shown
  // model/credit/source terms remain bound to the original explicit click.
  const cap=selected;
  return JSON.stringify({projectID:projectValue,group,difficulty,prompt:promptValue,parameters,lyrics,style,conditioning,attachments,missingAttachments,draftOrigin,providerConsent,
   priceVersion:catalog?.price_version,model:cap&&{id:cap.id,model_id:cap.model_id,release_id:cap.release_id,route:cap.route,price_credits:cap.price_credits,
    limits:cap.limits,parameters:preparationParameterTerms(cap,parameters),retention_days:cap.retention_days,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,data_handling_terms:cap.data_handling_terms,
    checkpoint_digest:cap.checkpoint_digest,runtime_image_digest:cap.runtime_image_digest,conditioning:cap.conditioning,inputs:cap.inputs,outputs:cap.outputs}});
 }
 function videoDraftContext(promptValue=prompt,projectValue=projectID){return JSON.stringify({generation:scope.current,user:session?.user.id,workspaceID,role:workspace?.role,section,...(chatEnabled?{chatID:chatDetail?.chat.id??null}:{}),draft:preparationDraft(promptValue,projectValue)});}
 liveVideoDraft.current=videoDraftContext();
 const semanticVideo=group==='video'&&selected?.route==='native-story-video'&&['video-wan22','video-ltx25'].includes(selected.id);
 const semantic=useVideoPromptPlan({outputFormat:currentVideoFormat,enabled:semanticVideo&&section==='create'&&!!session,context:videoDraftContext(),
  body:{prompt,capability_id:selected?.id,...(chatEnabled&&chatTurn.current?{chat_id:chatTurn.current.chatID,chat_turn_id:chatTurn.current.turnID}:{}),parameters:creationParameters(selected,parameters),...(projectID?{project_id:projectID}:{}),...conditioningInput(selected,conditioning)},
  maxLength:videoPromptLimit,onApproved:acceptSemanticVideo,onError:report});
 function acceptSemanticVideo(plan:VideoPlan){
  if(plan.state!=='approved'||!plan.approved_prompt||!plan.approval_id||plan.workspace_id!==workspaceID||!plan.project_id)return;
  invalidateQuote(false,true);setPrompt(plan.approved_prompt);setProjectID(plan.project_id);
  semanticApproved.current={plan,context:videoDraftContext(plan.approved_prompt,plan.project_id),revision:draftRevision.current,pending:true};
  setSemanticIntentVersion(value=>value+1);
 }
 useEffect(()=>{
  const intent=semanticApproved.current;if(!intent?.pending)return;intent.pending=false;
  if(liveVideoDraft.current!==intent.context||draftRevision.current!==intent.revision||group!=='video'||section!=='create'||composerLocked){semanticApproved.current=null;return;}
  // Let this render's remaining effects finish before creating an automatic
  // preparation intent; they still hold the previous preparation snapshot.
  void Promise.resolve().then(()=>{if(semanticApproved.current===intent&&liveVideoDraft.current===intent.context&&draftRevision.current===intent.revision)void create();});
 },[semanticIntentVersion]);

 function showVideoGuidance(value:unknown,original=prompt):boolean{
  const guidance=parseVideoPromptGuidance(value);
  if(!guidance||guidance.selected_sources.reference!==!!conditioning.reference||guidance.selected_sources.master!==!!conditioning.master||!guidance.suggested_prompt.startsWith(original))return false;
  setVideoGuidance(guidance);setSuggestedVideoPrompt(guidance.suggested_prompt);setError('');return true;
 }
 function durationValidityChanged(state:DurationValidity){
  const previous=videoDurationState.current;videoDurationState.current={key:videoDurationResetKey,state};
  setVideoDurationValidity(current=>JSON.stringify(current)===JSON.stringify(state)?current:state);
  if(previous.key===videoDurationResetKey&&(previous.state.raw!==state.raw||previous.state.valid!==state.valid||previous.state.value!==state.value))invalidateQuote(true);
 }
 function approveVideoPrompt(){
  if(composerLocked||!canCreate(workspace?.role)||invalidVideoDuration||!suggestedVideoPrompt.trim())return;
  const invalid=videoPromptSuggestionError(suggestedVideoPrompt,videoPromptLimit)??promptEnvelopeError(selected,suggestedVideoPrompt);if(invalid){setError(invalid);return;}
  const next=suggestedVideoPrompt;invalidateQuote();setPrompt(next);
  videoApproval.current={context:videoDraftContext(next),revision:draftRevision.current};setVideoApprovalVersion(value=>value+1);
 }
 async function refreshChats(all=false,more=false){
  if(!chatEnabled||!session||!workspaceID)return;
  const epoch=chatEpoch.current;const visible=(chat:ChatSummary)=>chat.turn_count>0||chat.title_source==='custom';
  try{if(all){more?setHistoryMore(true):setHistoryLoading(true);const page=await chatAPI.list({limit:30,cursor:more?historyCursor:null});if(epoch!==chatEpoch.current)return;setHistoryChats(items=>more?[...items,...page.items.filter(x=>visible(x)&&!items.some(v=>v.id===x.id))]:page.items.filter(visible));setHistoryCursor(page.next_cursor);}else{const found:ChatSummary[]=[];let cursor:string|null=null;const seen=new Set<string>();do{const page=await chatAPI.list({limit:100,cursor});if(epoch!==chatEpoch.current)return;found.push(...page.items.filter(visible));cursor=page.next_cursor;if(cursor&&seen.has(cursor))throw new Error('Chat history cursor did not advance.');if(cursor)seen.add(cursor);}while(cursor&&found.length<7);setRecentChats(found.slice(0,7));}}
  catch(error){if(epoch===chatEpoch.current)report(error);}finally{if(epoch===chatEpoch.current){setHistoryLoading(false);setHistoryMore(false);}}
 }
 function clearChatComposer(){setTextProviderConsent(null);invalidateQuote();chatTurn.current=null;setPrompt('');setLyrics('');setStyle('');setAttachments([]);setMissingAttachments([]);setConditioning(emptyConditioning());setDraftOrigin(null);setActiveJob(null);setUploadStatus('');resumeFile.current=null;}
 function newChat(){
  if(!session||!workspaceID||chatPending.current||composerLocked||!!uploadStatus)return;
  chatEpoch.current+=1;chatOpening.current=null;chatBinding.current=null;chatSend.current=false;
  clearChatComposer();setChatDetail(null);setChatLoading(false);setProjectID('');navigate('create');
 }
 async function ensureChat(epoch:number):Promise<ChatDetail|null>{
  if(chatBinding.current)return chatBinding.current;
  const key=`tulshe:chat-create:${session!.user.id}:${workspaceID}`;
  const intent=sessionStorage.getItem(key)??crypto.randomUUID();storeAccountValue(session!.user.id,key,intent,{workspaceID,projectID:''});
  const chat=await chatAPI.create(draftOrigin?{project_id:draftOrigin.project_id}:{},intent);
  if(epoch!==chatEpoch.current)return null;
  sessionStorage.removeItem(key);const detail={chat,turns:[]};chatBinding.current=detail;setChatDetail(detail);setProjectID(chat.project_id??'');
  setProjects(items=>chat.project_id&&!items.some(p=>p.id===chat.project_id)?[{id:chat.project_id,workspace_id:workspaceID,name:chat.title,created_at:chat.created_at} as Project,...items]:items);
  navigate('create',chat.id);return detail;
 }
 async function openChat(id:string){
  if(chatOpening.current===id)return;
  const epoch=++chatEpoch.current;chatOpening.current=id;chatBinding.current=null;setChatLoading(true);setError('');
  const recovery=preparedRef.current?.quote.chat?.chat_id===id?preparedRef.current:null;
  if(!recovery)clearChatComposer();setChatDetail(null);
  try{
   const detail=await chatAPI.open(id);if(epoch!==chatEpoch.current)return;
   chatBinding.current=detail;setChatDetail(detail);setProjectID(detail.chat.project_id??'');
   if(recovery){
    const turn=detail.turns.find(turn=>turn.id===recovery.quote.chat?.turn_id);
    if(!turn)throw new Error('The pending response is unavailable in this conversation.');
    if(turn.job_id){
     const job=await api.job(turn.job_id);if(epoch!==chatEpoch.current)return;
     if(job.quote_id!==recovery.quote.id||job.chat_id!==id||job.chat_turn_id!==turn.id||job.project_id!==detail.chat.project_id)throw new Error('The saved response could not be verified for this conversation.');
     clearChatComposer();sessionStorage.removeItem(`tulshe:chat-turn:${session!.user.id}:${workspaceID}:${id}`);
     setJobs(items=>[job,...items.filter(item=>item.id!==job.id)]);setActiveJob(job);
     setNotice('Your earlier response was recovered. Continue this conversation with a new message.');
    }else{
     setPrompt(turn.prompt);chatTurn.current={chatID:id,turnID:turn.id,key:'recovered-submission',prompt:turn.prompt,projectID:detail.chat.project_id!};
    }
    setGroup(turn.mode);setCapabilityID(recovery.quote.routing?.selection==='auto'?'auto':recovery.quote.capability_id);
   }else{
    const last=detail.turns.at(-1);if(last){setGroup(last.mode);setCapabilityID(last.capability_id&&last.capability_id!=='auto'&&capabilities.some(cap=>cap.id===last.capability_id)?last.capability_id:'auto');setParameters({});}
    // Old clients retained completed turn intents. An uncertain admission is
    // recovered from its saved quote above, rather than treated as a new turn.
    const storageKey=`tulshe:chat-turn:${session!.user.id}:${workspaceID}:${id}`;
    try{const saved=JSON.parse(sessionStorage.getItem(storageKey)??'null');if(saved?.version!==2||detail.turns.some(turn=>turn.id===saved.turnID&&turn.job_id))sessionStorage.removeItem(storageKey);}catch{sessionStorage.removeItem(storageKey);}
   }
   setChatLoading(false);
   const loaded=await Promise.allSettled(detail.turns.filter(t=>t.job_id).map(t=>api.job(t.job_id!)));if(epoch!==chatEpoch.current)return;
   const values=loaded.flatMap(v=>v.status==='fulfilled'?[v.value]:[]);
   setJobs(items=>[...values.map(job=>mergeJobSnapshot(items.find(old=>old.id===job.id)??null,job)),...items.filter(j=>!values.some(v=>v.id===j.id))]);
   setActiveJob(current=>current??[...values].reverse().find(j=>!terminal(j.state))??null);void refreshChats();
  }catch(error){if(epoch===chatEpoch.current)report(error);}finally{if(epoch===chatEpoch.current){chatOpening.current=null;setChatLoading(false);}}
 }
 async function renameChat(id:string,title:string){const epoch=chatEpoch.current;const value=await chatAPI.rename(id,title);if(epoch!==chatEpoch.current)return;setRecentChats(items=>items.map(c=>c.id===id?value:c));setHistoryChats(items=>items.map(c=>c.id===id?value:c));setChatDetail(current=>current?.chat.id===id?{...current,chat:value}:current);}
 async function deleteChat(id:string){const epoch=chatEpoch.current;await chatAPI.remove(id);if(epoch!==chatEpoch.current)return;setRecentChats(items=>items.filter(c=>c.id!==id));setHistoryChats(items=>items.filter(c=>c.id!==id));if(chatDetail?.chat.id===id){chatEpoch.current+=1;chatBinding.current=null;chatOpening.current=null;clearChatComposer();setChatDetail(null);navigate('history');}void refreshChats();}
 function chatIntentKey(chatID=chatDetail?.chat.id){const original=semanticApproved.current?.plan.approved_prompt===prompt?semanticApproved.current.plan.original_prompt:prompt;return JSON.stringify({chatID,prompt:original,group,capabilityID,difficulty,parameters,lyrics,style,conditioning,assets:attachments.map(a=>a.id)});}
 async function prepareChatTurn(){
  if(!prompt.trim())return;
  const epoch=chatEpoch.current;chatPending.current=true;creatingRef.current=true;setBusy('chat-message');setError('');
  try{
   const detail=await ensureChat(epoch);if(!detail||epoch!==chatEpoch.current)return;
   const key=chatIntentKey(detail.chat.id);if(chatTurn.current?.key===key)return;
   const storageKey=`tulshe:chat-turn:${session!.user.id}:${workspaceID}:${detail.chat.id}`;
   let saved:{version?:number;key:string;idempotency:string}|null=null;try{saved=JSON.parse(sessionStorage.getItem(storageKey)??'null');}catch{}
   const idempotency=saved?.version===2&&saved.key===key?saved.idempotency:crypto.randomUUID();
   storeAccountValue(session!.user.id,storageKey,JSON.stringify({version:2,key,idempotency}),{workspaceID,projectID:detail.chat.project_id??''});
   const value=await chatAPI.appendTurn(detail.chat.id,{prompt,mode:group,capability_id:capabilityID},idempotency);if(epoch!==chatEpoch.current)return;
   storeAccountValue(session!.user.id,storageKey,JSON.stringify({version:2,key,idempotency,turnID:value.turn.id}),{workspaceID,projectID:detail.chat.project_id??''});
   chatTurn.current={chatID:value.chat.id,turnID:value.turn.id,key,prompt,projectID:value.chat.project_id!};
   const next={chat:value.chat,turns:[...detail.turns.filter(t=>t.id!==value.turn.id),value.turn]};chatBinding.current=next;setChatDetail(next);
   setRecentChats(items=>[value.chat,...items.filter(c=>c.id!==value.chat.id)].slice(0,7));chatSend.current=true;setChatSendVersion(v=>v+1);
  }catch(error){if(epoch===chatEpoch.current)report(error);}finally{chatPending.current=false;creatingRef.current=false;if(epoch===chatEpoch.current)setBusy('');}
 }
 useEffect(()=>{if(!chatEnabled||!session||!workspaceID)return;void refreshChats();},[chatEnabled,session?.user.id,workspaceID]);
 useEffect(()=>{if(chatEnabled&&section==='history')void refreshChats(true);},[chatEnabled,section,session?.user.id,workspaceID]);
 useEffect(()=>{if(!chatEnabled||!session||!workspaceID||section!=='create')return;let id='';try{id=decodeURIComponent(window.location.hash.split('/')[2]??'');}catch{}if(id){if(chatBinding.current?.chat.id!==id)void openChat(id);}else if(chatBinding.current||chatOpening.current){chatEpoch.current+=1;chatOpening.current=null;chatBinding.current=null;clearChatComposer();setChatDetail(null);setChatLoading(false);setProjectID('');}},[chatEnabled,session?.user.id,workspaceID,section,routeVersion]);
 useEffect(()=>{if(!chatSend.current)return;chatSend.current=false;void Promise.resolve().then(()=>create());},[chatSendVersion]);
 function navigate(next:Section,resourceID?:string){setSection(next);setRouteVersion(value=>value+1);window.history.pushState({},'',`#/${next}${resourceID?'/'+encodeURIComponent(resourceID):''}`);}
 function openSource(value:Source){setSource(value);if(activeJob)window.history.replaceState({},'',`#/jobs/${encodeURIComponent(activeJob.id)}/sources/${encodeURIComponent(value.id)}`);}
 function report(error:unknown){if(error instanceof APIError&&typeof error.details?.case_id==='string')setSafetyCaseID(error.details.case_id);if(error instanceof APIError&&error.code==='workspace_access_removed'){scope.current+=1;configureWorkspace('');setWorkspaceID('');setModelPreparation(null);setCapabilities([]);setCatalog(null);setProjects([]);setProjectsScope('');setJobs([]);setWallet(null);setActiveJob(null);setPrompt('');setLyrics('');setStyle('');setAttachments([]);setMissingAttachments([]);setDraftOrigin(null);setPendingFiles([]);setUploadStatus('');setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setSource(null);setProviderConsent(false);api.me().then(value=>{acceptSession(value);setNotice('Workspace access was removed. Choose another workspace.');}).catch(report);setError('Workspace access was removed. Choose another workspace.');return;}if(error instanceof APIError && error.status===401){configureSession(null);scope.current+=1;preparationOwner.current=null;setModelPreparation(null);setPreparationInvalid(false);setPreparationCatalogLoading(false);setBusy(value=>value==='prepare-model'?'':value);setSession(null);setModelPreparation(null);setCapabilities([]);setCatalog(null);setProjects([]);setProjectsScope('');setJobs([]);setWallet(null);setActiveJob(null);setPrompt('');setLyrics('');setStyle('');setAttachments([]);setMissingAttachments([]);setDraftOrigin(null);setPendingFiles([]);setUploadStatus('');setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setSource(null);setProviderConsent(false);setNotice('Your session ended. Sign in to continue. Your draft is saved in this workspace.');}setError(error instanceof Error?error.message:'Something interrupted the request. Try again.');}
 function invalidateQuote(keepVideoGuidance=false,preserveSemantic=false){
  if(!preserveSemantic){semanticApproved.current=null;semantic.reset();}
  autoPreparationIntent.current=null;
  videoPromptAnalysis.current=null;videoApproval.current=null;
  if(!keepVideoGuidance){setVideoGuidance(null);setSuggestedVideoPrompt('');}
  draftRevision.current+=1;setQuote(null);preparedRef.current=null;setSubmissionPhase(null);
  if(session&&workspaceID)sessionStorage.removeItem(`tulshe:submission:${session.user.id}:${workspaceID}`);
 }
 useEffect(()=>{
  videoPromptAnalysis.current=null;videoApproval.current=null;setVideoGuidance(null);setSuggestedVideoPrompt('');
  const check=videoPromptCheck.current;if(check){check.controller.abort();videoPromptCheck.current=null;setBusy(value=>value==='check-video-prompt'?'':value);}
 },[session?.user.id,workspaceID,group]);
 async function loadWorkspace(){
  const generation=scope.current,loadedScope=workspaceProjectsScope;
  const results=await Promise.all([api.capabilities(),api.projects(),api.jobs(),api.credits()]);
  if(generation!==scope.current)return;
  setCapabilities(results[0].capabilities);setCatalog(results[0]);setProjects(results[1].items);setProjectsScope(loadedScope);setJobs(results[2].items);setWallet(results[3]);
  setActiveJob(current=>{if(!current)return null;const snapshot=results[2].items.find(job=>job.id===current.id);return snapshot?mergeJobSnapshot(current,snapshot):null;});setSource(null);
  setProjectID(current=>chatBinding.current?.chat.project_id??composerProjectAfterLoad(results[1].items,workspaceID,current,window.location.hash,preparedRef.current?.quote.project_id,creatingRef.current||!!uploadStatus||!!resumeFile.current));
 }
 function acceptSession(value:Session){setSession(value);configureSession(value);const preferred=sessionStorage.getItem(`tulshe:workspace:${value.user.id}`);const id=value.workspaces.some(item=>item.id===preferred)?preferred!:value.workspaces[0]?.id??'';configureWorkspace(id);setWorkspaceID(id);setLoginOpen(false);setSessionChecked(true);setNotice('Workspace connected. Your work stays private.');}
 useEffect(()=>{const address=new URL(location.href);const identityError=identityErrorMessage(address.searchParams.get('auth_error'));if(identityError){setError(identityError);address.searchParams.delete('auth_error');window.history.replaceState({},'',address.pathname+address.search+address.hash);}request<AuthConfig>('/v1/auth/config').then(setAuthConfig).catch(()=>{});api.me().then(acceptSession).catch(()=>setSessionChecked(true));const hash=window.location.hash.split('/')[1] as Section;if(['create','history','projects','jobs','account','staff','model-lab'].includes(hash))setSection(hash);},[]);
 useEffect(()=>{const changed=()=>{setRouteVersion(v=>v+1);const page=window.location.hash.split('/')[1] as Section;if(['create','history','projects','jobs','account','staff','model-lab'].includes(page))setSection(page);};window.addEventListener('popstate',changed);window.addEventListener('hashchange',changed);return ()=>{window.removeEventListener('popstate',changed);window.removeEventListener('hashchange',changed);};},[]);
 useEffect(()=>{
  if(!session||!workspaceID||!capabilities.length)return;
  const routeHash=window.location.hash,route=routeHash.split('/');
  if(route[1]!=='jobs')return;
  let id='';
  try{id=route[2]?decodeURIComponent(route[2]):'';}catch{setError('This creation link is unavailable.');return;}
  const generation=scope.current;
  let active=true;
  const current=()=>active&&generation===scope.current&&window.location.hash===routeHash;
  if(route[1]==='jobs'&&id){
   api.job(id).then(job=>{
    if(!current())return;
    setActiveJob(current=>mergeJobSnapshot(current,job));setSection('jobs');
    if(route[3]==='sources'){const evidence=job.result?.report?.sources.find(s=>s.id===decodeURIComponent(route[4]??''));if(evidence)setSource(evidence);}
   }).catch(error=>{if(current())report(error);});
  }
  return()=>{active=false;};
 },[routeVersion,workspaceID,session?.user.id,capabilities.length]);
 useEffect(()=>{
  if(!session||!workspaceID||projectsScope!==workspaceProjectsScope)return;
  const route=resolveProjectRoute(window.location.hash,projects,workspaceID,true);
  if(route.kind==='project'&&!preparedRef.current&&!creatingRef.current&&!uploadStatus&&!resumeFile.current&&projectID!==route.project.id){
   setProjectID(route.project.id);setNotice(`Selected ${route.project.name}.`);
  }
 },[routeVersion,workspaceID,session?.user.id,projects,projectsScope,workspaceProjectsScope,projectID,busy,submissionPhase,uploadStatus]);
 useLayoutEffect(()=>{
  if(!session||!workspaceID)return;
  chatEpoch.current+=1;chatBinding.current=null;chatOpening.current=null;chatPending.current=false;chatTurn.current=null;chatSend.current=false;setChatDetail(null);setRecentChats([]);setHistoryChats([]);setHistoryCursor(null);setChatLoading(false);
  scope.current+=1;configureWorkspace(workspaceID);if(session.workspaces.some(item=>item.id===workspaceID))storeAccountValue(session.user.id,`tulshe:workspace:${session.user.id}`,workspaceID);draftRevision.current+=1;
  setCapabilities([]);setCatalog(null);setProjects([]);setProjectsScope('');setJobs([]);setWallet(null);setActiveJob(null);setProjectID('');
  setAttachments([]);setMissingAttachments([]);setDraftOrigin(null);setPendingFiles([]);setConditioning(emptyConditioning());setProjectAssets([]);setSafetyCaseID('');resumeFile.current=null;setProviderConsent(false);setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setError('');
  preparationOwner.current=null;setBusy(value=>value==='prepare-model'?'':value);
  try{const storedPreparation=sessionStorage.getItem(preparationKey(session.user.id,workspaceID)),restoredPreparation=restorePreparation(storedPreparation,session.user.id,workspaceID);
   setModelPreparation(restoredPreparation);setPreparationInvalid(storedPreparation!==null&&restoredPreparation===null);
  }catch{setModelPreparation(null);setPreparationInvalid(true);}setPreparationCatalogLoading(false);
  const generation=scope.current;const key=`tulshe:draft:${session.user.id}:${workspaceID}`;draftLoaded.current='';
  try{
   const draft=JSON.parse(sessionStorage.getItem(key)??'{}');
   setProjectID(draft.projectID??'');setPrompt(draft.prompt??'');setLyrics(draft.lyrics??'');setStyle(draft.style??'');setGroup(draft.group==='audio'?'music':draft.group??'text');setParameters(draft.parameters??{});
   if(draft.conditioning&&typeof draft.conditioning==='object')setConditioning({...emptyConditioning(),...draft.conditioning,acceptedAt:''});
   setDraftOrigin(readDraftOrigin(draft.origin,draft.projectID??'',draft.group??'text'));
   setDifficulty(['simple','standard','advanced'].includes(draft.difficulty)?draft.difficulty:'standard');setCapabilityID(draft.capabilityID??'auto');
   const prepared=restoreCreation(sessionStorage.getItem(`tulshe:submission:${session.user.id}:${workspaceID}`),workspaceID);
   const pairAssetIDs=restoredPairAssetIDs(prepared),attachmentIDs=pairAssetIDs??draft.attachment_ids;
   if(Array.isArray(attachmentIDs)){const ids=attachmentIDs.slice(0,20) as string[];setMissingAttachments(ids);Promise.allSettled(ids.map(id=>api.asset(id))).then(results=>{if(generation===scope.current&&draftLoaded.current===key){setAttachments(results.flatMap(result=>result.status==='fulfilled'?[result.value]:[]));setMissingAttachments(ids.filter((_,index)=>results[index].status!=='fulfilled'));}});}
   if(prepared){
    preparedRef.current=prepared;setQuote(prepared.quote);setSubmissionPhase(prepared.phase);setPrompt(prepared.quote.input.prompt);if(pairAssetIDs!==null)setParameters({...prepared.quote.parameters});
    setGroup(creationType(prepared.quote.mode));setProjectID(prepared.quote.project_id);setDraftOrigin(prepared.quote.parent_job_id?{parent_job_id:prepared.quote.parent_job_id,project_id:prepared.quote.project_id,capability_id:prepared.quote.capability_id,model_id:prepared.quote.model_id,confirm_model:false}:null);setConditioning({reference:prepared.quote.input.reference_asset_id??'',master:prepared.quote.input.master_asset_id??'',offset:prepared.quote.input.master_offset_ms??0,subject:prepared.quote.input.performer_consent?.subject_id??'',evidence:prepared.quote.input.performer_consent?.evidence_id??'',acceptedAt:prepared.quote.input.performer_consent?.accepted_at??''});
    setCapabilityID(prepared.quote.routing?.selection==='auto'?'auto':prepared.quote.capability_id);
    setDifficulty((prepared.quote.routing?.difficulty??'standard') as Difficulty);
    if(prepared.phase==='uncertain')setNotice('Recover your previous submission with Retry creation. It uses the same job request.');
   }
  }catch{setDraftOrigin(null);setPrompt('');setParameters({});setCapabilityID('auto');setDifficulty('standard');}
  draftLoaded.current=key;loadWorkspace().catch(report);
  synchronizePendingUploads().then(value=>{if(generation===scope.current)setPendingFiles(value);}).catch(error=>{if(generation===scope.current)report(error);});
 },[workspaceID,session?.user.id]);
 useEffect(()=>{
  if(!session||!workspaceID)return;
  const key=`tulshe:draft:${session.user.id}:${workspaceID}`;
  if(draftLoaded.current===key)storeAccountValue(session.user.id,key,JSON.stringify({prompt,lyrics,style,group,projectID,parameters,difficulty,capabilityID,origin:draftOrigin,conditioning:{...conditioning,acceptedAt:''},attachment_ids:[...new Set([...attachments.map(asset=>asset.id),...missingAttachments])]}),{workspaceID,projectID});
 },[prompt,lyrics,style,group,projectID,parameters,difficulty,capabilityID,draftOrigin,conditioning,attachments,missingAttachments,session?.user.id,workspaceID]);
 useEffect(()=>{if(!session||!workspaceID)return;const update=()=>{setPendingFiles(pendingUploads());setActiveUploads(activeUploadIDs());};window.addEventListener('tulshe:uploads',update);return ()=>window.removeEventListener('tulshe:uploads',update);},[session?.user.id,workspaceID]);
 useEffect(()=>{const changed=()=>setOnline(navigator.onLine);window.addEventListener('online',changed);window.addEventListener('offline',changed);return()=>{window.removeEventListener('online',changed);window.removeEventListener('offline',changed);};},[]);
 useEffect(()=>{
  const generation=++projectAssetFeed.current,controller=new AbortController();projectAssetAbort.current=controller;
  setProjectAssets(items=>items.filter(asset=>asset.workspace_id===workspaceID&&asset.project_id===projectID));setProjectAssetsCursor(null);setProjectAssetsLoading(false);setProjectAssetsError('');
  if(session&&projectID&&(selected?.conditioning||simpleImageReference)){
   setProjectAssetsLoading(true);
   projectAssetPage(projectID,null,controller.signal).then(page=>{if(generation===projectAssetFeed.current&&!controller.signal.aborted){setProjectAssets(items=>mergeProjectAssets(items,page.items));setProjectAssetsCursor(page.next_cursor);}})
    .catch(error=>{if(generation===projectAssetFeed.current&&!controller.signal.aborted){setProjectAssetsError('Source files could not be loaded. Refresh to try again.');report(error);}})
    .finally(()=>{if(generation===projectAssetFeed.current&&!controller.signal.aborted)setProjectAssetsLoading(false);});
  }
  return()=>{controller.abort();if(generation===projectAssetFeed.current)projectAssetFeed.current++;};
 },[session?.user.id,workspaceID,projectID,selected?.id,simpleImageReference,attachments.length,projectAssetsRevision]);
 useEffect(()=>{
  if(!session||!projectID||!selected?.conditioning&&!simpleImageReference)return;
  const generation=projectAssetFeed.current,controller=new AbortController();
  hydrateProjectAssets(projectID,[],[conditioning.reference,conditioning.master],controller.signal).then(files=>{if(generation===projectAssetFeed.current&&!controller.signal.aborted)setProjectAssets(items=>mergeProjectAssets(items,files));})
   .catch(error=>{if(generation===projectAssetFeed.current&&!controller.signal.aborted){setProjectAssetsError('Selected source files could not be loaded. Refresh to try again.');report(error);}});
  return()=>controller.abort();
 },[session?.user.id,workspaceID,projectID,selected?.id,simpleImageReference,conditioning.reference,conditioning.master,projectAssetsRevision]);
 // Observe safety/validation of the selected upload, then let the automatic
 // reference preparation proceed. Only reads are retried, never uploads/jobs.
 const scanningConditionedSources=JSON.stringify(projectAssets.filter(asset=>[conditioning.reference,conditioning.master].includes(asset.id)&&asset.workspace_id===workspaceID&&asset.project_id===projectID&&['uploading','scanning'].includes(asset.state)).map(asset=>asset.id));
 useEffect(()=>{
  const ids=JSON.parse(scanningConditionedSources)as string[];if(!ids.length||!session||!projectID)return;
  const generation=projectAssetFeed.current;let stopped=false,pending=false;
  const poll=async()=>{if(stopped||pending||generation!==projectAssetFeed.current)return;pending=true;
   try{const results=await Promise.allSettled(ids.map(id=>api.asset(id)));if(stopped||generation!==projectAssetFeed.current)return;
    const files=results.flatMap(result=>result.status==='fulfilled'&&ids.includes(result.value.id)&&result.value.workspace_id===workspaceID&&result.value.project_id===projectID?[result.value]:[]);
    if(files.length)setProjectAssets(items=>mergeProjectAssets(items,files));
   }finally{pending=false;}
  };
  const timer=window.setInterval(()=>void poll(),2000);return()=>{stopped=true;window.clearInterval(timer);};
 },[scanningConditionedSources,session?.user.id,workspaceID,projectID,selected?.id]);
 // Normalize accepted uploads without a preparation/crop approval step. The
 // immutable copy preserves the original; the model fits it to the video shape.
 async function createCompatibleReference(retry=false){
  const original=selectedReference;
  if(!session||!original||!selected||referenceCopyOwner.current||composerLocked||!!preparedRef.current||!canCreate(workspace?.role)||selectedProject?.is_archived||!referenceCopyAvailable||!retry&&referenceCopyKeys.current.has(referenceCopyContext))return;
  const context=referenceCopyContext,capability=selected,owner={};referenceCopyOwner.current=owner;
  const key=referenceCopyKeys.current.get(context)??crypto.randomUUID();referenceCopyKeys.current.set(context,key);
  const observed=visibleReferenceCopy?.asset;
  setReferenceCopyResult({context,pending:true,...(observed?{asset:observed}:{})});setBusy('reference-copy');setError('');
  const current=()=>referenceCopyOwner.current===owner&&liveReferenceCopyContext.current===context;
  try{
   const copy=observed?await api.asset(observed.id):capability.conditioning?.target==='flux2-klein-reference'
    ?await api.imageReferenceCopy(original.id,key):await api.referenceCopy(original.id,key);
   if(!compatibleReferenceCopy(capability,original,copy))throw new Error('The prepared image could not be verified. The original file is preserved. Retry image preparation.');
   referenceCopyCache.current.set(context,copy);if(!current())return;
   setProjectAssets(items=>mergeProjectAssets(items,[copy]));setReferenceCopyResult({context,asset:copy});
   if(copy.state==='ready'){setConditioning(value=>value.reference===original.id?{...value,reference:copy.id,acceptedAt:''}:value);invalidateQuote();setNotice('Reference prepared automatically. The original file is preserved.');}
  }catch(error){if(current()){setReferenceCopyResult({context,...(observed?{asset:observed}:{}),failed:true});report(error);}}
  finally{if(referenceCopyOwner.current===owner){referenceCopyOwner.current=null;setBusy(value=>value==='reference-copy'?'':value);}}
 }
 useEffect(()=>{
  if(section!=='create'||!referenceCopyAvailable||preparedRef.current||chatLoading||uploadStatus||composerLocked||!canCreate(workspace?.role)||selectedProject?.is_archived)return;
  const cached=referenceCopyCache.current.get(referenceCopyContext);
  if(cached&&selectedReference&&selected&&compatibleReferenceCopy(selected,selectedReference,cached)){
   if(visibleReferenceCopy?.asset?.id!==cached.id||visibleReferenceCopy.asset.state!==cached.state)setReferenceCopyResult({context:referenceCopyContext,asset:cached});
   if(cached.state==='ready'){
    setProjectAssets(items=>mergeProjectAssets(items,[cached]));setConditioning(value=>value.reference===selectedReference.id?{...value,reference:cached.id,acceptedAt:''}:value);invalidateQuote();
   }
  }else if(!referenceCopyAttempted||referenceCopyResult?.context!==referenceCopyContext)void createCompatibleReference(true);
 },[referenceCopyContext,referenceCopyAvailable,referenceCopyAttempted,composerLocked,chatLoading,uploadStatus,section,selectedProject?.is_archived,workspace?.role]);
 // A scanning copy is observed through GETs. Never repeat a copy POST or require
 // users to refresh source files/select the same image again when scanning ends.
 useEffect(()=>{
  const original=selectedReference,capability=selected,observed=visibleReferenceCopy?.asset;
  if(!original||!capability||observed?.state!=='scanning'||visibleReferenceCopy?.failed||referenceCopyOwner.current)return;
  const context=referenceCopyContext;let stopped=false,pending=false,failures=0;
  const current=()=>!stopped&&liveReferenceCopyContext.current===context;
  const poll=async()=>{
   if(pending||!current())return;pending=true;
   try{
    const copy=await api.asset(observed.id);if(!current())return;
    if(!compatibleReferenceCopy(capability,original,copy))throw new Error('The prepared reference changed. Choose the original image again.');
    failures=0;referenceCopyCache.current.set(context,copy);setProjectAssets(items=>mergeProjectAssets(items,[copy]));setReferenceCopyResult({context,asset:copy});
    if(copy.state==='ready'){setConditioning(value=>value.reference===original.id?{...value,reference:copy.id,acceptedAt:''}:value);invalidateQuote();setNotice('Reference prepared automatically. The original file is preserved.');}
   }catch(error){if(current()&&++failures>=3){setReferenceCopyResult({context,asset:observed,failed:true});report(error);}}
   finally{pending=false;}
  };
  const timer=window.setInterval(()=>void poll(),2000);return()=>{stopped=true;window.clearInterval(timer);};
 },[referenceCopyContext,visibleReferenceCopy?.asset?.id,visibleReferenceCopy?.asset?.state,visibleReferenceCopy?.failed,busy]);
 async function loadOlderProjectFiles(){
  if(projectAssetsLoading||projectAssetsCursor===null)return;
  const generation=projectAssetFeed.current,controller=projectAssetAbort.current;
  setProjectAssetsLoading(true);setProjectAssetsError('');
  try{const page=await projectAssetPage(projectID,projectAssetsCursor,controller?.signal);if(generation!==projectAssetFeed.current||controller?.signal.aborted)return;setProjectAssets(items=>mergeProjectAssets(items,page.items));setProjectAssetsCursor(page.next_cursor);}
  catch(error){if(generation===projectAssetFeed.current&&!controller?.signal.aborted){setProjectAssetsError('Older source files could not be loaded. Try again.');report(error);}}
  finally{if(generation===projectAssetFeed.current&&!controller?.signal.aborted)setProjectAssetsLoading(false);}
 }
 useEffect(()=>{if(!attachments.some(asset=>['uploading','scanning'].includes(asset.state)))return;const generation=scope.current;const timer=setInterval(()=>{Promise.allSettled(attachments.filter(asset=>['uploading','scanning'].includes(asset.state)).map(asset=>api.asset(asset.id))).then(results=>{if(generation!==scope.current)return;setAttachments(current=>current.map(asset=>results.find(result=>result.status==='fulfilled'&&result.value.id===asset.id)?.status==='fulfilled'?(results.find(result=>result.status==='fulfilled'&&result.value.id===asset.id) as PromiseFulfilledResult<Asset>).value:asset));});},2000);return ()=>clearInterval(timer);},[attachments,workspaceID]);
 useEffect(()=>{if(!activeJob || terminal(activeJob.state))return;const id=activeJob.id,generation=scope.current;let disposed=false,observed=activeJob,refreshing=false;const controller=new AbortController();setConnected(true);
  const current=()=>!disposed&&generation===scope.current;
  const refresh=async()=>{if(refreshing)return current()&&!terminal(observed.state);refreshing=true;try{const job=await api.job(id);if(!current())return false;observed=mergeJobSnapshot(observed,job);setActiveJob(value=>value?.id===id?mergeJobSnapshot(value,job):value);if(activityHidden(observed))setSource(null);setJobs(items=>[observed,...items.filter(i=>i.id!==id)]);if(terminal(observed.state)){setCancelPending(false);api.credits().then(w=>{if(current())setWallet(w);}).catch(()=>{});}return !terminal(observed.state);}catch(e){if(current())report(e);return current();}finally{refreshing=false;}};
  async function live(){
   while(current()&&!terminal(observed.state)){
    try{await streamJob(id,observed.event_cursor,event=>{if(!current())return;observed=applyEvent(observed,event);setActiveJob(value=>value?.id===id?applyEvent(value,event):value);},controller.signal,()=>{if(current())setConnected(true);});}
    catch{if(!current())return;}
    if(!current()||terminal(observed.state))return;
    setConnected(false);if(!await refresh())return;
    await new Promise(resolve=>window.setTimeout(resolve,1500));
   }
  }
  void live();const poll=setInterval(()=>{void refresh();},1500);return ()=>{disposed=true;controller.abort();clearInterval(poll);};
 },[activeJob?.id,activeJob && terminal(activeJob.state),workspaceID]);
 // Keep earlier concurrent responses current after a newer job becomes active.
 useEffect(()=>{
  const ids=JSON.parse(backgroundChatJobs)as string[];if(!ids.length)return;
  const generation=scope.current,chatGeneration=chatEpoch.current;let stopped=false,pending=false;
  const current=()=>!stopped&&generation===scope.current&&chatGeneration===chatEpoch.current;
  async function refresh(){
   if(pending||!current())return;pending=true;
   try{
    const results=await Promise.allSettled(ids.map(id=>api.job(id)));if(!current())return;
    const updates=new Map(results.flatMap(result=>result.status==='fulfilled'?[[result.value.id,result.value]as const]:[]));
    if(updates.size)setJobs(items=>items.map(job=>updates.has(job.id)?mergeJobSnapshot(job,updates.get(job.id)!):job));
   }finally{pending=false;}
  }
  void refresh();const timer=window.setInterval(()=>void refresh(),3000);
  return()=>{stopped=true;window.clearInterval(timer);};
 },[backgroundChatJobs,activeJob?.id,session?.user.id,workspaceID,chatDetail?.chat.id,section]);
 useEffect(()=>{if(activeJob && terminal(activeJob.state)){const generation=scope.current;setCancelPending(false);api.job(activeJob.id).then(job=>{if(generation!==scope.current)return;setActiveJob(current=>current?.id===job.id?mergeJobSnapshot(current,job):current);if(activityHidden(job))setSource(null);setJobs(items=>[job,...items.filter(i=>i.id!==job.id)]);}).catch(e=>{if(generation===scope.current)report(e);});api.credits().then(value=>{if(generation===scope.current)setWallet(value);}).catch(e=>{if(generation===scope.current)report(e);});}},[activeJob?.id,activeJob && terminal(activeJob.state)]);
 async function login(userID:string){setBusy('login');setError('');try{acceptSession(await api.login(userID));}catch(e){report(e);}finally{setBusy('');}}
 async function logout(){try{await api.logout();}catch(e){report(e);return;}configureSession(null);scope.current+=1;preparationOwner.current=null;setModelPreparation(null);setPreparationInvalid(false);setPreparationCatalogLoading(false);setBusy(value=>value==='prepare-model'?'':value);setSession(null);setModelPreparation(null);setCapabilities([]);setCatalog(null);setProjects([]);setProjectsScope('');setJobs([]);setWallet(null);setActiveJob(null);setPrompt('');setLyrics('');setStyle('');setAttachments([]);setMissingAttachments([]);setDraftOrigin(null);setPendingFiles([]);setUploadStatus('');setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setSource(null);setProviderConsent(false);setNotice('Signed out.');}
 async function createProject(name=projectName){if(!name.trim())return;setBusy('project');try{const project=await api.createProject(name.trim());setProjects(items=>[project,...items]);setProjectID(project.id);setProjectName('');setNotice('Project created.');}catch(e){report(e);}finally{setBusy('');}}
 function rememberModelPreparation(value:PreparationDraft){
  storeAccountValue(value.user_id,preparationKey(value.user_id,value.workspace_id),JSON.stringify(value),{workspaceID:value.workspace_id,projectID:''});setModelPreparation(value);
 }
 async function showPreparationReady(value:PreparationDraft,generation:number,cancelled=()=>false){
  const current=()=>!cancelled()&&generation===scope.current;setPreparationCatalogLoading(true);
  let ready=false;
  try{ready=await refreshPreparationReady(value,{catalog:api.capabilities,current,apply:feed=>{setCapabilities(feed.capabilities);setCatalog(feed);},pause:milliseconds=>new Promise(resolve=>window.setTimeout(resolve,milliseconds))});}catch(error){if(current()){autoPreparationIntent.current=null;report(error);}return;}finally{if(current())setPreparationCatalogLoading(false);}
  if(current()){
   if(!ready)autoPreparationIntent.current=null;
   setNotice(ready&&autoPreparationIntent.current?'Model loaded. Checking your creation…':'Preparation finished. Click Create when the model is available.');
  }
 }
 async function prepareSelectedModel(continueCreation=false){
  if(!session||!selected||preparingModel||busy||preparationInvalid||submissionLocked||creatingRef.current||preparationOwner.current!==null||!canCreate(workspace?.role))return;
  if(!mayStartPreparation(modelPreparation,selected.id)){setError('An earlier model preparation is unconfirmed. Choose its model and check the original request before preparing another.');return;}
  const generation=scope.current,user=session.user.id,targetWorkspace=workspaceID;
  const original=preparationRecovery?modelPreparation!:newPreparation(selected,user,targetWorkspace,crypto.randomUUID());
  try{rememberModelPreparation({...original,state:original.id?original.state:'sending'});}catch{setError('The original preparation could not be saved. No model preparation was submitted.');return;}
  if(continueCreation)autoPreparationIntent.current={generation,revision:draftRevision.current,draft:preparationDraft(),choice:capabilityID,key:original.key,capability_id:selected.id,profile_id:original.profile_id};
  const owner={};preparationOwner.current=owner;setBusy('prepare-model');setError('');
  try{const result=original.id?await api.modelPreparation(original.id):await api.prepareModel(original.body.capability_id,original.key);
   if(generation!==scope.current)return;const accepted=acceptPreparation(original,result);rememberModelPreparation(accepted);setPreparationPollVersion(value=>value+1);if(accepted.state==='ready')await showPreparationReady(accepted,generation);
  }catch(e){if(generation!==scope.current)return;rememberModelPreparation({...original,state:original.id?original.state:'unknown'});report(e);}
  finally{if(preparationOwner.current===owner){preparationOwner.current=null;setBusy(value=>value==='prepare-model'?'':value);}}
 }
 useEffect(()=>{
  const original=modelPreparation;if(!original?.id)return;
  const generation=scope.current;let cancelled=false;let deadline=preparationDeadline(original);
  if(original.state==='ready'){
   if(preparationOwner.current===null&&Date.parse(original.result?.ready_until??'')>Date.now())void showPreparationReady(original,generation,()=>cancelled);
   return()=>{cancelled=true;};
  }
  if(!['queued','preparing'].includes(original.state))return;
  async function poll(){
   let current=original!;
   while(!cancelled&&generation===scope.current&&Date.now()<deadline){
    await new Promise(resolve=>window.setTimeout(resolve,1000));if(cancelled||generation!==scope.current)return;
    try{const value=acceptPreparation(current,await api.modelPreparation(current.id!));if(cancelled||generation!==scope.current)return;
     rememberModelPreparation(value);current=value;deadline=preparationDeadline(value);
     if(value.state==='ready'){await showPreparationReady(value,generation,()=>cancelled);return;}
     if(!['queued','preparing'].includes(value.state))return;
    }catch(e){if(!cancelled&&generation===scope.current){rememberModelPreparation({...current,state:'unknown'});report(e);}return;}
   }
   if(!cancelled&&generation===scope.current)rememberModelPreparation({...current,state:'unknown'});
  }
  void poll();return()=>{cancelled=true;};
 },[modelPreparation?.id,preparationPollVersion,workspaceID,session?.user.id]);
 async function create(){
  if(!session){setLoginOpen(true);return;}
  if(creatingRef.current||videoPromptCheck.current||referenceCopyOwner.current)return;
  // Validate a new video source before appending a chat turn or loading/planning.
  if(group==='video'&&!preparedRef.current){const invalid=videoFormatError(selected,selectedVideoParameters)??referencePreparationError??conditioningError(selected,conditioning,projectAssets,projectID,creationParameters(selected,parameters));if(invalid){setError(invalid);return;}}
  if(group==='image'&&!preparedRef.current&&(imageReferenceError||referencePreparationError)){setError(imageReferenceError??referencePreparationError!);return;}
  if(hostedTextSelected&&!preparedRef.current){const invalid=freshInputError??(!available?'The selected provider model is unavailable. Choose an available model.':null)??(!providerConsent?'Accept the provider handling terms to create with this model.':null);if(invalid){setError(invalid);return;}}
  if(chatEnabled){if(chatLoading||chatPending.current)return;if(!preparedRef.current&&chatTurn.current?.key!==chatIntentKey()){await prepareChatTurn();return;}}
  if(group==='video'&&videoDurations.length>0&&!videoDurationState.current.state.valid){setError(videoDurationState.current.state.error??'Choose a supported duration in whole seconds.');return;}
  // Accepted/uncertain admissions recover their original quote and key. New
  // video drafts are checked before loading a model, creating a quote or holding credits.
  if(semanticVideo&&(!preparedRef.current||preparedNeedsRefresh(preparedRef.current,Date.now(),displayedModel))){
   if(freshInputError){setError(freshInputError);return;}
   if(Array.from(prompt).length>videoPromptLimit){setError(`Use ${videoPromptLimit} characters or fewer for this video request.`);return;}
   const approved=semanticApproved.current;
   if(!approved||approved.context!==videoDraftContext()){await semantic.start();return;}
  }
  if(group==='video'&&!semanticVideo&&(!preparedRef.current||preparedNeedsRefresh(preparedRef.current,Date.now(),displayedModel))){
   if(freshInputError){setError(freshInputError);return;}
   const context=videoDraftContext(),revision=draftRevision.current;
   const current=()=>liveVideoDraft.current===context&&draftRevision.current===revision;
   let guidance=videoPromptAnalysis.current?.context===context?videoPromptAnalysis.current.result:null;
   if(!guidance){
    const owner={controller:new AbortController(),generation:scope.current};videoPromptCheck.current=owner;setBusy('check-video-prompt');setError('');
    const timeout=window.setTimeout(()=>owner.controller.abort(),15000);
    try{
     const raw=await request<unknown>('/v1/video-prompts/analyze',{method:'POST',body:JSON.stringify({prompt,has_reference:!!conditioning.reference,has_master:!!conditioning.master}),signal:owner.controller.signal});
     if(!current())return;
     guidance=parseVideoPromptGuidance(raw);
     if(!guidance||guidance.selected_sources.reference!==!!conditioning.reference||guidance.selected_sources.master!==!!conditioning.master||!guidance.suggested_prompt.startsWith(prompt))throw new Error('The video prompt check could not be verified. Try Create again.');
     videoPromptAnalysis.current={context,result:guidance};
    }catch(problem){if(current())report(problem instanceof DOMException&&problem.name==='AbortError'?new Error('The prompt check timed out. Try Create again; no video was submitted.'):problem);return;}
    finally{window.clearTimeout(timeout);if(videoPromptCheck.current===owner){videoPromptCheck.current=null;setBusy(value=>value==='check-video-prompt'?'':value);}}
   }
   if(!current())return;
   if(!guidance.sufficient){showVideoGuidance(guidance);return;}
   setVideoGuidance(null);setSuggestedVideoPrompt('');
  }
  if(preparationAction){
   if(continueAfterPreparation&&(!prompt.trim()||freshInputError)){setError(freshInputError??'Enter a prompt before creating.');return;}
   await prepareSelectedModel(continueAfterPreparation);return;
  }
  if(!prompt.trim())return;
  if(!preparedRef.current&&!selected)return;
  const quoteParameters=creationParameters(selected,parameters);
  if(!preparedRef.current||isPairImage(selected)&&preparedRef.current.phase==='ready'){const invalid=originError||imageReferenceError||promptEnvelopeError(selected,prompt)||validateCreationParameters(selected,quoteParameters)||imageError||promptFileError(selected,attachments,quoteParameters)||conditioningError(selected,conditioning,projectAssets,projectID,creationParameters(selected,parameters));if(invalid){setError(invalid);return;}}
  if(selected?.external&&!providerConsent&&!preparedRef.current){setError('Accept the provider handling terms to create with this model.');return;}
  const generation=scope.current,revision=draftRevision.current;
  const storageKey=`tulshe:submission:${session.user.id}:${workspaceID}`;
  const isCurrent=()=>scope.current===generation&&draftRevision.current===revision;
  let prepared=preparedRef.current;
  let unseenAvailability=false;
  const remember=(value:PreparedCreation)=>{preparedRef.current=value;setSubmissionPhase(value.phase);storeAccountValue(session.user.id,storageKey,JSON.stringify(value),{workspaceID:value.quote.workspace_id,projectID:value.quote.project_id});};
  const clear=()=>{sessionStorage.removeItem(storageKey);if(isCurrent()){preparedRef.current=null;setSubmissionPhase(null);setQuote(null);}};
  creatingRef.current=true;setBusy('create');setError('');setNotice('');
  try{
   const admissionNow=Date.now();
   if(prepared&&preparedNeedsRefresh(prepared,admissionNow,displayedModel)){unseenAvailability=!preparedAvailabilityValid(prepared.quote,admissionNow,displayedModel);clear();prepared=null;}
   if(!prepared){
    if(!selected)throw new APIError(409,'route_unavailable','The previous price is no longer usable. Choose an available model for a fresh price.');
    let id=chatEnabled?(chatTurn.current?.projectID??chatBinding.current?.chat.project_id??''):projectID;
    if(chatEnabled&&!id)throw new Error('Open the conversation again before sending a message.');
    if(!id){const project=await api.createProject(prompt.trim().split(/\s+/).slice(0,5).join(' '));if(!isCurrent())return;setProjects(items=>[project,...items]);setProjectID(project.id);id=project.id;}
    const consent=selected!.external?{accepted:providerConsent,provider:selected!.provider??'',region:String(selected!.provider_details?.region??''),policy_version:String(selected!.provider_details?.policy_version??''),retention_policy:String(selected!.provider_details?.retention??''),accepted_at:new Date().toISOString()}:undefined;
    const task=capabilityID==='auto'?defaultTask(group):creationTask(selected!.mode);
    const fresh=await api.quote(id,capabilityID,prompt,quoteParameters,selected?.conditioning?[]:attachments.map(asset=>asset.id),consent,{mode_group:group,task_type:task,difficulty,selection:capabilityID==='auto'?'auto':'explicit'},{...(selected?.inputs?.includes('lyrics')?{lyrics}:{}),...(selected?.inputs?.includes('style')?{style}:{}),...conditioningInput(selected,conditioning)},draftOrigin?.parent_job_id,semanticVideo&&semanticApproved.current?{video_plan_id:semanticApproved.current.plan.id,video_approval_id:semanticApproved.current.plan.approval_id!}:undefined,chatEnabled&&chatTurn.current?{chat_id:chatTurn.current.chatID,chat_turn_id:chatTurn.current.turnID}:undefined);
    if(!isCurrent())return;
    if(creationTask(fresh.mode)!==task||fresh.routing?.task_type!==undefined&&fresh.routing.task_type!==task)throw new APIError(409,'task_changed','The quoted model does not support this task. Refresh models before creating. Your draft is saved.');
    if((fresh.parent_job_id??null)!==(draftOrigin?.parent_job_id??null))throw new APIError(409,'draft_lineage_changed','The source of this draft changed. Return to the source creation and restore it again.');
    if(!sameDocumentInputs(fresh,attachments))throw new APIError(409,'document_sources_changed','The selected workspace files changed. Refresh them before creating.');
    if(!samePairInputs(fresh,attachments))throw new APIError(409,'image_sources_changed','The two reference images or their order changed. Refresh the attachments before creating.');
    if(executionLimit(selected?.limits)!==null&&executionLimit(fresh.limits)===null)throw new APIError(409,'generation_limit_unavailable','The current generation time limit is unavailable. Refresh models before creating. Your draft is saved.');
    if(quoteExpired(fresh))throw new APIError(409,'stale_quote','The price expired before creation. Your draft is saved; try Create again.');
    if(capabilityID!=='auto'&&(fresh.capability_id!==capabilityID||fresh.model_id!==selected!.model_id))throw new APIError(409,'model_changed','The selected model changed. Refresh the page and choose a model to continue. Your draft is saved.');
    if(selected.external&&!sameProviderTransferTerms(fresh,selected)){setProviderConsent(false);throw new APIError(409,'provider_terms_changed','The provider identity or sharing terms changed. Refresh models and approve the current sharing terms before sending.');}
    prepared={quote:fresh,key:crypto.randomUUID(),phase:'ready'};remember(prepared);
    if(unseenAvailability||!sameDisplayedTerms(fresh,selected!,catalog?.price_version,catalog?.routing?.version)){
     setQuote(fresh);setNotice('The model, credit, generation time or availability terms changed. The updated details are shown below. Click Create to use them.');return;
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
   if(selected?.mode==='text'&&selected.external===true||prepared.quote.mode==='text'&&prepared.quote.route.startsWith('live-provider-text-'))setTextProviderConsent(null);
   clear();if(!isCurrent())return;
   semantic.reset(false);semanticApproved.current=null;
   setActiveJob(job);setJobs(items=>[job,...items.filter(item=>item.id!==job.id)]);
   if(chatEnabled&&chatTurn.current){const intent=chatTurn.current;if(job.chat_id!==intent.chatID||job.chat_turn_id!==intent.turnID)throw new Error('The response belongs to another conversation. Refresh this chat.');const detail=chatBinding.current;if(detail?.chat.id===intent.chatID){const next={...detail,turns:detail.turns.map(t=>t.id===intent.turnID?{...t,job_id:job.id}:t)};chatBinding.current=next;setChatDetail(next);}sessionStorage.removeItem(`tulshe:chat-turn:${session.user.id}:${workspaceID}:${intent.chatID}`);chatTurn.current=null;setPrompt('');setLyrics('');setStyle('');void refreshChats();}else navigate('jobs',job.id);
   setNotice('Creation started. You can return to this job at any time.');
   api.credits().then(value=>{if(generation===scope.current)setWallet(value);}).catch(error=>{if(generation===scope.current)report(error);});
  }catch(error){
   if(prepared?.phase==='submitting'){
    const definite=definiteAdmissionRejection(error);
    if(definite){
     clear();
     if(error instanceof APIError&&error.status===503)api.capabilities().then(value=>{if(isCurrent())setCatalog(value);}).catch(()=>{});
    }
    else{
     const uncertain:PreparedCreation={...prepared,phase:'uncertain'};storeAccountValue(session.user.id,storageKey,JSON.stringify(uncertain),{workspaceID:uncertain.quote.workspace_id,projectID:uncertain.quote.project_id});
     if(isCurrent()){preparedRef.current=uncertain;setQuote(uncertain.quote);setSubmissionPhase('uncertain');}
    }
   }
   if(!isCurrent())return;
   if(prepared?.phase==='submitting'&&!(error instanceof APIError))setError('Connection interrupted. Retry creation to recover the same job without a second charge.');
   else if(!(error instanceof APIError&&error.code==='video_prompt_needs_detail'&&showVideoGuidance(error.details?.video_prompt_guidance)))report(error);
  }finally{creatingRef.current=false;if(generation===scope.current)setBusy('');else setBusy(value=>value==='create'?'':value);}
 }
 useEffect(()=>{
  const approval=videoApproval.current;if(!approval)return;
  videoApproval.current=null;
  if(approval.context===liveVideoDraft.current&&approval.revision===draftRevision.current&&group==='video'&&section==='create'&&!composerLocked&&!invalidVideoDuration)void create();
 },[videoApprovalVersion,prompt,parameters,conditioning,projectID,capabilityID,difficulty,section,workspaceID,session?.user.id]);
 useEffect(()=>{
  const intent=autoPreparationIntent.current;if(!intent)return;
  if(!autoPreparationCurrent(intent,{generation:scope.current,revision:draftRevision.current,draft:preparationDraft(),choice:capabilityID,capability:selected,preparation:modelPreparation,creating:section==='create'})){
   autoPreparationIntent.current=null;setNotice('Your draft or model details changed while loading. Click Create to use the current details.');return;
  }
  if(modelPreparation&&['unknown','uncertain','failed','expired'].includes(modelPreparation.state)){autoPreparationIntent.current=null;return;}
  if(modelPreparation?.state==='ready'&&available&&!preparingModel&&!busy){
   // Consume before quoting. A rerender, reload, uncertain ACK or status poll
   // cannot repeat admission; accepted quotes retain their original key.
   autoPreparationIntent.current=null;void create();
  }
 },[modelPreparation,catalog,selected,preparingModel,busy,capabilityID,section,group,difficulty,prompt,parameters,lyrics,style,conditioning,attachments,missingAttachments,draftOrigin,providerConsent,projectID,workspaceID,session?.user.id]);
 async function cancel(stop=false){if(!activeJob)return;setCancelPending(true);try{setActiveJob(await (stop?api.stop(activeJob.id):api.cancel(activeJob.id)));setNotice(stop?'Stop requested. Saving the available text.':'Cancellation requested. Waiting for the server.');}catch(e){report(e);setCancelPending(false);}}
 function attachProjectText(asset:Asset):string|null{
  if(composerLocked||creatingRef.current||!!uploadStatus||!session||!canCreate(workspace?.role)||selectedProject?.is_archived)return 'Finish the current action before changing project files.';
  if(!savedTextAllowed||!savedTextModel)return 'Choose an available workspace text research model.';
  const invalid=projectTextAssetError(asset,{workspaceID,projectID,capability:savedTextModel,attachments});
  if(invalid)return invalid;
  setAttachments(items=>[...items,asset]);if(capabilityID==='auto')setParameters({});setError('');invalidateQuote();return null;
 }
 async function attach(file?:File){
  if(!file)return;
  if(!filesAllowed){setError('This model accepts text prompts only.');return;}
  if(group==='research'&&(!['text/plain',''].includes(file.type)||!file.size||file.size>262144||attachments.length>=8||attachments.reduce((total,asset)=>total+asset.size_bytes,0)+file.size>1048576)){
   setError('Choose up to eight UTF-8 text files, at most 256 KiB each and 1 MiB total.');return;
  }
  if(group==='image'&&(!imageFilesAllowed||!['image/png','image/jpeg'].includes(file.type))){setError(imageFilesAllowed?'Choose a PNG or JPEG reference image.':'A compatible reference-image model is unavailable.');return;}
   if(simpleImageReference&&!imageReferenceModel){setError('A compatible reference-image model is unavailable. Your selected reference is retained.');return;}
   if(simpleImageReference&&(!Number.isSafeInteger(file.size)||file.size<1||file.size>20971520)){setError('Choose a PNG or JPEG reference image up to 20 MiB.');return;}
  const pairUpload=pairUploadError(selected,attachments,file,resumeFile.current?.reservation.asset.id);if(pairUpload){setError(pairUpload);return;}
  const generation=scope.current,chatGeneration=chatEpoch.current;setError('');
  const policy=(simpleImageReference?imageReferenceModel:selected)?.conditioning;if(policy&&!((policy.reference_image!=='unsupported'&&['image/png','image/jpeg'].includes(file.type))||(policy.master_audio!=='unsupported'&&['audio/wav','audio/x-wav','audio/wave'].includes(file.type)))){setError('This model accepts a PNG/JPEG reference image or a supported PCM WAV master as declared below.');return;}
  try{
   let id=resumeFile.current?.reservation.asset.project_id??projectID;
   if(chatEnabled&&!resumeFile.current){const epoch=chatEpoch.current;setUploadStatus('Preparing upload…');const detail=await ensureChat(epoch);if(!detail||epoch!==chatEpoch.current)return;id=detail.chat.project_id??'';}
   if(!id){const project=await api.createProject('Untitled creation');if(generation!==scope.current)return;setProjects(items=>[project,...items]);setProjectID(project.id);id=project.id;}
   const current=()=>generation===scope.current&&(!chatEnabled||chatGeneration===chatEpoch.current);
   const asset=await uploadFile(file,id,status=>{if(current())setUploadStatus(status);},catalog?.uploads,resumeFile.current??undefined);
   if(!current())return;if(simpleImageReference&&!isSingleReferenceImage(selected))setCapabilityID('auto');if(policy){setProjectAssets(items=>[...items.filter(item=>item.id!==asset.id),asset]);setConditioning(current=>({...current,...(asset.mime_type.startsWith('image/')?{reference:asset.id,acceptedAt:''}:{master:asset.id,offset:0,acceptedAt:''})}));}else setAttachments(items=>[...items.filter(item=>item.id!==asset.id),asset]);if((group==='research'||simpleImageReference)&&capabilityID==='auto')setParameters({});invalidateQuote();
  }catch(error){if(generation===scope.current&&(!chatEnabled||chatGeneration===chatEpoch.current)){if(error instanceof APIError&&['upload_aborted','upload_paused'].includes(error.code))setNotice(error.message);else report(error);}}
  finally{if(generation===scope.current&&(!chatEnabled||chatGeneration===chatEpoch.current)){setUploadStatus('');setPendingFiles(pendingUploads());resumeFile.current=null;if(fileRef.current)fileRef.current.value='';}}
 }
 function chooseGroup(value:ModeGroup){if(!['text','research'].includes(value))setDraftOrigin(null);else setDraftOrigin(value=>value?{...value,confirm_model:false}:null);setProviderConsent(false);setGroup(value);setCapabilityID('auto');setParameters({});invalidateQuote();promptRef.current?.focus();}
 async function useInputDraft(id:string){
  if(composerLocked||creatingRef.current)return;
  const generation=scope.current;setBusy('draft');setError('');
  try{
   const draft=await api.jobDraft(id);if(generation!==scope.current)return;
   const origin=originFromDraft(draft);invalidateQuote();setDraftOrigin(origin);setProjectID(draft.project_id);setGroup(draft.mode_group);setCapabilityID(draft.capability_id);setDifficulty(draft.difficulty);setPrompt(draft.input.prompt);setParameters(draft.parameters);setLyrics('');setStyle('');setProviderConsent(false);setConditioning(emptyConditioning());setSafetyCaseID('');setSource(null);setActiveJob(null);setAttachments([]);
   const ids=draft.input.asset_ids??[];setMissingAttachments(ids);navigate('create');setNotice('Source inputs restored. Edit this draft, then Create with a fresh price and current permissions.');
   const results=await Promise.allSettled(ids.map(asset=>api.asset(asset)));if(generation!==scope.current)return;
   setAttachments(results.flatMap(result=>result.status==='fulfilled'?[result.value]:[]));setMissingAttachments(ids.filter((_,index)=>results[index].status!=='fulfilled'));promptRef.current?.focus();
  }catch(error){if(generation===scope.current)report(error);}finally{if(generation===scope.current)setBusy('');}
 }
 async function openJob(job:Job){setBusy('job');setError('');try{setActiveJob(await api.job(job.id));navigate('jobs',job.id);}catch(e){report(e);}finally{setBusy('');}}
 async function openDownload(asset:ArtifactManifest){try{const result=await api.assetLink(asset.asset_id);const safe=safeSourceURL(new URL(result.url,location.origin).href);if(safe)window.open(safe,'_blank','noopener,noreferrer');}catch(e){report(e);}}
 useLayoutEffect(()=>{
  const input=promptRef.current;if(!chatEnabled||!input)return;
  const resize=()=>{input.style.height='0px';const height=Math.min(input.scrollHeight,240);input.style.height=`${Math.max(44,height)}px`;input.style.overflowY=input.scrollHeight>240?'auto':'hidden';};
  const metrics=()=>`${input.clientWidth}:${getComputedStyle(input).fontSize}:${getComputedStyle(input).lineHeight}`;
  let previous=metrics();resize();
  let frame=0;
  const observer=new ResizeObserver(()=>{const current=metrics();if(current!==previous){previous=current;cancelAnimationFrame(frame);frame=requestAnimationFrame(resize);}});
  observer.observe(input);return()=>{observer.disconnect();cancelAnimationFrame(frame);};
 },[chatEnabled,prompt,section,group,chatLoading]);
 useEffect(()=>{setProviderSetup(null);},[session?.user.id,workspaceID,group,section]);
 function chooseChatTask(value:ModeGroup){
  if(composerLocked||chatLoading)return;
  chooseGroup(value);setDifficulty(value==='research'?'advanced':'standard');
 }
 const chatTaskLabel=group==='image'?'Create image':group==='video'?'Create video':group==='music'?'Create music':group==='research'?(selected?.mode==='research_brief'?'Research brief':'Deep research'):'Text';
 const modelPicker=<select aria-label="Model" style={chatEnabled?{width:capabilityID==='auto'?'6.5rem':'14rem'}:undefined} value={capabilityID} disabled={composerLocked||!session||!catalog||group!=='text'&&!eligible.length} onChange={e=>{const setup=group==='text'?setupTextProvider(e.target.value):null;if(setup){setProviderSetup(setup);return;}if(e.target.value.startsWith('setup-provider:'))return;if(oneImageReference&&e.target.value!=='auto'&&!isSingleReferenceImage(capabilities.find(capability=>capability.id===e.target.value))){setError(singleImageReferenceError(undefined,conditioning.reference)!);return;}setCapabilityID(e.target.value);setDraftOrigin(value=>value?{...value,confirm_model:false}:null);setProviderConsent(false);setParameters({});invalidateQuote();}}><option value="auto">Auto</option>{capabilityID!=='auto'&&!shownModels.some(model=>model.id===capabilityID)&&<option value={capabilityID} disabled>{capabilityID} · unavailable</option>}{group==='text'?<><optgroup label="Local models">{eligible.filter(model=>model.external!==true).map(model=><option key={model.id} value={model.id} disabled={(model.available===false||model.readiness==='blocked')&&!canPrepare(model)}>{labelFor(model)}{canPrepare(model)?' · loads on Send':model.available===false||model.readiness==='blocked'?' · unavailable':''}</option>)}</optgroup><ExternalTextModelOptions feed={catalog} eligible={eligible}/></>:eligible.map(model=><option key={model.id} value={model.id} disabled={(model.available===false||model.readiness==='blocked')&&!canPrepare(model)}>{labelFor(model)}{canPrepare(model)?(model.mode==='video'?' · loads on Create':' · prepare on demand'):model.available===false||model.readiness==='blocked'?' · unavailable':''}</option>)}</select>;
 const promptField=<textarea ref={promptRef} id="prompt" rows={chatEnabled?1:undefined} dir="auto" maxLength={promptMaxLength(selected)} disabled={composerLocked||chatEnabled&&chatLoading} enterKeyHint={chatEnabled?'send':undefined} onKeyDown={event=>{if(chatEnabled&&event.key==='Enter'&&!event.shiftKey&&!event.nativeEvent.isComposing){event.preventDefault();void create();}}} placeholder={chatEnabled&&group==='text'?'Ask Tulshe':group==='research'?'What would you like to research?':group==='music'?'Describe the sound, speech or music you want…':group==='image'?'Describe the image you want to create…':group==='video'?'Describe the video you want to make…':'What would you like to write?'} value={prompt} onChange={e=>{setPrompt(e.target.value);invalidateQuote();}} aria-describedby="prompt-help"/>;
 const sendLabel=chatEnabled&&!busy&&!semantic.busy&&!preparingModel&&submissionPhase!=='uncertain'?'Send':semantic.busy?'Checking plan…':busy==='prepare-model'||preparingModel?'Preparing…':busy==='reference-copy'?'Preparing image…':busy==='create'?'Creating…':busy==='check-video-prompt'?'Checking prompt…':session?(preparationAction?(group==='video'?(preparationRecovery?'Retry creation':'Create'):preparable?(continueAfterPreparation?'Create':'Prepare model'):'Check preparation'):submissionPhase==='uncertain'?'Retry creation':'Create'):'Connect to create';
 const sendButton=<button className={`primary-button ${chatEnabled?'chat-send-button':''}`} disabled={chatEnabled&&chatLoading||!!busy||semantic.busy||(semanticVideo&&!!semantic.plan&&!preparedRef.current)||preparingModel||invalidVideoDuration||(!preparedRef.current&&(!!imageReferenceError||!!referencePreparationError||!!invalidVideoFormat))||!!uploadStatus||(!!session&&!canCreate(workspace?.role))||(preparationAction?(submissionLocked||continueAfterPreparation&&(!prompt.trim()||!!freshInputError)):(!prompt.trim()||(!preparedRef.current&&(!!promptFileError(selected,attachments,parameters)||!!promptEnvelopeError(selected,prompt)))||(!!session&&!preparedRef.current&&(!available||!!originError||selectedProject?.is_archived||(selected?.external&&!providerConsent)))||(!preparedRef.current&&!!conditioningError(selected,conditioning,projectAssets,projectID,creationParameters(selected,parameters)))||(!pairRecovery&&isPairImage(selected)&&!!imageError)||(!pairRecovery&&(missingAttachments.length>0||(!selected?.conditioning&&attachments.some(asset=>asset.state!=='ready'||asset.project_id!==projectID))))))} onClick={create}><span className={chatEnabled?'sr-only':undefined}>{sendLabel}</span><Icon name={chatEnabled?'up':'arrow'} size={18}/></button>;
 const promptHelp=<p id="prompt-help">{displayedCredits!==undefined?<><strong>{credits(displayedCredits)} credits maximum</strong><span> · {selected?.external?'Purchased credits only':'Uses workspace credits'}</span></>:session?(catalog?'No compatible model is available.':'Loading the automatic model…'):'Connect your workspace to start.'}</p>;
 const preparationStatus=<>{preparationInvalid&&<p role="alert">The original preparation record could not be read. It has been preserved for recovery; another preparation will not be submitted.</p>}
       {modelPreparation&&<p role="status" aria-live="polite">{capabilities.find(cap=>cap.id===modelPreparation.body.capability_id)?.name??'Original model'}: {preparationMessage(modelPreparation)}</p>}</>;
 const creationDetails=<div className="creation-details" role="region" aria-label="Creation details" aria-live="polite">
       {!chatEnabled&&preparationStatus}
       {!chatEnabled&&promptHelp}
       {displayedModel&&<p>{capabilityID==='auto'?'Auto selected':'Selected model'}: <strong>{labelFor(displayedModel)}</strong>{!displayedModel.qualified&&<span className="fixture-badge">{displayedModel.route.includes('fixture')?'Local fixture':'Unqualified route'}</span>}</p>}
       {quote&&!displayedModel&&<p>Selected model: {quote.model_id}</p>}<GenerationLimit limits={quote?.limits??displayedModel?.limits}/>
       <AvailabilityDetails capability={displayedModel} quote={quote} assets={attachments}/>
       {hiddenSelection&&!preparedRef.current&&<p role="status">Choose Auto or an available model to create. Your previous selection is preserved.</p>}{originError&&<p className="inline-error">{originError}</p>}{selected?.limitation&&<p>{selected.limitation}</p>}{(quote?.data_handling_terms??selected?.data_handling_terms)&&<p className="data-handling-terms">{quote?.data_handling_terms??selected?.data_handling_terms}</p>}{capabilityID==='auto'&&modelChoice.route?.available===false&&<p className="inline-error">{modelChoice.route.reason}</p>}
       {capabilityID==='auto'&&difficulty==='advanced'&&modelChoice.route?.limitation&&<p>{modelChoice.route.limitation}</p>}
       {attachments.some(asset=>asset.project_id!==projectID)&&<p className="inline-error">An attachment belongs to a different project. Return to its project or remove it before creating.</p>}{imageError&&<p className="inline-error" role={isPairImage(selected)?'status':undefined}>{imageError}</p>}{promptFileError(selected,attachments,parameters)&&<p className="inline-error">{promptFileError(selected,attachments,parameters)}</p>}
       {submissionPhase==='uncertain'&&<p className="composer-message">Your submission may already be running. Retry creation to recover the same job.</p>}
       {quote&&submissionPhase==='ready'&&notice&&<p className="composer-message">{notice}</p>}
      </div>;
 return <div className={`app-shell ${chatEnabled?'chat-workspace':''}`}><a className="skip-link" href="#main-content">Skip to content</a>
  <aside className="sidebar" aria-label="Primary navigation"><a href="#/create" className="brand" onClick={()=>navigate('create')} aria-label="Tulshe home"><span className="brand-mark">t<span>✳</span></span><span>tulshe<span className="brand-dot">.</span></span></a>
   <button className="workspace-control" aria-label="Choose workspace" aria-expanded={workspaceOpen} onClick={()=>session?setWorkspaceOpen(!workspaceOpen):setLoginOpen(!loginOpen)}><span className="workspace-avatar">{workspace?.name?.slice(0,1)??'Y'}</span><span><strong>{workspace?.name??'Your workspace'}</strong><small>{session?(workspace?.role??'Personal workspace'):'Connect to get started'}</small></span><Icon name="chevron" size={16}/></button>
   {session && workspaceOpen && <div className="workspace-menu"><label htmlFor="workspace-selector">Switch workspace</label><select id="workspace-selector" autoFocus value={workspaceID} onChange={e=>{setWorkspaceID(e.target.value);setWorkspaceOpen(false);}}>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></div>}
   <div className="nav-caption">WORKSPACE</div><nav>{[{id:'create',label:chatEnabled?'New chat':'Create',icon:'spark'},{id:'projects',label:'Projects',icon:'folder'},...(!chatEnabled?[{id:'jobs',label:'Jobs',icon:'jobs'}]:[]),{id:'account',label:'Account',icon:'account'},...(session?[{id:'model-lab',label:'Model lab',icon:'research'}]:[]),...(session?.user.is_staff?[{id:'staff',label:'Staff',icon:'jobs'}]:[])].map(item=><button key={item.id} aria-label={item.label} className={`nav-item ${section===item.id?'selected':''}`} aria-current={section===item.id?'page':undefined} onClick={()=>chatEnabled&&item.id==='create'?void newChat():navigate(item.id as Section)}><Icon name={item.icon}/><span>{item.label}</span>{item.id==='jobs' && jobs.filter(j=>!terminal(j.state)).length>0 && <span className="count">{jobs.filter(j=>!terminal(j.state)).length}</span>}</button>)}{chatEnabled&&<HistoryNav chats={recentChats} activeChatID={chatDetail?.chat.id} selected={section==='history'} disabled={composerLocked||chatLoading} onHistory={()=>navigate('history')} onOpen={id=>navigate('create',id)}/>}</nav>
   <div className="sidebar-bottom"><div className="credit-card"><span className="credit-card-title"><Icon name="spark" size={15}/> Room to create</span><strong>{wallet?credits(wallet.available_credits):'—'}<span> credits available</span></strong><button onClick={()=>navigate('account')}>View balance <Icon name="arrow" size={15}/></button></div><div className="environment"><span className="status-dot"/> Local development <span className="tooltip" title="Local and staging routes display their current readiness and provenance."><Icon name="info" size={14}/></span></div><button className="profile" aria-label={session?'Account settings':'Connect account'} onClick={()=>session?navigate('account'):setLoginOpen(!loginOpen)}><span className="user-avatar">{session?.user.name?.slice(0,1)??'A'}</span><span><strong>{session?.user.name??'Welcome to Tulshe'}</strong><small>{session?'Account settings':'Sign in to your workspace'}</small></span><Icon name="chevron" size={16}/></button></div>
  </aside>
  <div className="main-shell"><header className="topbar"><div className="breadcrumb">Workspace <span>/</span> <strong>{section==='model-lab'?'Model lab':section.slice(0,1).toUpperCase()+section.slice(1)}</strong></div><div className="topbar-right"><span className="private-label"><span className="status-dot"/> Private by default</span>{session?<button className="subtle-button" onClick={logout}>Sign out <Icon name="logout" size={15}/></button>:<button className="subtle-button" onClick={()=>setLoginOpen(!loginOpen)}>Connect workspace <Icon name="arrow" size={15}/></button>}</div></header>
   <main id="main-content" tabIndex={-1}><div aria-live="polite" className="sr-only">{notice}</div>{error && <div className="alert" role="alert"><Icon name="info"/><span>{error}</span><button onClick={()=>setError('')} aria-label="Dismiss error"><Icon name="close" size={16}/></button></div>}
    {!session && sessionChecked && loginOpen && <section className="connect-panel" aria-labelledby="connect-heading"><div><span className="eyebrow">{authConfig?.fixture_login_enabled?'LOCAL FIXTURE ACCOUNTS':'YOUR ACCOUNT'}</span><h2 id="connect-heading">A workspace for what comes next.</h2><p>Sign in to access your projects, creations and shared history.</p></div>{authConfig?.oidc_enabled&&<a className="primary-button" href={apiURL(authConfig.web_sign_in_url+'?return_to='+encodeURIComponent(location.pathname+location.hash))}>Sign in with identity provider</a>}{authConfig?.fixture_login_enabled&&<div className="account-options"><button disabled={!!busy} onClick={()=>login('user_alice')}>Alice <span>Owner · Alpha</span><Icon name="arrow" size={18}/></button><button disabled={!!busy} onClick={()=>login('user_bob')}>Bob <span>Owner · Beta</span><Icon name="arrow" size={18}/></button><button disabled={!!busy} onClick={()=>login('user_viewer')}>Viewer <span>Read only · Alpha</span><Icon name="arrow" size={18}/></button><button disabled={!!busy} onClick={()=>login('user_operator')}>Local operator <span>Staff test account</span><Icon name="arrow" size={18}/></button></div>}</section>}
    {session&&safetyCaseID&&<SafetyCase id={safetyCaseID} onError={report}/>}
    {session&&!workspaceID&&<section className="panel"><h2>Create your workspace</h2><form className="new-project-form" onSubmit={async event=>{event.preventDefault();try{await request('/v1/workspaces',{method:'POST',body:JSON.stringify({name:projectName.trim()})});acceptSession(await api.me());setProjectName('');}catch(error){report(error);}}}><label>Workspace name<input value={projectName} maxLength={160} onChange={event=>setProjectName(event.target.value)}/></label><button className="primary-button" disabled={!projectName.trim()}>Create workspace</button></form></section>}{!online&&<p className="panel offline-notice" role="status">You are offline. Drafts are saved in this browser. Uploads pause safely; choose the original file to resume after reconnecting.</p>}{section==='create' && <>
     {chatEnabled?<ChatConversation chat={chatDetail?.chat??null} turns={chatDetail?.turns??[]} loading={chatLoading} writable={canCreate(workspace?.role)} busy={composerLocked} onRename={title=>chatDetail?renameChat(chatDetail.chat.id,title):undefined} renderAssistant={turn=>{const job=activeJob?.id===turn.job_id?activeJob:jobs.find(j=>j.id===turn.job_id);return job?<ChatJobResponse job={job} connected={activeJob?.id===job.id?connected:true} onSource={openSource} onDownload={openDownload} onError={report} onCancel={activeJob?.id===job.id?()=>cancel(job.mode==='text'&&!hasJSONOutput(job)&&!hasCalculatorOutput(job)):undefined}/>:<p className="chat-response-pending">{turn.job_id?'Loading response…':chatTurn.current?.turnID===turn.id?'Your message is being prepared.':'No generation was submitted for this message.'}</p>;}}/>:<section className="page-heading simple-heading"><h1>Start with an idea.</h1><p>Choose a task, write a prompt, and create.</p></section>}
     <section className="studio simple-studio" aria-label="Creation studio" onDragOver={event=>{if(!composerLocked&&canCreate(workspace?.role)&&filesAllowed&&(group!=='image'||imageFilesAllowed))event.preventDefault();}} onDrop={event=>{event.preventDefault();if(composerLocked||!session||!!uploadStatus||!canCreate(workspace?.role))return;if(event.dataTransfer.files.length!==1){setError('Add one file at a time so each upload can be checked and resumed.');return;}attach(event.dataTransfer.files[0]);}}>
      {!chatEnabled&&<div className="studio-controls">
       <label className="studio-control"><span>Task</span><select aria-label="Creation type" value={group} disabled={composerLocked} onChange={e=>chooseGroup(e.target.value as ModeGroup)}>{groups.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
       <label className="studio-control model-control"><span>Model</span>{modelPicker}</label>
       <label className="studio-control"><span>Difficulty</span><select aria-label="Task difficulty" value={difficulty} disabled={composerLocked} onChange={e=>{setDifficulty(e.target.value as Difficulty);setParameters({});invalidateQuote();}}>{(catalog?.routing?.difficulty_levels??[{id:'simple',label:'Simple'},{id:'standard',label:'Standard'},{id:'advanced',label:'Advanced'}]).map(level=><option key={level.id} value={level.id}>{level.label}</option>)}</select></label>
      </div>}
      <div className="composer">
       {draftOrigin&&<div className="draft-origin" role="region" aria-label="Draft source"><p>New version from an existing creation. The original stays unchanged.</p><button className="text-button" disabled={composerLocked} onClick={()=>{setDraftOrigin(null);invalidateQuote();}}>Detach source</button><button className="text-button" onClick={()=>navigate('jobs',draftOrigin.parent_job_id)}>View source creation</button></div>}
       <label htmlFor="prompt" className={chatEnabled?'sr-only':'prompt-label'}>Prompt</label>
       {chatEnabled?<ChatComposerBar group={group} taskLabel={chatTaskLabel} disabled={composerLocked||chatLoading} scopeKey={`${session?.user.id??'guest'}:${workspaceID}:${chatDetail?.chat.id??'new'}:${routeVersion}`} fileAllowed={filesAllowed&&(group!=='image'||imageFilesAllowed)} fileDisabled={composerLocked||!session||!!uploadStatus||!canCreate(workspace?.role)||(isPairImage(selected)&&attachments.length>=2)} attachLabel={isPairImage(selected)?'Add a reference':simpleImageReference?'Add reference image':'Attach file'} onAttach={()=>fileRef.current?.click()} onModeChange={chooseChatTask} model={modelPicker} prompt={promptField} send={sendButton}/>:promptField}
       {!chatEnabled&&promptEnvelopeError(selected,prompt)&&<p role="alert">{promptEnvelopeError(selected,prompt)}</p>}
       {simpleImageReference&&<><ImageReferenceControl assets={projectAssets} value={conditioning.reference} disabled={composerLocked||!session||!canCreate(workspace?.role)||!!selectedProject?.is_archived} uploading={!!uploadStatus||!imageReferenceModel} loading={projectAssetsLoading} error={projectAssetsError} hasMore={projectAssetsCursor!==null} onUpload={()=>fileRef.current?.click()} onChange={id=>{if(id&&!isSingleReferenceImage(selected)||!id)setCapabilityID('auto');setConditioning(current=>({...current,reference:id,acceptedAt:''}));setParameters({});invalidateQuote();}} onRefresh={()=>setProjectAssetsRevision(value=>value+1)} onMore={()=>void loadOlderProjectFiles()}/>{imageReferenceError&&<p role="alert">{imageReferenceError}</p>}{referencePreparationError&&<p role="status">{referencePreparationError}</p>}{visibleReferenceCopy?.failed&&<button type="button" className="text-button" disabled={composerLocked} onClick={()=>void createCompatibleReference(true)}>Retry image preparation</button>}</>}
       {group==='video'&&<p className="fine-print">Name the subject or setting and describe its movement, or explicitly ask for a still scene. Camera, lighting and style are optional.</p>}
       {semanticVideo&&<p className="fine-print">Prepare a source-grounded scene proposal before generation. Planning and an edited-prompt check use up to 120 credits; video generation is charged separately. Only bounded topic queries are sent to approved public sources.</p>}
       {semanticVideo&&semantic.plan&&<VideoPlanningProposal plan={semantic.plan} value={semantic.value} onChange={semantic.setValue} onApprove={()=>{void semantic.approve();}} onEditOriginal={()=>{invalidateQuote();promptRef.current?.focus();}} disabled={composerLocked||semantic.busy||invalidVideoDuration||!canCreate(workspace?.role)} maxLength={videoPromptLimit}/>}
       {group==='video'&&videoGuidance&&<VideoPromptGuidance guidance={videoGuidance} value={suggestedVideoPrompt} onChange={setSuggestedVideoPrompt} onApprove={approveVideoPrompt} onEditOriginal={()=>{setVideoGuidance(null);setSuggestedVideoPrompt('');promptRef.current?.focus();}} disabled={composerLocked||invalidVideoDuration} maxLength={videoPromptLimit}/>}
       {group==='video'&&videoDurations.length>0&&<VideoDurationControl values={videoDurations} value={typeof selectedVideoDuration==='number'&&Number.isFinite(selectedVideoDuration)?selectedVideoDuration:undefined} resetKey={videoDurationResetKey} disabled={composerLocked} onValidityChange={durationValidityChanged} onChange={seconds=>{setParameters(current=>({...current,duration_seconds:seconds}));invalidateQuote(true);}}/>}
       {selected?.inputs?.includes('lyrics')&&<label className="song-input">Lyrics(optional; leave blank for instrumental)<textarea aria-label="Song lyrics" disabled={composerLocked} maxLength={8000} value={lyrics} onChange={event=>{setLyrics(event.target.value);invalidateQuote();}}/></label>}
       {selected?.inputs?.includes('style')&&<label className="song-input">Musical style(optional)<input aria-label="Musical style" disabled={composerLocked} maxLength={500} value={style} onChange={event=>{setStyle(event.target.value);invalidateQuote();}}/></label>}
       {selected?.inputs?.includes('lyrics')&&<p className="song-input-note">{lyrics.trim()?'Your lyrics will be sent to this music model.':'Blank lyrics creates instrumental music.'}</p>}
       {group==='music'&&(lyrics||style)&&!selected?.inputs?.includes('lyrics')&&!selected?.inputs?.includes('style')&&<p className="song-input-note">This model uses your prompt. Saved lyrics and musical style are retained for compatible models and are excluded here.</p>}
       {group==='video'&&<VideoFormatControl capability={selected} parameters={selectedVideoParameters} disabled={composerLocked||chatLoading} onChange={format=>{if(composerLocked||chatLoading)return;setParameters(current=>({...current,resolution:format.resolution,aspect_ratio:format.aspect_ratio,width:format.width,height:format.height}));invalidateQuote(true);}}/>}
       {videoReferenceQuality&&selectedReference&&selected&&<VideoReferenceQuality key={videoReferenceScope} asset={selectedReference} capability={selected} parameters={selectedVideoParameters} disabled={composerLocked||chatLoading||!!preparedRef.current} scopeKey={videoReferenceScope}/>}
       {selected?.conditioning&&!simpleImageReference&&<fieldset className="conditioning-inputs" disabled={composerLocked}><legend>Source material</legend><p>{conditioningDescription(selected)}</p>{selected.conditioning.reference_image!=='unsupported'&&<label>{selected.conditioning.reference_image==='required'?'Reference image':'Reference image (optional)'}<select aria-label="Reference image" value={conditioning.reference} onChange={event=>{setConditioning({...conditioning,reference:event.target.value,acceptedAt:''});invalidateQuote();}}><option value="">{selected.conditioning.reference_image==='required'?'Choose a validated PNG or JPEG':'No reference image — use the prompt'}</option>{projectAssets.filter(asset=>['image/png','image/jpeg'].includes(asset.mime_type)).map(asset=><option key={asset.id} value={asset.id} disabled={asset.state!=='ready'}>{asset.filename}{asset.state!=='ready'?` · ${asset.state}`:''}</option>)}</select></label>}{storyReferenceModel(selected)&&selectedReference&&<div className="reference-compatibility" role="region" aria-label="Video reference compatibility"><p>{selectedReferenceDimensions?`Selected reference: ${selectedReferenceDimensions.width} × ${selectedReferenceDimensions.height} pixels · ${(selectedReference.size_bytes/1048576).toFixed(2)} MiB.`:'Selected reference dimensions are unavailable.'} Video limit: 32–2048 pixels per side, 4,194,304 pixels and 20 MiB.</p>{imageReferenceError&&<p role="alert">{imageReferenceError}</p>}{referencePreparationError&&<p role="status">{referencePreparationError}</p>}{visibleReferenceCopy?.failed&&<button type="button" className="secondary-button" disabled={composerLocked||!canCreate(workspace?.role)||!!selectedProject?.is_archived} onClick={()=>void createCompatibleReference(true)}>Retry image preparation</button>}<p>Your image is automatically fitted and center-cropped to the selected video shape. The original file is preserved.</p>{visibleReferenceCopy?.asset?.safety_case_id&&<a href={`#/projects/${encodeURIComponent(projectID)}/assets/${encodeURIComponent(visibleReferenceCopy.asset.id)}/review`}>View copy upload status</a>}</div>}{selected.conditioning.master_audio!=='unsupported'&&<><label>{selected.conditioning.master_audio==='required'?'Master audio':selected.conditioning.model_conditions_on_audio?'Master audio (optional, conditions the video)':'Master audio (optional, for final composition)'}<select aria-label="Master audio" value={conditioning.master} onChange={event=>{setConditioning({...conditioning,master:event.target.value,offset:0,acceptedAt:''});invalidateQuote();}}><option value="">{selected.conditioning.master_audio==='required'?'Choose a validated WAV file':'No master audio'}</option>{projectAssets.filter(asset=>asset.mime_type==='audio/wav').map(asset=><option key={asset.id} value={asset.id} disabled={asset.state!=='ready'}>{asset.filename}{asset.state!=='ready'?` · ${asset.state}`:''}</option>)}</select></label>{conditioning.master&&<label>{Number.isFinite(sourceClipMilliseconds)?`${sourceClipMilliseconds/1000}-second excerpt starts at (seconds)`:'Master excerpt starts at (seconds)'}<input type="number" min="0" max="120" step="0.001" value={conditioning.offset/1000} onChange={event=>{setConditioning({...conditioning,offset:Math.round(Number(event.target.value)*1000),acceptedAt:''});invalidateQuote();}}/></label>}</>}{selected.conditioning.performer_consent_required&&<><label>Performer identity or permission record subject<input maxLength={128} value={conditioning.subject} onChange={event=>{setConditioning({...conditioning,subject:event.target.value,acceptedAt:''});invalidateQuote();}}/></label><label>Permission evidence reference<input maxLength={128} value={conditioning.evidence} onChange={event=>{setConditioning({...conditioning,evidence:event.target.value,acceptedAt:''});invalidateQuote();}}/></label><label className="check-label"><input type="checkbox" checked={!!conditioning.acceptedAt} onChange={event=>{setConditioning({...conditioning,acceptedAt:event.target.checked?new Date().toISOString():''});invalidateQuote();}}/>I have explicit permission and the rights required to animate this subject using this image and audio.</label><p>Only proceed with a real permission record. Permission does not establish model quality or an identity verification result.</p></>}<div className="button-row"><button className="text-button" disabled={projectAssetsLoading} onClick={()=>setProjectAssetsRevision(value=>value+1)}>Refresh source files</button>{projectAssetsCursor!==null&&<button className="secondary-button" disabled={projectAssetsLoading} onClick={loadOlderProjectFiles}>{projectAssetsLoading?'Loading older project files…':'Load older project files'}</button>}</div>{projectAssetsLoading&&<p role="status">Loading source files…</p>}{projectAssetsError&&<p role="alert">{projectAssetsError}</p>}{projectAssets.some(asset=>asset.safety_case_id)&&<p><a href={`#/projects/${encodeURIComponent(projectID)}`}>Open source upload status</a></p>}{!chatEnabled&&conditioningError(selected,conditioning,projectAssets,projectID,creationParameters(selected,parameters))&&<p>{conditioningError(selected,conditioning,projectAssets,projectID,creationParameters(selected,parameters))}</p>}</fieldset>}<div className="attachments" role={isPairImage(selected)?'list':undefined} aria-label={isPairImage(selected)?'Reference images in model order':undefined}>{attachments.map((asset,index)=>{const originalIndex=restoredPairAssetIDs(preparedRef.current)?.indexOf(asset.id)??index;const position=originalIndex>=0?originalIndex:index;return <span className="attachment" role={isPairImage(selected)?'listitem':undefined} key={asset.id}><Icon name="paperclip" size={14}/>{imageReferenceLabel(selected,position,asset.filename??asset.id.slice(0,12))} · {asset.state}{asset.rejection_reason?` · ${asset.rejection_reason}`:''}{asset.safety_case_id&&<a href={`#/projects/${encodeURIComponent(asset.project_id)}/assets/${encodeURIComponent(asset.id)}/review`}>View upload status</a>}<button disabled={composerLocked} aria-label={isPairImage(selected)?`Remove reference ${position+1}: ${asset.filename??asset.id}`:'Remove attachment'} onClick={()=>{setAttachments(items=>items.filter(a=>a.id!==asset.id));invalidateQuote();}}><Icon name="close" size={13}/></button></span>;})}{missingAttachments.map(id=><span className="attachment" role={isPairImage(selected)?'listitem':undefined} key={id}>{isPairImage(selected)?`Reference ${(restoredPairAssetIDs(preparedRef.current)?.indexOf(id)??attachments.length)+1} unavailable`:'Attachment unavailable'} · {id}<button disabled={composerLocked} onClick={()=>{setMissingAttachments(items=>items.filter(item=>item!==id));invalidateQuote();}}>Remove unavailable attachment</button></span>)}{uploadStatus&&<span role="status" className="attachment">{uploadStatus}…</span>}</div>
       {pendingFiles.length>0&&<div className="pending-uploads" aria-label="Unfinished uploads">{pendingFiles.map(item=><div key={item.reservation.asset.id}><span>{item.reservation.asset.filename} · {activeUploads.includes(item.reservation.asset.id)?'uploading':'upload paused'}</span>{activeUploads.includes(item.reservation.asset.id)?<button className="text-button" onClick={()=>pauseUpload(item.reservation.asset.id)}>Pause upload</button>:<button className="text-button" disabled={composerLocked||!!uploadStatus||!canCreate(workspace?.role)} onClick={()=>{resumeFile.current=item;setProjectID(item.reservation.asset.project_id);fileRef.current?.click();}}>Choose original file to resume</button>}<button className="text-button" disabled={composerLocked||!canCreate(workspace?.role)} onClick={async()=>{try{await abortUpload(item);setPendingFiles(pendingUploads());}catch(error){report(error);}}}>Cancel upload</button></div>)}</div>}
       {session&&projectID&&savedTextAllowed&&savedTextModel&&<ProjectTextPicker key={`${session.user.id}:${workspaceID}:${projectID}:${capabilityID}:${difficulty}`} workspaceID={workspaceID} projectID={projectID} capability={savedTextModel} attachments={attachments} disabled={composerLocked||!!uploadStatus||!canCreate(workspace?.role)||!!selectedProject?.is_archived||missingAttachments.length>0} onAdd={attachProjectText} onError={report}/>}
       {isPairImage(selected)&&<p className="composer-message" id="pair-reference-help">Add two images in order as Reference 1 and Reference 2 to guide one new image. Originals stay unchanged. Reference matching has not been independently reviewed.</p>}
       <div className="composer-toolbar">
        <div className="composer-options" hidden={!filesAllowed||(group==='image'&&!supportsImageReferences(selected))}><input ref={fileRef} aria-label="Attach a file" aria-describedby={isPairImage(selected)?'pair-reference-help':undefined} accept={isPairImage(selected)||simpleImageReference?'image/png,image/jpeg':group==='research'?'text/plain,.txt':catalog?.uploads?.allowed_mime_types.join(',')} type="file" className="sr-only" tabIndex={-1} onChange={e=>attach(e.target.files?.[0])}/><button hidden={chatEnabled||simpleImageReference} className="icon-button" disabled={composerLocked||!session||!!uploadStatus||!canCreate(workspace?.role)||(isPairImage(selected)&&attachments.length>=2)} onClick={()=>fileRef.current?.click()} aria-label="Attach file" aria-describedby={isPairImage(selected)?'pair-reference-help':undefined}><Icon name="paperclip"/></button><span className="attach-label" hidden={chatEnabled||simpleImageReference}>{isPairImage(selected)?'Add a reference':simpleImageReference?'Add reference image':'Add a file'}</span></div>
        {!chatEnabled&&sendButton}
       </div>
      </div>
      {chatEnabled?<div className="chat-composer-meta" aria-live="polite">{promptHelp}{preparationStatus}
       {freshInputError&&freshInputError!==error&&<p className="chat-composer-alert" role="alert">{freshInputError}</p>}
       {hiddenSelection&&!preparedRef.current&&<p role="status">Choose Auto or an available model to continue.</p>}
       {!available&&!preparable&&!hiddenSelection&&session&&catalog&&<p role="status">{modelChoice.route?.reason??selected?.unavailable_reason??'No compatible model is available for this task.'}</p>}
       {group==='research'&&selected?.mode==='research_brief'&&difficulty==='advanced'&&<p role="status">{modelChoice.route?.limitation??'This selection uses research brief limits. Choose a Deep Research model when available.'}</p>}
       {submissionPhase==='uncertain'&&<p role="status">Your submission may already be running. Retry creation to recover the same job.</p>}
      </div>:creationDetails}
      {selected?.external&&<fieldset className="provider-consent"><legend>Provider handling</legend><p>{String(selected.provider_details?.name??selected.provider)} · {String(selected.provider_details?.region??'Destination unavailable')}</p><p>{String(selected.provider_details?.retention??'Retention terms unavailable')}</p><label><input type="checkbox" checked={providerConsent} disabled={composerLocked} onChange={e=>{setProviderConsent(e.target.checked);invalidateQuote();}}/> {selected.mode==='text'?'Allow this provider to receive this prompt and eligible chat context for this reply.':'Allow this provider to receive the prompt and approved assets for this job.'}</label></fieldset>}
      {session&&<details className="advanced-options"><summary>{chatEnabled?'Options':'Options and details'}</summary>
       {chatEnabled&&creationDetails}
       <div className="settings-grid">{chatEnabled&&<label>Task difficulty<select aria-label="Task difficulty" value={difficulty} disabled={composerLocked} onChange={event=>{setDifficulty(event.target.value as Difficulty);setParameters({});invalidateQuote();}}>{(catalog?.routing?.difficulty_levels??[{id:'simple',label:'Simple'},{id:'standard',label:'Standard'},{id:'advanced',label:'Advanced'}]).map(level=><option key={level.id} value={level.id}>{level.label}</option>)}</select></label>}<label>Save to project<select aria-label="Save to project" value={projectID} disabled={composerLocked||!!draftOrigin||chatEnabled} onChange={e=>{if(hostedTextSelected)setProviderConsent(false);setProjectID(e.target.value);invalidateQuote();}}><option value="">New project</option>{projects.map(project=><option key={project.id} value={project.id}>{project.name}</option>)}</select></label>
        {selected&&Object.entries(selected.parameters??{}).filter(([key])=>!['output_preset','tool_preset'].includes(key)&&!(key==='duration_seconds'&&videoDurations.length>0)&&!(hasVideoFormats(selected)&&['resolution','aspect_ratio','width','height'].includes(key))).map(([key,value])=>{const spec=typeof value==='object'&&value!==null?value as Record<string,unknown>:{};const options=spec.enum as (string|number|boolean)[]|undefined;return <label key={key}>{String(spec.title??key.replaceAll('_',' '))}{options?<select aria-label={String(spec.title??key.replaceAll('_',' '))} disabled={composerLocked} value={String(parameters[key]??spec.default??options[0])} onChange={e=>{setParameters(p=>({...p,[key]:options.find(option=>String(option)===e.target.value)}));invalidateQuote();}}>{options.map(option=><option key={String(option)} value={String(option)}>{String(option)}</option>)}</select>:<input aria-label={String(spec.title??key.replaceAll('_',' '))} disabled={composerLocked} type={spec.type==='integer'||spec.type==='number'?'number':'text'} step={typeof spec.multipleOf==='number'?spec.multipleOf:spec.type==='integer'?1:undefined} min={typeof spec.minimum==='number'?spec.minimum:undefined} max={typeof spec.maximum==='number'?spec.maximum:undefined} value={String(parameters[key]??spec.default??'')} onChange={e=>{setParameters(p=>({...p,[key]:spec.type==='integer'||spec.type==='number'?Number(e.target.value):e.target.value}));invalidateQuote();}}/>}</label>;})}
        {selected?.output_presets?.length?<label>Response format<select aria-label="Response format" disabled={composerLocked} value={typeof parameters.output_preset==='string'?parameters.output_preset:''} onChange={event=>{setParameters(current=>{const updated={...current};if(event.target.value){updated.output_preset=event.target.value;delete updated.tool_preset;}else delete updated.output_preset;return updated;});invalidateQuote();}}><option value="">Plain text</option>{selected.output_presets.map(preset=><option key={preset.preset_id} value={preset.preset_id}>{preset.label}</option>)}</select></label>:null}
        {selected?.tool_presets?.length?<label>Calculator<select aria-label="Calculator" disabled={composerLocked} value={typeof parameters.tool_preset==='string'?parameters.tool_preset:''} onChange={event=>{setParameters(current=>{const updated={...current};if(event.target.value){updated.tool_preset=event.target.value;delete updated.output_preset;}else delete updated.tool_preset;return updated;});invalidateQuote();}}><option value="">Off</option>{selected.tool_presets.map(preset=><option key={preset.preset_id} value={preset.preset_id}>{preset.label}</option>)}</select></label>:null}
        {parameters.tool_preset&&!selectedToolPreset?<div><p role="alert">This calculator is no longer available for the selected model.</p><button className="text-button" disabled={composerLocked} onClick={()=>{setParameters(current=>{const updated={...current};delete updated.tool_preset;return updated;});invalidateQuote();}}>Turn calculator off</button></div>:null}
        {parameters.output_preset&&!selectedOutputPreset?<div><p role="alert">This JSON preset is no longer available for the selected model.</p><button className="text-button" disabled={composerLocked} onClick={()=>{setParameters(current=>{const updated={...current};delete updated.output_preset;return updated;});invalidateQuote();}}>Use plain text</button></div>:null}
       </div>
       {capabilityID==='auto'&&modelChoice.route?.reason&&<p>{modelChoice.route.reason}</p>}
       {capabilityID==='auto'&&modelChoice.route?.limitation&&<p>{modelChoice.route.limitation}</p>}
       {capabilityID!=='auto'&&<p>Your selected model stays selected at every difficulty level.</p>}
       {(quote?.cancel_terms??selectedToolPreset?.cancel_terms??selectedOutputPreset?.cancel_terms??selected?.cancel_terms)&&<p>{quote?.cancel_terms??selectedToolPreset?.cancel_terms??selectedOutputPreset?.cancel_terms??selected?.cancel_terms}</p>}
       {(quote?.partial_terms??selectedToolPreset?.partial_terms??selectedOutputPreset?.partial_terms??selected?.partial_terms)&&<p>{quote?.partial_terms??selectedToolPreset?.partial_terms??selectedOutputPreset?.partial_terms??selected?.partial_terms}</p>}
      </details>}
     </section>
     {!chatEnabled&&activeJob && <JobDetail onDraft={canCreate(workspace?.role)?useInputDraft:undefined} draftDisabled={composerLocked} onParent={id=>navigate('jobs',id)} onError={report} job={activeJob} connected={connected} cancelPending={cancelPending} onCancel={cancel} onSource={openSource} onDownload={openDownload} onClose={()=>setActiveJob(null)}/>}
    </>}
    {section==='projects' && <>
     <PageTitle eyebrow="YOUR CREATIVE SHELF" title="All your beginnings." description="Keep drafts, takes and finished work in one place."/>
     {!session?<Empty title="Connect your workspace" body="Your private projects will appear here." action="Connect workspace" onAction={()=>setLoginOpen(true)}/>:projectRoute.kind==='loading'?<p role="status">Loading project…</p>:projectRoute.kind==='unavailable'?<><button className="text-button" onClick={()=>navigate('projects')}>← All projects</button><Empty title="Project unavailable" body="This project is unavailable in the selected workspace."/></>:routedProject?<><button className="text-button" onClick={()=>navigate('projects')}>← All projects</button><ProjectDetail key={`${session.user.id}:${workspaceID}:${routedProject.id}`} project={routedProject} jobs={jobs} catalog={catalog} writable={canCreate(workspace?.role)} onJob={job=>{setActiveJob(job);setJobs(items=>[job,...items.filter(item=>item.id!==job.id)]);navigate('jobs',job.id);}} onUpdated={loadWorkspace} onDeleted={()=>{if(projectID===routedProject.id||preparedRef.current?.quote.project_id===routedProject.id){setPrompt('');setLyrics('');setStyle('');setConditioning(emptyConditioning());setAttachments([]);setMissingAttachments([]);setDraftOrigin(null);setActiveJob(null);setSource(null);invalidateQuote();}setPendingFiles(pendingUploads());navigate('projects');}} onCreate={()=>{if(preparedRef.current&&preparedRef.current.quote.project_id!==routedProject.id)setNotice('Finish or recover your current creation before changing its project.');else if(!creatingRef.current&&!uploadStatus&&!resumeFile.current)setProjectID(routedProject.id);navigate('create');}} onError={report}/></>:<><form className="new-project-form" onSubmit={e=>{e.preventDefault();createProject();}}><label htmlFor="project-name" className="sr-only">Project name</label><input id="project-name" placeholder="Name a new project" value={projectName} maxLength={160} onChange={e=>setProjectName(e.target.value)}/><button className="primary-button" disabled={!!busy||!projectName.trim()||!canCreate(workspace?.role)}><Icon name="plus" size={18}/> New project</button></form><div className="project-grid">{projects.map((p,i)=><button className="project-card" key={p.id} onClick={()=>{if(!preparedRef.current&&!creatingRef.current&&!uploadStatus&&!resumeFile.current)setProjectID(p.id);navigate('projects',p.id);setNotice(`Selected ${p.name}.`);}}><div className={`project-cover cover-${i%3}`}><Icon name="folder" size={38}/><span>{jobs.filter(j=>j.project_id===p.id).length} jobs</span></div><strong>{p.name}{p.is_archived?' · Archived':''}</strong><span>{date(p.updated_at??p.created_at)}{p.revision?` · Version ${p.revision}`:''}</span></button>)}</div>{projects.length===0&&<Empty title="Everything starts somewhere." body="Create a project to collect your first ideas."/>}</>}
    </>}
    {section==='history'&&chatEnabled&&<><ChatHistoryPage key={`${session?.user.id}:${workspaceID}`} chats={historyChats} loading={historyLoading} hasMore={historyCursor!==null} loadingMore={historyMore} onOpen={id=>navigate('create',id)} onLoadMore={()=>void refreshChats(true,true)} onRename={renameChat} onDelete={deleteChat} onNewChat={()=>void newChat()} writable={canCreate(workspace?.role)} busy={composerLocked||chatLoading}/><button className="text-button" onClick={()=>navigate('jobs')}>View earlier creations</button></>}
    {section==='jobs' && <><PageTitle eyebrow="IN MOTION & IN THE MAKING" title="See how it’s coming." description="Every job, its result and its final charge. Ready when you are."/>{activeJob && <JobDetail onDraft={canCreate(workspace?.role)?useInputDraft:undefined} draftDisabled={composerLocked} onParent={id=>navigate('jobs',id)} onError={report} job={activeJob} connected={connected} cancelPending={cancelPending} onCancel={cancel} onSource={openSource} onDownload={openDownload} onClose={()=>setActiveJob(null)}/>}<JobList jobs={jobs} projects={projects} onOpen={openJob}/>{jobs.length===0&&<Empty title="A little quiet here." body="Your creations will arrive here, even if you start on another device." action="Make something" onAction={()=>navigate('create')}/>}</>}
    {section==='model-lab'&&(session&&workspaceID?<ModelLab key={`${session.user.id}:${workspaceID}`} userID={session.user.id} workspaceID={workspaceID} onError={report}/>:<Empty title="Sign in to Model lab" body="Connect your account and choose a workspace to view its model experiments." action="Connect workspace" onAction={()=>setLoginOpen(true)}/>)}
    {section==='staff'&&session?.user.is_staff&&<StaffWorkspace key={`${session.user.id}:${workspaceID}`} onError={report}/>}
    {section==='staff'&&!session?.user.is_staff&&<Empty title="Staff access required" body="This workspace is available to verified staff accounts."/>}
    {section==='account' && <><PageTitle eyebrow="YOUR CORNER OF TULSHE" title="Room for your ideas." description="Account, workspace and every credit, clearly accounted for."/>{session&&workspace?<AccountCenter key={`${session.user.id}:${workspaceID}`} session={session} workspace={workspace} wallet={wallet} onUpdated={loadWorkspace} onSession={value=>{configureSession(value);setSession(value);}} onError={report} onLogout={logout} onDelete={()=>setConfirmDelete(true)} onWorkspace={setWorkspaceID}/>:<Empty title="Make yourself at home." body="Connect your account to see your workspace and preferences." action="Connect workspace" onAction={()=>setLoginOpen(true)}/>}</>}
   </main></div>
  {providerSetup&&<Dialog title={'Connect '+HOSTED_TEXT_PROVIDERS.find(provider=>provider.id===providerSetup)!.label} onClose={()=>setProviderSetup(null)}><ExternalTextModels providerID={providerSetup} onClose={()=>setProviderSetup(null)}/></Dialog>}
  {source&&<Dialog title="Follow the evidence." onClose={()=>setSource(null)}>{source.source_kind==='workspace_text'?<WorkspaceSourceRecord source={source} jobID={activeJob?.id}/>:<><span className="eyebrow">SOURCE RECORD</span><h3>{source.title}</h3><blockquote>{source.passage??'No retained excerpt is available for this source.'}</blockquote><SourceMetadata source={source}/>{safeSourceURL(source.url)&&<a className="secondary-button source-link" href={safeSourceURL(source.url)!} target="_blank" rel="noopener noreferrer">Open original source <Icon name="external" size={16}/></a>}</>}</Dialog>}
  {confirmDelete&&<Dialog title="Delete this account?" onClose={()=>setConfirmDelete(false)}><p>Private content becomes unavailable and cleanup is scheduled. Required financial audit records follow the server retention policy. Export any work you want to keep before continuing.</p><div className="dialog-actions"><button className="secondary-button" onClick={()=>setConfirmDelete(false)}>Keep account</button><button className="danger-button" onClick={async()=>{try{await api.deleteAccount();if(session)clearAccountStorage(session.user.id);configureSession(null);scope.current+=1;preparationOwner.current=null;setModelPreparation(null);setPreparationInvalid(false);setPreparationCatalogLoading(false);setBusy(value=>value==='prepare-model'?'':value);setSession(null);setCapabilities([]);setCatalog(null);setAttachments([]);setMissingAttachments([]);setDraftOrigin(null);setPendingFiles([]);setUploadStatus('');setQuote(null);preparedRef.current=null;setSubmissionPhase(null);setSource(null);setProjects([]);setProjectsScope('');setJobs([]);setWallet(null);setActiveJob(null);setPrompt('');setConfirmDelete(false);setNotice('Account deletion requested.');}catch(e){report(e);}}}>Delete account</button></div></Dialog>}
 </div>;
}
function PageTitle({eyebrow,title,description}:{eyebrow:string;title:string;description:string}){return <section className="page-heading compact"><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></section>;}
function Empty({title,body,action,onAction}:{title:string;body:string;action?:string;onAction?:()=>void}){return <div className="empty-state"><Icon name="spark" size={32}/><h2>{title}</h2><p>{body}</p>{action&&<button className="secondary-button" onClick={onAction}>{action}<Icon name="arrow" size={16}/></button>}</div>;}
function JobList({jobs,projects,onOpen}:{jobs:Job[];projects:Project[];onOpen:(job:Job)=>void}){return <div className="job-list">{jobs.map(job=><button className="job-row" key={job.id} onClick={()=>onOpen(job)}><span className={`job-icon ${terminal(job.state)?'finished':''}`}><Icon name={job.mode==='text'?'text':job.mode==='image'?'image':job.mode==='video'?'video':job.mode?.includes('research')?'research':'music'} size={20}/></span><span className="job-title"><strong>{projects.find(p=>p.id===job.project_id)?.name??'Creation'}</strong><small>{job.mode?.replaceAll('_',' ')} · {date(job.created_at)}</small></span><span className={`state-pill state-${job.state}`}>{job.reconciling?'Awaiting reconciliation':stateCopy[job.state]??job.state}</span><span className="job-charge">{job.charge_state==='reserved'?`${credits(job.max_credits)} held`:`${credits(job.charged_credits)} credits`}</span><Icon name="arrow" size={17}/></button>)}</div>;}
function ChatJobResponse({job,connected,onSource,onDownload,onError,onCancel}:{job:Job;connected:boolean;onSource:(source:Source)=>void;onDownload:(asset:ArtifactManifest)=>void;onError:(error:unknown)=>void;onCancel?:()=>void}){
 const output=job.result,report=output?.report,text=output?.text??job.output_text;
 return <div className="chat-job-response">{!terminal(job.state)&&<AgentActivity job={job} connected={connected} onSource={onSource}/>}<JobProgress value={job.progress} active={!terminal(job.state)} state={job.state} mode={job.mode} startedAt={job.created_at}/>{!terminal(job.state)&&job.mode!=='video'&&!text&&<p role="status">Creating your response…</p>}{job.error&&<p role="alert">{job.error.message}</p>}{hasCalculatorOutput(job)?<CalculatorOutput job={job}/>:hasJSONOutput(job)?<StructuredOutput job={job}/>:text?<div className="chat-assistant-text" dir="auto">{text}</div>:null}{report&&<ResearchReportView report={report} partial={job.state==='partial'} onSource={onSource} onExport={()=>downloadJSON(report,'tulshe-research-report.json')}/>}{output?.assets?.map(asset=><ArtifactPreview key={asset.asset_id} asset={asset} onDownload={onDownload}/>)}{!terminal(job.state)&&onCancel&&<button type="button" className="text-button" onClick={onCancel}>{job.mode==='text'?'Stop response':'Cancel generation'}</button>}{terminal(job.state)&&<details className="chat-response-details"><summary>Agent activity</summary><AgentActivity job={job} connected={connected} onSource={onSource}/></details>}<details className="chat-response-details"><summary>Response details</summary><p>{job.model_id} · {credits(job.charged_credits)} credits</p>{output?.usage&&<UsageDetails usage={output.usage}/>}<ResourceReport id={job.id} onError={onError}/></details></div>;
}
function JobDetail({job,onDraft,draftDisabled,onParent,onError,connected,cancelPending,onCancel,onSource,onDownload,onClose}: {job:Job;onDraft?:(id:string)=>void;draftDisabled:boolean;onParent:(id:string)=>void;onError:(error:unknown)=>void;connected:boolean;cancelPending:boolean;onCancel:(stop?:boolean)=>void;onSource:(source:Source)=>void;onDownload:(asset:ArtifactManifest)=>void;onClose:()=>void}){
 const output=job.result,report=output?.report;return <section className="job-detail" aria-label="Job result"><div className="job-detail-header"><div><span className="eyebrow">{job.mode?.replaceAll('_',' ')} · {job.id.slice(0,13)}</span><h2>{job.reconciling?'Checking with the provider':stateCopy[job.state]??job.state}</h2></div><div className="button-row">{onDraft&&['text','research_brief','deep_research'].includes(job.mode)&&<button className="secondary-button" disabled={draftDisabled} onClick={()=>onDraft(job.id)}>{job.mode==='text'?'Use as draft':'New research version'}</button>}{!terminal(job.state)&&<button className="secondary-button" disabled={cancelPending} onClick={()=>onCancel(job.mode==='text'&&!hasJSONOutput(job)&&!hasCalculatorOutput(job))}>{cancelPending?'Request pending…':hasCalculatorOutput(job)?'Cancel calculator':hasJSONOutput(job)?'Cancel JSON response':job.mode==='text'?'Stop and save':'Cancel job'}</button>}<button className="icon-button" aria-label="Close job details" onClick={onClose}><Icon name="close"/></button></div></div>{!connected&&!terminal(job.state)&&<p className="fixture-note">Live updates paused. Status refreshes automatically; your job continues on the server.</p>}{!output&&!terminal(job.state)&&job.mode!=='video'&&<div className="processing-state"><span className="processing-orbit"/><span>{cancelPending?'Waiting for authoritative cancellation.':hasCalculatorOutput(job)?'Calculating. The verified answer appears when complete.':hasJSONOutput(job)?'Creating a JSON response. Output appears when complete.':'A little something is taking shape.'}</span></div>}<JobProgress value={job.progress} active={!terminal(job.state)} state={job.state} mode={job.mode} startedAt={job.created_at}/><AgentActivity job={job} connected={connected} onSource={onSource}/>{job.error&&<p className="inline-error" role="alert">{job.error.message}</p>}{typeof job.error?.details?.case_id==='string'&&<SafetyCase id={job.error.details.case_id} onError={onError}/>}{hasCalculatorOutput(job)?<CalculatorOutput key={job.id} job={job}/>:hasJSONOutput(job)?<StructuredOutput key={job.id} job={job}/>:((output?.text??job.output_text)&&<div className="text-output" dir="auto">{output?.text??job.output_text}<button className="text-button" onClick={()=>navigator.clipboard.writeText(String(output?.text??job.output_text))}>Copy text</button></div>)}{report&&<ResearchReportView report={report} partial={job.state==='partial'} onSource={onSource} onExport={()=>downloadJSON(report,'tulshe-research-report.json')}/>}{output?.assets?.map(asset=><ArtifactPreview asset={asset} onDownload={onDownload} key={asset.asset_id}/>)}<ResourceReport id={job.id} onError={onError}/>{output?.usage&&<UsageDetails usage={output.usage}/>}<div className="settlement"><span><strong>{credits(job.max_credits)}</strong> reserved</span><span><strong>{credits(job.charged_credits)}</strong> spent</span><span><strong>{credits(job.released_credits)}</strong> released</span><span className="charge-state">{job.charge_state}</span></div>{job.parent_job_id&&<button className="text-button" onClick={()=>onParent(job.parent_job_id!)}>View parent creation</button>}<AvailabilityDetails acceptedDeadline={job.document_source_expires_at}/>{job.release_id&&<p className="provenance">Pinned release: {job.release_id}</p>}</section>;
}

function ArtifactPreview({asset}:{asset:ArtifactManifest;onDownload:(asset:ArtifactManifest)=>void}) {
 return <div className="asset-result"><AssetViewer id={asset.asset_id} mimeType={asset.mime_type} label={asset.mime_type.startsWith('image/')?'Generated image result':asset.mime_type.startsWith('video/')?'Generated video preview':'Generated audio preview'} dimensions={asset} duration={asset.duration_ms}/><div><strong>Generated artifact</strong><span>{asset.mime_type} · {asset.width&&asset.height?`${asset.width} × ${asset.height}`:asset.duration_ms?`${asset.duration_ms/1000} seconds`:'Ready'}</span>{asset.sample_rate&&<span>{asset.sample_rate.toLocaleString()} Hz · {asset.channels??'—'} channel(s){asset.codec?` · ${asset.codec}`:''}</span>}<small>{asset.synthetic?'Synthetic development fixture':'Model output'} · {asset.release_id}</small></div>{asset.captions?.length?<details><summary>Caption transcript</summary>{asset.captions.map((caption,index)=><p key={index}>{typeof caption.text==='string'?caption.text:''}</p>)}</details>:null}</div>;
}
