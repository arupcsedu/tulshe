"""Inert research documents with complete claims, evidence and provenance."""
import hashlib,html,json
from pathlib import Path
import re
import tempfile

MAX_REPORT_BYTES=1024*1024
MAX_PDF_PAGES=250
MAX_PDF_BYTES=16*1024*1024

def checked(report):
    if not isinstance(report,dict) or len(json.dumps(report,ensure_ascii=False).encode())>MAX_REPORT_BYTES:raise ValueError('Research document exceeds its bounded report size')
    if len(report.get('claims',[]))>200 or len(report.get('sources',[]))>128:raise ValueError('Research document exceeds its bounded evidence count')
    if 'layout_version' in report or 'sections' in report:
        from services.research.report import verify_sections
        verify_sections(report)
    return report

def section_content(report):
    """Resolve validated references; prose remains in the canonical evidence."""
    if 'sections' not in report:return []
    claims={claim['id']:claim for claim in report['claims']}
    return [(section,[claims[ident] for ident in section['claim_ids']]) for section in report['sections']]

def claim_text(claim):
    return str(claim.get('text',''))+' ['+', '.join(claim.get('source_ids',[]))+']'+(' (conflicting evidence)' if claim.get('conflict') else '')

def md_text(value):
    # HTML and Markdown metacharacters are escaped; source URLs remain inert text.
    value=str(value).replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
    return re.sub(r'([\\`*_{}\[\]()#+.!|>~-])',r'\\\1',value)

def markdown(report):
    checked(report)
    sections=['# '+md_text(report.get('title','Research report')),'Coverage: '+md_text(report.get('coverage','unknown'))+'; '+md_text(report.get('completion_reason','unknown'))]
    organized=section_content(report)
    if organized:
        for section,claims in organized:
            sections.append('## '+md_text(section['title']))
            sections.extend('- '+md_text(claim_text(claim)) for claim in claims)
            sections.extend(md_text(note) for note in section['notes'])
            if section['relation_ids']:sections.append('Evidence relations: '+md_text(', '.join(section['relation_ids'])))
    else:
        sections.extend([md_text(report.get('summary',report.get('answer',''))),'## Claims'])
        sections.extend('- '+md_text(claim_text(claim)) for claim in report.get('claims',[]))
    sections.append('## Evidence')
    for source in report.get('sources',[]):
        sections.extend(['### '+md_text(source.get('id',''))+' '+md_text(source.get('title','')),'URL: '+md_text(source.get('url','')),'Version: '+md_text(source.get('version_url',source.get('revision',''))),'Retrieved: '+md_text(source.get('retrieved_at','')),'License: '+md_text(source.get('license','')),'SHA-256: '+md_text(source.get('digest','')),md_text(source.get('passage',''))])
    sections.extend(['## Complete report and provenance','```json\n'+json.dumps(report,ensure_ascii=True,sort_keys=True,indent=2).replace('`','\\u0060').replace('<','\\u003c').replace('>','\\u003e')+'\n```'])
    return '\n\n'.join(sections)+'\n'

