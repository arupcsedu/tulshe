"""Recheck accepted web-source authority at canonical publication, including holds."""
from datetime import datetime, timedelta, timezone
import json
import re

from services.research.engine import ResearchError, verify_report
from services.research.web import component_pins, load_profile


def validate_publication(quote, result):
    try:
        return _validate_publication(quote,result)
    except ResearchError as error:
        if error.code in {'PROFILE_CHANGED','SOURCE_POLICY'}:raise
        raise ResearchError('REPORT_POLICY','The retained research report does not satisfy its accepted source policy') from None
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError,RecursionError):
        raise ResearchError('REPORT_POLICY','The retained research report is malformed') from None


def _validate_publication(quote,result):
    pins = quote.get("research_web_pins")
    if not isinstance(pins, dict):
        raise ResearchError("PROFILE_CHANGED", "Accepted research source pins are required")
    profile = load_profile(expected_sha256=pins.get("profile_sha256"))
    if component_pins(profile) != pins:
        raise ResearchError("PROFILE_CHANGED", "Accepted research components changed before publication")
    report = result.get("report")
    if not isinstance(report, dict) or report.get("component_pins") != pins:
        raise ResearchError("REPORT_POLICY", "The report must retain the accepted source authority")
    if not isinstance(report.get('sources'),list) or not isinstance(report.get('claims'),list) or not isinstance(report.get('budget'),dict):
        raise ResearchError('REPORT_POLICY','The retained research report requires bounded evidence and attempt metadata')
    if len(json.dumps(report,sort_keys=True,ensure_ascii=False).encode())>min(120000,quote['limits'].get('max_report_bytes',120000)):
        raise ResearchError("REPORT_POLICY", "The report exceeds the admitted publication envelope")
    verify_report(report, allowed_hosts=profile.hosts, source_relation_policy=pins["source_relation_policy"])
    limits=quote['limits'];params=quote.get('parameters',{});budget=report['budget']
    ceilings={'searches':min(limits.get('max_searches',0),params.get('max_searches',limits.get('max_searches',0))),
              'pages':min(limits.get('max_pages',0),params.get('max_pages',limits.get('max_pages',0))),
              'evidence_units':limits.get('max_evidence_units',0)}
    for name,ceiling in ceilings.items():
        used=budget.get(name+'_used');declared=budget.get(name+'_limit')
        if type(ceiling) is not int or ceiling<0 or type(used) is not int or type(declared) is not int or not 0<=used<=declared<=ceiling:
            raise ResearchError('REPORT_POLICY','The report exceeds its accepted attempt or evidence budget')
    if len(report['sources'])>budget['pages_used'] or (report['sources'] and budget['searches_used']==0):
        raise ResearchError('REPORT_POLICY','Captured evidence has no admitted search/page attempt')
    captured_units=sum(len(re.findall(r'\S+',source['passage'])) for source in report['sources'])
    if captured_units>budget['evidence_units_used']:
        raise ResearchError('REPORT_POLICY','Captured evidence exceeds its admitted evidence units')
    for source in report["sources"]:
        approved = profile.source_for(source["url"]).policy
        if (source.get("license") != approved.license or len(source["passage"]) > approved.max_capture_chars
                or type(source.get('retention_days')) is not int or source['retention_days']!=approved.retention_days):
            raise ResearchError("REPORT_POLICY", "Captured evidence exceeds its approved source policy")
        try:
            retrieved = datetime.fromisoformat(source["retrieved_at"])
            expiry = datetime.fromisoformat(source["expires_at"])
            current=datetime.now(timezone.utc)
            if retrieved.tzinfo is None or expiry.tzinfo is None or retrieved>current or expiry <= current:
                raise ValueError()
            if expiry > retrieved + timedelta(days=approved.retention_days):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise ResearchError("REPORT_POLICY", "Captured evidence has no valid bounded retention") from None
