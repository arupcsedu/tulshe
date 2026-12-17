import type {Asset} from './types';

export default function ImageReferenceControl({assets,value,disabled,uploading,loading,error,hasMore,onChange,onUpload,onRefresh,onMore}:{
 assets:Asset[];value:string;disabled:boolean;uploading:boolean;loading:boolean;error:string;hasMore:boolean;
 onChange:(id:string)=>void;onUpload:()=>void;onRefresh:()=>void;onMore:()=>void;
}){
 const images=assets.filter(asset=>['image/png','image/jpeg'].includes(asset.mime_type));
 return <fieldset className="conditioning-inputs image-reference-input" disabled={disabled}>
  <legend>Reference image (optional)</legend>
  <p>Add one image and describe the image you want. The compatible model is selected automatically.</p>
  <div className="button-row"><button type="button" className="secondary-button" disabled={uploading} onClick={onUpload}>{value?'Replace reference image':'Add reference image'}</button>{value&&<button type="button" className="text-button" onClick={()=>onChange('')}>Remove reference image</button>}</div>
  <label>Use a project image<select aria-label="Reference image" value={value} onChange={event=>onChange(event.target.value)}><option value="">No reference image — use the prompt</option>{images.map(asset=><option key={asset.id} value={asset.id} disabled={asset.state!=='ready'}>{asset.filename??asset.id}{asset.state!=='ready'?` · ${asset.state}`:''}</option>)}</select></label>
  {value&&<p className="fine-print">The original stays unchanged. Orientation and model dimensions are adjusted automatically when needed.</p>}
  <div className="button-row"><button type="button" className="text-button" disabled={loading} onClick={onRefresh}>Refresh source files</button>{hasMore&&<button type="button" className="text-button" disabled={loading} onClick={onMore}>Load older project files</button>}</div>
  {loading&&<p role="status">Loading source files…</p>}{error&&<p role="alert">{error}</p>}
 </fieldset>;
}
