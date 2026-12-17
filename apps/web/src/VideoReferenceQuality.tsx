import {useEffect,useRef,useState} from 'react';
import {api,requestEpoch} from './api';
import {safeSourceURL} from './state';
import type {Asset,Capability} from './types';
import {ltxReferenceQuality} from './videoReferenceQuality';
import './VideoReferenceQuality.css';

export interface VideoReferenceQualityProps {
 asset:Asset;
 capability:Capability;
 parameters?:Record<string,unknown>;
 disabled:boolean;
 scopeKey:string;
}
type Preview={context:string;epoch:number;token:number;url:string;expiresAt:number;loaded:boolean};

export default function VideoReferenceQuality({asset,capability,parameters={},disabled,scopeKey}:VideoReferenceQualityProps){
 const quality=ltxReferenceQuality(capability,asset,parameters);
 const context=JSON.stringify([scopeKey,asset.id,asset.sha256,asset.workspace_id,asset.project_id,asset.state,
  asset.expires_at,quality?.width,quality?.height,quality?.targetWidth,quality?.targetHeight,quality?.crop]);
 const liveContext=useRef(context);liveContext.current=context;
 const mounted=useRef(true),generation=useRef(0),pending=useRef<number|null>(null);
 const [preview,setPreview]=useState<Preview|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const visible=preview?.context===context&&preview.epoch===requestEpoch()?preview:null;
 function valid(token:number,expected:string,epoch:number){return mounted.current&&generation.current===token&&liveContext.current===expected&&requestEpoch()===epoch;}
 function clear(){generation.current++;pending.current=null;setPreview(null);setBusy(false);setError('');}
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
    generation.current++;setPreview(null);
    setError('The preview expired. Open the preview again to inspect the framing.');
   }
  },Math.min(2147483647,Math.max(0,original.expiresAt-Date.now())));
  return()=>window.clearTimeout(timer);
 },[visible?.url,visible?.expiresAt,visible?.token]);
 async function showPreview(){
  if(disabled||pending.current!==null||!quality||asset.state!=='ready')return;
  const token=++generation.current,expected=context,epoch=requestEpoch();pending.current=token;
  setPreview(null);setBusy(true);setError('');
  try{
   const result=await api.assetLink(asset.id);if(!valid(token,expected,epoch))return;
   const url=safeSourceURL(new URL(result.url,window.location.origin).href),expiresAt=Date.parse(result.expires_at);
   if(!url||!Number.isFinite(expiresAt)||expiresAt<=Date.now())throw new Error('invalid-preview');
   setPreview({context:expected,epoch,token,url,expiresAt,loaded:false});
  }catch{
   if(valid(token,expected,epoch)){setPreview(null);setError('The reference preview is unavailable. Refresh source files and try again.');}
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
   setPreview(null);setError('The reference preview could not be loaded. You can retry the preview or continue without it.');
  }
 }
 if(!quality)return null;
 const retained=Math.round(quality.retainedFraction*100),crop=quality.retainedFraction<.999;
 return <section className="video-reference-quality" aria-label="Video reference quality">
  <h3>Automatic reference framing</h3>
  <p>Your image is automatically fitted and center-cropped to the {quality.targetWidth} × {quality.targetHeight} opening frame. The original file is preserved.</p>
  {quality.orientationUnverified?<p className="video-reference-crop-note">JPEG uploads are normalized automatically before generation. This preview uses browser orientation until the prepared PNG is ready.</p>:crop?<p className="video-reference-crop-note">About {retained}% of the image area remains after fitting. The crop can remove the top, bottom or sides of the subject.</p>
   :<p>The reference matches the video shape.</p>}
  <p>LTX uses the image as its first frame. It does not lock a face identity; longer motion can drift from the reference.</p>
  <div className="button-row"><button type="button" className="secondary-button" disabled={disabled||busy||asset.state!=='ready'} onClick={()=>void showPreview()}>{busy?'Loading opening frame…':'Preview opening frame'}</button></div>
  {visible&&<figure className="video-reference-frame"><div style={{aspectRatio:`${quality.targetWidth} / ${quality.targetHeight}`}}><img key={`${visible.context}:${visible.token}`} src={visible.url} style={quality.orientationUnverified?undefined:{width:`${quality.width/quality.crop.width*100}%`,height:`${quality.height/quality.crop.height*100}%`,left:`${-quality.crop.x/quality.crop.width*100}%`,top:`${-quality.crop.y/quality.crop.height*100}%`,maxWidth:'none',objectFit:'fill'}} alt="Reference image cropped to the video opening-frame shape" onLoad={()=>imageLoaded(visible)} onError={()=>imageFailed(visible)} referrerPolicy="no-referrer"/></div><figcaption>{quality.orientationUnverified?'Framing estimate before image normalization.':'Reference framing preview.'} Previewing is optional.</figcaption></figure>}
  {error&&<p role="alert" className="video-reference-preview-error">{error}</p>}
 </section>;
}
