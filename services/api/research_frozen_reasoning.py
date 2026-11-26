"""Publication authority only for exact original synthetic corpus + native stage."""
from services.research.engine import ResearchError
from services.research import frozen_reasoning as source
from services.research import web_reasoning as core


def validate_publication(quote,result,*,conn,job_id):
 try:
  core.need(conn is not None,'REPORT_POLICY');report=result['report'];q=report['qualification']
  core.need(q.get('profile')==source.RELEASE and q.get('synthetic_corpus')is True and q.get('live_search')is False
   and q.get('qualified')is False and q.get('human_audited')is False and q.get('independent_corroboration')is False,'REPORT_POLICY')
  core.need(quote.get('route')==source.ROUTE and quote.get('release_id')==source.RELEASE
   and quote.get('environment_profile')=='research-original-staging'and quote.get('mode')=='research_brief'
   and quote.get('max_credits')==20 and quote.get('parameters')=={} and quote.get('limits')==source.LIMITS,'REPORT_POLICY')
  pins=quote['research_model_pins'];source.assert_current(pins)
  core.need(report.get('component_pins')==pins,'REPORT_POLICY');source.verify_sources(report)
  from .research_report import _budget
  _budget(quote,report)
  from .research_reasoning import validate_model_binding
  return validate_model_binding(quote,result,conn=conn,job_id=job_id,empty_summary='No verified findings were available in the approved corpus.',fallback_synthesis='extractive-fixture')
 except ResearchError:raise
 except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError,UnicodeError):
  raise ResearchError('REPORT_POLICY','The retained original-corpus evidence or encrypted model checkpoint is invalid')from None
