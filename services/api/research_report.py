"""Recheck organized research evidence at publication and safety-hold release."""
import json
import re
import hashlib

from services.research.engine import ResearchError,verify_report


def requires_sections(quote):
    from services.research.report import REPORT_RELEASES
    if quote.get('mode') not in {'research_brief','deep_research'}:return False
    route=quote.get('route');expected=REPORT_RELEASES.get(route)
    if expected is None:return False
    if quote.get('release_id')==expected:return True
    field='research_web_pins' if route in {'approved-web-readonly','approved-web-qwen38-research'} else 'research_document_pins' if route=='workspace-documents-readonly' else 'research_model_pins'
    pins=quote.get(field,{})
    return isinstance(pins,dict) and pins.get('pipeline_release_id')==expected


def selected(quote,result):
    report=result.get('report')
    return requires_sections(quote) or quote.get('route')=='approved-web-readonly' or isinstance(report,dict) and ('layout_version' in report or 'sections' in report)


def report_digest(result):
    try:
        report=result['report']
        if not isinstance(report,dict):raise ValueError()
        raw=json.dumps(report,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
        if len(raw)>1048576:raise ValueError()
        return hashlib.sha256(raw).hexdigest()
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError,UnicodeError):
        raise ResearchError('REPORT_POLICY','Bounded retained research evidence is required') from None


def _budget(quote,report):
    limits=quote['limits'];parameters=quote.get('parameters',{});budget=report['budget']
    deep=quote['mode']=='deep_research'
    bounds={
        'searches':('max_searches','searches',60 if deep else 12),
        'pages':('max_pages','pages',20 if deep else 10),
        'tokens':('max_tokens','tokens',32000 if deep else 12000),
    }
    for name,(preferred,legacy,maximum) in bounds.items():
        advertised=limits.get(preferred,limits.get(legacy,maximum))
        requested=parameters.get(preferred,advertised)
        if type(advertised) is not int or type(requested) is not int or not 0<=requested<=advertised<=maximum:
            raise ValueError('Research budget authority is invalid')
        used=budget[name+'_used'];declared=budget[name+'_limit']
        if type(used) is not int or type(declared) is not int or not 0<=used<=declared<=requested:
            raise ValueError('Retained research budget exceeds the accepted quote')
    if len(report['sources'])>budget['pages_used'] or report['sources'] and not budget['searches_used']:
        raise ValueError('Captured sources lack admitted attempts')
    if sum(len(re.findall(r'\S+',source['passage'])) for source in report['sources'])>budget['tokens_used']:
        raise ValueError('Captured evidence exceeds the retained evidence budget')


def validate_publication(quote,result,*,conn=None,job_id=None):
    if not selected(quote,result):return
    if requires_sections(quote):
        from services.research.report import VERSION
        report=result.get('report')
        if not isinstance(report,dict) or report.get('layout_version')!=VERSION or 'sections' not in report:
            raise ResearchError('REPORT_POLICY','The accepted research release requires verified report sections')
    if quote.get('route')=='original-corpus-qwen38-reasoning':
        from .research_frozen_reasoning import validate_publication as validate_original_reasoning
        return validate_original_reasoning(quote,result,conn=conn,job_id=job_id)
    if quote.get('route')=='approved-web-qwen38-research':
        from .research_reasoning import validate_publication as validate_reasoning
        return validate_reasoning(quote,result,conn=conn,job_id=job_id)
    if quote.get('route')=='approved-web-readonly':
        from .research_web import validate_publication as validate_web
        return validate_web(quote,result)
    if quote.get('route')=='workspace-documents-readonly':
        if conn is None:raise ResearchError('REPORT_POLICY','Workspace document publication requires its authorized transaction')
        from .research_documents import validate_publication as validate_documents
        return validate_documents(conn,quote,result.get('report'))
    try:
        report=result.get('report')
        if not isinstance(report,dict) or len(json.dumps(report,ensure_ascii=False,allow_nan=False).encode())>1048576:
            raise ValueError('Bounded organized evidence is required')
        route=quote.get('route')
        if quote.get('mode') not in {'research_brief','deep_research'}:raise ValueError('Research publication requires a research quote')
        _budget(quote,report)
        if route=='wikipedia-qwen38-research':
            from services.research.model import component_pins
            pins=component_pins()
            if pins!=quote.get('research_model_pins') or report.get('component_pins')!=pins:
                raise ResearchError('PROFILE_CHANGED','Accepted research components changed before publication')
            verify_report(report,allowed_hosts={'en.wikipedia.org'},source_relation_policy=pins['source_relation_policy'])
        elif route=='wikipedia-readonly':verify_report(report,allowed_hosts={'en.wikipedia.org'})
        elif route=='fixture-sglang' and quote.get('environment_profile')=='cpu-dev':verify_report(report)
        else:raise ValueError('No organized research verifier exists for this route')
    except ResearchError:raise
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError,UnicodeError):
        raise ResearchError('REPORT_POLICY','The organized report differs from its captured evidence or accepted profile') from None
