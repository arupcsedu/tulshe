"""Inert research documents with complete claims, evidence and provenance."""
import hashlib,html,json
from pathlib import Path
import re

MAX_REPORT_BYTES=1024*1024

def checked(report):
    if not isinstance(report,dict) or len(json.dumps(report,ensure_ascii=False).encode())>MAX_REPORT_BYTES:raise ValueError('Research document exceeds its bounded report size')
    if len(report.get('claims',[]))>200 or len(report.get('sources',[]))>128:raise ValueError('Research document exceeds its bounded evidence count')
    return report

def md_text(value):
    # HTML and Markdown metacharacters are escaped; source URLs remain inert text.
    value=str(value).replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
    return re.sub(r'([\\`*_{}\[\]()#+.!|>~-])',r'\\\1',value)

def markdown(report):
    checked(report)
    sections=['# '+md_text(report.get('title','Research report')),'Coverage: '+md_text(report.get('coverage','unknown'))+'; '+md_text(report.get('completion_reason','unknown')),md_text(report.get('summary',report.get('answer',''))),'## Claims']
    for claim in report.get('claims',[]):sections.append('- '+md_text(claim.get('text',''))+' ['+md_text(', '.join(claim.get('source_ids',[])))+']'+(' (conflicting evidence)' if claim.get('conflict') else ''))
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
    add(report.get('summary',report.get('answer','')))
    add('Claims',heading)
    for claim in report.get('claims',[]):add(str(claim.get('text',''))+' ['+', '.join(claim.get('source_ids',[]))+']'+(' (conflicting evidence)' if claim.get('conflict') else ''))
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

def export(report,fmt,path,cancelled=lambda:False):
    if fmt=='md':Path(path).write_text(markdown(report),encoding='utf-8');mime='text/markdown'
    elif fmt=='pdf':pdf(report,path,cancelled);mime='application/pdf'
    else:raise ValueError('Unsupported research document format')
    return mime,{'mime_type':mime,'size_bytes':Path(path).stat().st_size,'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'report_export':True,'document_format':fmt,'complete_provenance':True}
