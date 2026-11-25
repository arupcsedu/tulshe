"""Inert research documents with complete claims, evidence and provenance."""
import hashlib,html,json
from pathlib import Path
import re

MAX_REPORT_BYTES=1024*1024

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
    import reportlab
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
    font_name='TulsheVera'
    if font_name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(font_name,str(Path(reportlab.__file__).parent/'fonts'/'Vera.ttf')))
    supported=pdfmetrics.getFont(font_name).face.charWidths
    def text(value):
        value=''.join(c if ord(c) in supported or c in '\n\t' else c.encode('unicode_escape').decode() for c in str(value))
        return html.escape(value).replace('\n','<br/>')
    style=ParagraphStyle('TulsheBody',fontName=font_name,fontSize=9,leading=13,spaceAfter=7,splitLongWords=True)
    heading=ParagraphStyle('TulsheHeading',parent=style,fontSize=14,leading=18,spaceBefore=12)
    items=[]
    def add(value,kind=style):
        if cancelled():raise InterruptedError('Document export cancelled')
        # Separate bounded paragraphs avoid one huge unbreakable flowable.
        for chunk in [str(value)[i:i+6000] for i in range(0,len(str(value)),6000)] or ['']:items.append(Paragraph(text(chunk),kind))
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
            if self.page>250:raise ValueError('Research PDF exceeds its page ceiling')
    BoundedDocument(str(path),title=str(report.get('title','Research report'))[:200],author='Tulshe',pageCompression=1).build(items)
    if Path(path).stat().st_size>16*1024*1024:raise ValueError('Research PDF exceeds its byte ceiling')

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
    if fmt=='md':Path(path).write_text(markdown(report),encoding='utf-8');mime='text/markdown'
    elif fmt=='pdf':pdf(report,path,cancelled);mime='application/pdf'
    elif fmt=='html':Path(path).write_text(html_document(report),encoding='utf-8');mime='text/html'
    else:raise ValueError('Unsupported research document format')
    return mime,{'mime_type':mime,'size_bytes':Path(path).stat().st_size,'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'report_export':True,'document_format':fmt,'complete_provenance':True}