def pdf(report,path,cancelled=lambda:False):
    checked(report)
    from reportlab.platypus import SimpleDocTemplate
    from .pdf_text import TextBlock,renderer_profile
    profile=renderer_profile()
    items=[]
    def add(value,kind='body'):
        if cancelled():raise InterruptedError('Document export cancelled')
        items.append(TextBlock(str(value),font_size=14 if kind=='heading' else 9,
                               space_before=12 if kind=='heading' else 0,cancelled=cancelled))
    heading='heading'
    add(report.get('title','Research report'),heading)
    add('Coverage: '+str(report.get('coverage','unknown'))+'; '+str(report.get('completion_reason','unknown')))
    organized=section_content(report)
    if organized:
        for section,claims in organized:
            add(section['title'],heading)
            for claim in claims:add(claim_text(claim))
            for note in section['notes']:add(note)
            if section['relation_ids']:add('Evidence relations: '+', '.join(section['relation_ids']))
    else:
        add(report.get('summary',report.get('answer','')))
        add('Claims',heading)
        for claim in report.get('claims',[]):add(claim_text(claim))
    add('Evidence',heading)
    for source in report.get('sources',[]):
        add(str(source.get('id',''))+' '+str(source.get('title','')),heading)
        for key in ('url','version_url','revision','retrieved_at','license','digest','passage'):
            if source.get(key):add(key+': '+str(source[key]))
    add('Complete report and provenance',heading)
    add(json.dumps(report,ensure_ascii=True,sort_keys=True,indent=2))
    class BoundedDocument(SimpleDocTemplate):
        def afterPage(self):
            if cancelled():raise InterruptedError('Document export cancelled')
            if self.page>MAX_PDF_PAGES:raise ValueError('Research PDF exceeds its page ceiling')
    # Only a complete bounded PDF replaces the owned output path. Cancellation,
    # font/layout failures and page/byte ceilings remove their exact staging file.
    path=Path(path)
    with tempfile.NamedTemporaryFile(prefix='.research-pdf-',suffix='.tmp',dir=path.parent,delete=False) as stream:
        staging=Path(stream.name)
    try:
        BoundedDocument(str(staging),title=str(report.get('title','Research report'))[:200],author='Tulshe',pageCompression=1,
                        initialFontName=profile['font_names']['Latin']).build(items)
        if staging.stat().st_size>MAX_PDF_BYTES:raise ValueError('Research PDF exceeds its byte ceiling')
        staging.replace(path)
    finally:staging.unlink(missing_ok=True)
    return profile

def html_document(report):
    checked(report)
    escape=lambda value:html.escape(str(value))
    title=escape(report.get('title','Research report'))
    status=escape(str(report.get('coverage','unknown'))+' · '+str(report.get('completion_reason','unknown')))
    organized=section_content(report)
    if organized:
        content=''.join('<section><h2>'+escape(section['title'])+'</h2><ol>'
            +''.join('<li>'+escape(claim_text(claim))+'</li>' for claim in claims)+'</ol>'
            +''.join('<p>'+escape(note)+'</p>' for note in section['notes'])
            +('<p>Evidence relations: '+escape(', '.join(section['relation_ids']))+'</p>' if section['relation_ids'] else '')
            +'</section>' for section,claims in organized)
    else:
        content='<pre style="white-space:pre-wrap">'+escape(report.get('summary',report.get('answer',report.get('markdown',report))))+'</pre><h2>Claims</h2><ol>'
        content+=''.join('<li>'+escape(claim_text(claim))+'</li>' for claim in report.get('claims',[]))+'</ol>'
    sources=''.join('<li id="source-'+str(index)+'"><strong>'+escape(source.get('title',''))+'</strong><p>'
        +escape(source.get('url',''))+'</p><p>Retrieved '+escape(source.get('retrieved_at',''))
        +'</p><blockquote>'+escape(source.get('passage',''))+'</blockquote><code>'+escape(source.get('digest',''))+'</code></li>'
        for index,source in enumerate(report.get('sources',[])))
    appendix=escape(json.dumps(report,ensure_ascii=False,indent=2,sort_keys=True))
    return '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>'+title+'</title><body><main><h1>'+title+'</h1><p>Coverage: '+status+'</p>'+content+'<h2>Evidence</h2><ol>'+sources+'</ol><h2>Complete report and provenance</h2><pre style="white-space:pre-wrap">'+appendix+'</pre></main></body></html>'

def export(report,fmt,path,cancelled=lambda:False):
    profile=None
    if fmt=='md':Path(path).write_text(markdown(report),encoding='utf-8');mime='text/markdown'
    elif fmt=='pdf':profile=pdf(report,path,cancelled);mime='application/pdf'
    elif fmt=='html':Path(path).write_text(html_document(report),encoding='utf-8');mime='text/html'
    else:raise ValueError('Unsupported research document format')
    metadata={'mime_type':mime,'size_bytes':Path(path).stat().st_size,'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'report_export':True,'document_format':fmt,'complete_provenance':True}
    if profile is not None:metadata['pdf_renderer_profile']=profile
    return mime,metadata
