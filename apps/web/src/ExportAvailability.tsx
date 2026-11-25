import type {Quote} from '../../../sdk/typescript';
import {availabilityLabel,retentionDays} from './availability';

export default function ExportAvailability({quote}:{quote:Quote}){
 if(quote.route!=='editor-export')return null;
 const days=retentionDays(quote.retention_days);
 const price=availabilityLabel(quote.expires_at),source=quote.export_source_expires_at;
 const sourceLabel=typeof source==='string'?availabilityLabel(source):null;
 return <div className="export-availability" role="note" aria-label="Export availability">
  {price?<p>Price available until <time dateTime={quote.expires_at}>{price}</time>.</p>:<p>Price validity is not specified for this saved price.</p>}
  {days!==null?<p>Hosted export retention: up to <strong>{days} {days===1?'day':'days'}</strong> after publication.</p>:<p>Hosted export retention is not specified for this saved price.</p>}
  {sourceLabel&&source?<p>Upstream source availability limit: <time dateTime={source}>{sourceLabel}</time>.</p>:<p>Source availability limit is not specified for this saved price.</p>}
  <p className="fine-print">Export availability cannot extend past its sources. Source deletion or expiry can make the export unavailable sooner.</p>
 </div>;
}
