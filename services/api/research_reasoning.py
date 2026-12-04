"""Publication binds approved source policy and original encrypted model stage."""
from services.research.engine import ResearchError
from services.research import web_reasoning as protocol

def _validate_publication(quote,result,*,conn,job_id):
    if conn is None:raise ResearchError('REPORT_POLICY','Research publication requires its fenced transaction')
    report=result.get('report')
    protocol.need(isinstance(report,dict),'REPORT_POLICY')
    qualification=report.get('qualification',{})
    # Frozen corpus mechanics can never masquerade as approved live research.
    protocol.need(qualification.get('profile')==protocol.RELEASE and qualification.get('synthetic_corpus')is False
                  and qualification.get('qualified')is False
                  and qualification.get('human_audited')is False and qualification.get('independent_corroboration')is False,'REPORT_POLICY')
    from .research_web import validate_publication as validate_sources
    validate_sources(quote,result) # Original source, expiry, budgets and citation verifier.
    pins=quote.get('research_model_pins');protocol.assert_current(pins)
    protocol.need(isinstance(pins,dict)and pins.get('web_source_pins')==quote.get('research_web_pins'),'PROFILE_CHANGED')
    protocol.need(quote.get('route')==protocol.ROUTE and quote.get('release_id')==protocol.RELEASE
        and all(type(quote['limits'].get(k))is int and quote['limits'][k]==v for k,v in {'max_model_calls':1,'max_model_input_tokens':4000,'max_model_output_tokens':1024}.items()),'REPORT_POLICY')
    return validate_model_binding(quote,result,conn=conn,job_id=job_id)


def validate_model_binding(quote,result,*,conn,job_id,empty_summary='No usable verified excerpts were captured from the approved web profile.',fallback_synthesis='extractive-live'):
    report=result['report'];pins=quote['research_model_pins'];qualification=report['qualification']
    reasoning=report.get('reasoning',{});schema=protocol.schema_for(pins)
    selected_quotes=protocol.uses_source_selection(pins)
    protocol.need(isinstance(reasoning,dict)and reasoning.get('component_pins')==pins
        and reasoning.get('schema_sha256')==protocol.digest(schema)
        and reasoning.get('semantic_verification')=='not_independently_assessed'
        and reasoning.get('citation_check')==protocol.citation_check_for(pins)
        and report['coverage']==('partial'if report['claims']else'none'),'REPORT_POLICY')
    _,allowed,corpus=protocol.stage_input(quote['input']['prompt'],report,pins=pins)
    identity=protocol.request_hash(quote['input']['prompt'],report,pins)
    protocol.need(reasoning.get('request_sha256')==identity and reasoning.get('captured_evidence_sha256')==corpus
        and reasoning.get('evidence_claim_ids')==sorted(allowed),'REPORT_POLICY')
    protocol.need(isinstance(job_id,str)and 1<=len(job_id)<=160,'REPORT_POLICY')
    rows=conn.execute('SELECT stage_id,workspace_id,request_hash,pins,state,result_ciphertext,usage FROM research_stages WHERE job_id=%s AND workspace_id=%s',(job_id,quote['workspace_id'])).fetchall()
    protocol.need(len(rows)<=1,'REPORT_POLICY')
    stages=report.get('model_stages');protocol.need(isinstance(stages,list)and len(stages)<=1,'REPORT_POLICY')
    status=reasoning.get('status')
    base={'version','status','schema_sha256','component_pins','request_sha256','captured_evidence_sha256','evidence_claim_ids','semantic_verification','citation_check'}
    if selected_quotes:
        base.add('source_quotation_bindings')
        protocol.need(reasoning.get('source_quotation_bindings')==protocol.quotation_bindings(quote['input']['prompt'],report),'REPORT_POLICY')
    expected=base|({'value','model_result_sha256'}if status=='completed'else {'error_code'}if status in{'rejected','incomplete'}else set())
    protocol.need(set(reasoning)==expected and reasoning.get('version')==schema['version']
        and report.get('reasoning_budget')=={'max_model_calls':1,**protocol.STAGE_LIMITS},'REPORT_POLICY')
    if status!='completed':
        protocol.need(report['summary']==('\n\n'.join(c['text']for c in report['claims'])or empty_summary)
            and report['plan']['synthesis']==fallback_synthesis,'REPORT_POLICY')
    if status=='not_requested':
        protocol.need(not rows and not stages and not qualification.get('llm_synthesis')and 'value'not in reasoning
            and result.get('usage')=={'input_tokens':0,'output_tokens':0,'total_tokens':0,'authoritative':True,'scope':'all_model_stages','unknown_stages':[]},'REPORT_POLICY')
        return
    protocol.need(len(rows)==len(stages)==1,'REPORT_POLICY');row=rows[0]
    protocol.need(row['stage_id']==protocol.STAGE and row['workspace_id']==quote['workspace_id']
        and row['request_hash']==identity and row['pins']==pins,'REPORT_POLICY')
    if status=='completed':
        protocol.need(row['state']=='completed'and report['plan']['synthesis']==protocol.synthesis_for(pins),'REPORT_POLICY')
        from . import crypto
        context='research-stage:'+quote['workspace_id']+':'+job_id+':'+protocol.STAGE
        parsed=crypto.open_json(row['result_ciphertext'],context=context)
        usage=protocol.verify_completed_binding(quote['input']['prompt'],report,pins,parsed,row['usage'])
        protocol.need(result.get('usage')=={**usage,'scope':'all_model_stages','unknown_stages':[]}
            and qualification.get('llm_synthesis')is True,'REPORT_POLICY')
    else:
        protocol.need(status in{'rejected','incomplete'}and 'value'not in reasoning and qualification.get('llm_synthesis')is False,'REPORT_POLICY')
        protocol.need(report['summary']==('\n\n'.join(c['text']for c in report['claims'])or empty_summary),'REPORT_POLICY')
        if status=='rejected':
            protocol.need(row['state']=='completed'and stages[0].get('stage')==protocol.STAGE
                and stages[0].get('state')in{'rejected','checkpoint_recovered'}
                and reasoning.get('error_code')=='MODEL_REASONING_INVALID','REPORT_POLICY')
            from . import crypto
            parsed=crypto.open_json(row['result_ciphertext'],context='research-stage:'+quote['workspace_id']+':'+job_id+':'+protocol.STAGE)
            usage=protocol._usage(row['usage'])
            protocol.need(parsed=={'ok':False,'error_code':'MODEL_REASONING_INVALID'}and stages[0].get('usage')==usage
                and result.get('usage')=={**usage,'scope':'all_model_stages','unknown_stages':[]},'REPORT_POLICY')
        else:
            protocol.need(row['state']in{'dispatching','completed'}and stages[0].get('stage')==protocol.STAGE
                and stages[0].get('state')in{'uncertain','incomplete'}and 'usage'not in stages[0]
                and stages[0].get('error_code')==reasoning.get('error_code')
                and result.get('usage')=={'input_tokens':0,'output_tokens':0,'total_tokens':0,'authoritative':False,'scope':'completed_model_stages','unknown_stages':[protocol.STAGE]},'REPORT_POLICY')


def validate_publication(quote,result,*,conn,job_id):
    try:return _validate_publication(quote,result,conn=conn,job_id=job_id)
    except ResearchError:raise
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError,UnicodeError):
        raise ResearchError('REPORT_POLICY','The retained model interpretation or encrypted checkpoint is invalid')from None
