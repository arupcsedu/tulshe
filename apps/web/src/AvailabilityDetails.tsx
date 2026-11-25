import type {Asset,Capability,Quote} from '../../../sdk/typescript';
import {availabilityLabel,earliestSourceExpiry,quotedDocumentDeadline,retentionDays} from './availability';
import {DOCUMENT_ROUTE} from './workspaceDocuments';

export default function AvailabilityDetails({capability,quote,assets=[],acceptedDeadline}: {
 capability?:Capability;quote?:Quote|null;assets?:Asset[];acceptedDeadline?:string;
}){
 const history=acceptedDeadline!==undefined,documents=history||(quote?.route??capability?.route)===DOCUMENT_ROUTE;
 const days=history?null:retentionDays(quote?quote.retention_days:capability?.retention_days);
 const deadline=history?acceptedDeadline:quote&&documents?quotedDocumentDeadline(quote):documents?earliestSourceExpiry(assets):null;
 const label=deadline?availabilityLabel(deadline):null;
 const legacyUnknown=!!quote&&!documents&&quote.retention_days===undefined&&capability?.id===quote.capability_id&&capability.retention_days===undefined;
 const unavailableQuote=!!quote&&!legacyUnknown&&(days===null||documents&&!label);
 if(days===null&&!label&&!unavailableQuote&&!legacyUnknown)return null;
 return <div className="availability-details" role="note" aria-label="Content availability">
  {days!==null&&<p>Hosted content: up to <strong>{days} {days===1?'day':'days'}</strong>.</p>}
  {label&&deadline&&<p>{history||quote?'Report and exports available no later than':'Earliest selected source expiry'}: <time dateTime={deadline}>{label}</time>.</p>}
  {unavailableQuote&&<p>Saved availability terms are unavailable. Create will obtain a fresh price.</p>}
  {legacyUnknown&&<p>Hosted retention is not specified for this saved price.</p>}
  {documents&&<p className="fine-print">Reports can expire sooner. Deleting or expiring a source also withdraws its report and exports.</p>}
 </div>;
}
