import type {Source} from '../../../sdk/typescript';

const timestamp=(value:unknown)=>typeof value==='string'&&Number.isFinite(Date.parse(value))?new Date(value).toLocaleString():null;

export default function SourceMetadata({source}:{source:Source}){
 const declared=source.publication_metadata as {status?:unknown;precision?:unknown;date?:unknown}|undefined;
 const declaredDate=declared?.status==='source_declared'&&declared.precision==='date'&&typeof declared.date==='string'&&/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(declared.date)?declared.date:null;
 const published=timestamp(source.published_at)??declaredDate,retrieved=timestamp(source.retrieved_at),modified=timestamp(source.modified_at),expires=timestamp(source.expires_at);
 return <><dl className="source-metadata">
  <dt>{declared?.status==='source_declared'?'Published (source declared)':'Published'}</dt><dd>{published??'Not supplied by the source'}</dd>
  {modified&&<><dt>Source updated</dt><dd>{modified}</dd></>}
  {retrieved&&<><dt>Retrieved</dt><dd>{retrieved}</dd></>}
  {source.license&&<><dt>Text use</dt><dd>{source.license}</dd></>}
  {source.attribution&&<><dt>Attribution</dt><dd>{source.attribution}</dd></>}
  {expires&&<><dt>Capture retention limit</dt><dd>{expires}</dd></>}
  {source.digest&&<><dt>Digest</dt><dd><code>{source.digest}</code></dd></>}
 </dl>
 {expires&&<p className="fine-print">Workspace or report retention may end sooner.</p>}
 <p className="fine-print">Retrieval time records when this excerpt was captured; it does not establish publication time or freshness.</p></>;
}
