import {useEffect,useId,useRef,useState} from 'react';
import {api,requestEpoch} from './api';
import {safeSourceURL} from './state';
import type {Asset,Capability} from './types';
import {ltxReferenceQuality} from './videoReferenceQuality';
import './VideoReferenceQuality.css';

export interface VideoReferenceQualityProps {
 asset:Asset;
 capability:Capability;
 parameters?:Record<string,unknown>;
 durationSeconds:number;
 disabled:boolean;
 scopeKey:string;
 approved:boolean;
 onApprove:(value:boolean)=>void;
 onShortTest:()=>void;
}
type Preview={context:string;epoch:number;token:number;url:string;expiresAt:number;loaded:boolean};

export default function VideoReferenceQuality({asset,capability,parameters={},durationSeconds,disabled,scopeKey,approved,onApprove,onShortTest}:VideoReferenceQualityProps){
 const quality=ltxReferenceQuality(capability,asset,parameters),id=useId();
 const context=JSON.stringify([scopeKey,asset.id,asset.sha256,asset.workspace_id,asset.project_id,asset.state,
  asset.expires_at,quality?.width,quality?.height,quality?.targetWidth,quality?.targetHeight,quality?.crop,durationSeconds]);
 const liveContext=useRef(context);liveContext.current=context;
 const approval=useRef(onApprove);approval.current=onApprove;
 const mounted=useRef(true),generation=useRef(0),pending=useRef<number|null>(null);
 const [preview,setPreview]=useState<Preview|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const visible=preview?.context===context&&preview.epoch===requestEpoch()?preview:null;
 const needsReview=quality?.needsReviewFor(durationSeconds)===true;
 const loaded=visible?.loaded===true;
 function valid(token:number,expected:string,epoch:number){return mounted.current&&generation.current===token&&liveContext.current===expected&&requestEpoch()===epoch;}
 function clear(){generation.current++;pending.current=null;setPreview(null);setBusy(false);setError('');approval.current(false);}
 useEffect(()=>{
  mounted.current=true;
  const changed=()=>clear();window.addEventListener('tulshe:context',changed);
  return()=>{mounted.current=false;generation.current++;pending.current=null;window.removeEventListener('tulshe:context',changed);};
 },[]);
 useEffect(()=>{clear();return()=>{generation.current++;pending.current=null;};},[context]);
 useEffect(()=>{
  if(!visible)return;
  const original=visible;
  const timer=window.setTimeout(()=>{
   if(valid(original.token,original.context,original.epoch)){
    generation.current++;setPreview(null);approval.current(false);
    setError('The preview permission expired. Preview the opening frame again before approving it.');
   }
  },Math.min(2147483647,Math.max(0,original.expiresAt-Date.now())));
  return()=>window.clearTimeout(timer);
 },[visible?.url,visible?.expiresAt,visible?.token]);
 async function showPreview(){
  if(disabled||pending.current!==null||!quality||asset.state!=='ready')return;
  const token=++generation.current,expected=context,epoch=requestEpoch();pending.current=token;
  approval.current(false);setPreview(null);setBusy(true);setError('');
  try{
   const result=await api.assetLink(asset.id);if(!valid(token,expected,epoch))return;
   const url=safeSourceURL(new URL(result.url,window.location.origin).href),expiresAt=Date.parse(result.expires_at);
   if(!url||!Number.isFinite(expiresAt)||expiresAt<=Date.now())throw new Error('invalid-preview');
   setPreview({context:expected,epoch,token,url,expiresAt,loaded:false});
  }catch{
   if(valid(token,expected,epoch)){setPreview(null);approval.current(false);setError('The reference preview is unavailable. Refresh source files and try again.');}
  }finally{
   if(pending.current===token)pending.current=null;
   if(valid(token,expected,epoch))setBusy(false);
  }
 }
 function imageLoaded(original:Preview){
  if(valid(original.token,original.context,original.epoch)&&Date.now()<original.expiresAt)
   setPreview(current=>current?.token===original.token?{...current,loaded:true}:current);
 }
 function imageFailed(original:Preview){
  if(valid(original.token,original.context,original.epoch)){
   setPreview(null);approval.current(false);setError('The reference preview could not be loaded. Preview it again before approving.');
  }
 }
 if(!quality)return null;
 const retained=Math.round(quality.retainedFraction*100),crop=quality.retainedFraction<.999;
 return <section className="video-reference-quality" aria-label="Video reference quality">
  <h3>Review the opening frame</h3>
  <p>LTX uses this image as its first frame. It does not lock a face identity or turn a portrait into an approved superhero design automatically.</p>
  {quality.orientationUnverified?<p className="video-reference-crop-note">JPEG orientation metadata can change the crop. This browser preview is a framing estimate. For reliable framing, use an upright PNG with orientation metadata removed and check it before continuing.</p>:crop?<p className="video-reference-crop-note">The {quality.width.toLocaleString()} × {quality.height.toLocaleString()} reference is center-cropped to {quality.targetWidth} × {quality.targetHeight}. About {retained}% of its area remains. The crop can remove the top, bottom or sides of the subject.</p>
   :<p>The reference matches the {quality.targetWidth} × {quality.targetHeight} video shape.</p>}
  <p className="video-reference-workflow">For a face-to-superhero scene: create and approve a {quality.targetWidth>quality.targetHeight?'landscape':'portrait'} superhero image first, then try one simple 3–5-second motion shot before a longer video. Repeated windows can drift from the reference.</p>
  <div className="button-row"><button type="button" className="secondary-button" disabled={disabled||busy||asset.state!=='ready'} onClick={()=>void showPreview()}>{busy?'Loading opening frame…':'Preview opening frame'}</button>
   {durationSeconds>5&&<button type="button" className="text-button" disabled={disabled} onClick={onShortTest}>Use 5-second motion test</button>}</div>
  {visible&&<figure className="video-reference-frame"><div style={{aspectRatio:`${quality.targetWidth} / ${quality.targetHeight}`}}><img key={`${visible.context}:${visible.token}`} src={visible.url} style={quality.orientationUnverified?undefined:{width:`${quality.width/quality.crop.width*100}%`,height:`${quality.height/quality.crop.height*100}%`,left:`${-quality.crop.x/quality.crop.width*100}%`,top:`${-quality.crop.y/quality.crop.height*100}%`,maxWidth:'none',objectFit:'fill'}} alt="Reference image cropped to the video opening-frame shape" onLoad={()=>imageLoaded(visible)} onError={()=>imageFailed(visible)} referrerPolicy="no-referrer"/></div><figcaption>{quality.orientationUnverified?'This is a browser framing estimate; JPEG orientation may differ in the model.':'This previews the reference framing.'} It is not a generated superhero image. Inspect the visible subject and framing yourself.</figcaption></figure>}
  {needsReview&&<label className="video-reference-approval" htmlFor={id+'-approve'}><input id={id+'-approve'} type="checkbox" checked={approved&&loaded} disabled={disabled||!loaded} onChange={event=>{if(loaded&&!disabled)onApprove(event.target.checked);}}/>I checked this opening frame and accept the crop</label>}
  {needsReview&&!loaded&&<p className="video-reference-review-note">Preview and check the opening frame before submitting this longer reference video.</p>}
  {error&&<p role="alert" className="video-reference-preview-error">{error}</p>}
 </section>;
}
