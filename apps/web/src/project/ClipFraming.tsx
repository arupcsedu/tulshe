import type {TimelineFraming} from '../../../../sdk/typescript';

export default function ClipFraming({index,framing,onChange}:{index:number;framing?:TimelineFraming;onChange:(value:TimelineFraming|undefined)=>void}){
 const position=framing??{x:500,y:500};
 return <details className="clip-framing"><summary>Framing</summary>
  <p className="fine-print">Choose which part of the source fills the canvas. Center is the default. The original file stays unchanged.</p>
  <div className="settings-grid">{([['x','Horizontal'],['y','Vertical']] as const).map(([axis,label])=><label key={axis}>
   {label} position · {(position[axis]/10).toFixed(1)}%
   <input type="range" min="0" max="1000" step="1" aria-label={`Clip ${index+1} ${label.toLowerCase()} framing`} value={position[axis]} onChange={event=>onChange({...position,[axis]:Number(event.target.value)})}/>
  </label>)}</div>
  <button className="text-button" disabled={framing===undefined} onClick={()=>onChange(undefined)}>Reset framing</button>
 </details>;
}
