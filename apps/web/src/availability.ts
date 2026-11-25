import type {Asset,Quote} from '../../../sdk/typescript';

export const RETENTION_DAY_MICROS=86_400_000_000n;
export function retentionDays(value:unknown):number|null{
 return typeof value==='number'&&Number.isSafeInteger(value)&&value>=1&&value<=180?value:null;
}

/** Compare the aware ISO instants actually returned by the Python API. */
export function availabilityInstant(value:unknown):bigint|null{
 if(typeof value!=='string')return null;
 const match=/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|[+-]\d{2}:\d{2})$/.exec(value);
 if(!match)return null;
 const [,year,month,day,hour,minute,second,fraction='',zone]=match;
 const y=Number(year),m=Number(month),d=Number(day);
 const days=[31,y%4===0&&(y%100!==0||y%400===0)?29:28,31,30,31,30,31,31,30,31,30,31];
 if(y<1||m<1||m>12||d<1||d>days[m-1]||Number(hour)>23||Number(minute)>59||Number(second)>59)return null;
 if(zone!=='Z'&&(Number(zone.slice(1,3))>23||Number(zone.slice(4,6))>59))return null;
 const milliseconds=Date.parse(`${year}-${month}-${day}T${hour}:${minute}:${second}${zone}`);
 return Number.isFinite(milliseconds)?BigInt(milliseconds)*1000n+BigInt(fraction.padEnd(6,'0')):null;
}

export function earliestSourceExpiry(assets:ReadonlyArray<Pick<Asset,'expires_at'>>):string|null{
 if(!assets.length)return null;
 let earliest:string|null=null,instant:bigint|null=null;
 for(const asset of assets){
  const value=asset.expires_at;if(typeof value!=='string')return null;
  const next=availabilityInstant(value);if(next===null)return null;
  if(instant===null||next<instant){instant=next;earliest=value;}
 }
 return earliest;
}

export function quotedDocumentDeadline(quote:Quote):string|null{
 const days=retentionDays(quote.retention_days),created=availabilityInstant(quote.created_at);
 const sources=quote.document_sources,actual=availabilityInstant(quote.document_source_expires_at);
 if(days===null||created===null||actual===null||!Array.isArray(sources)||!sources.length)return null;
 let expected=created+BigInt(days)*RETENTION_DAY_MICROS;
 for(const source of sources){const expiry=availabilityInstant(source?.expires_at);if(expiry===null)return null;if(expiry<expected)expected=expiry;}
 return actual===expected?quote.document_source_expires_at!:null;
}

export function availabilityLabel(value:string):string|null{
 const instant=availabilityInstant(value);if(instant===null)return null;
 return new Date(Number(instant/1000n)).toISOString().slice(0,19).replace('T',' ')+' UTC';
}
