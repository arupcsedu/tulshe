from . import config, routing
from .limits import upload_policy
from services.research.report import FROZEN_RELEASE

def workspace_document_capabilities(plan,retention_days):
    from services.research.documents import component_pins,RELEASE,MODEL
    terms='Verified matching excerpts may be delivered and charged within the quoted maximum. No usable verified excerpts means zero charge. Cancellation before publication releases the hold.'
    result=[]
    for ident,mode,label,price,passages in [
        ('research-documents-brief','research_brief','Workspace files · Brief',80,12),
        ('research-documents-deep','deep_research','Workspace files · Deep',350,24),
    ]:
        available=mode!='deep_research' or plan!='free'
        result.append({'id':ident,'name':label,'label':label,'mode':mode,'model_id':MODEL,'route':'workspace-documents-readonly','release_id':RELEASE,
            'price_credits':price,'readiness':'dev_ready','qualified':False,'available':available,
            'unavailable_code':None if available else 'entitlement_required','unavailable_reason':None if available else 'A paid plan is required.',
            'environment_profile':'workspace-documents-local','languages':['und'],'inputs':['text','files'],'outputs':['report'],
            'supports_reference_images':False,'limits':{'max_documents':8,'max_document_bytes':262144,'max_input_bytes':1048576,
                'max_passages':passages,'max_passage_chars':1600,'max_question_bytes':7872,'max_execution_seconds':240 if mode=='deep_research' else 120,'max_output_bytes':1048576},
            'parameters':{},'research_document_pins':component_pins(),'external':False,'paid_only':mode=='deep_research','retention_days':retention_days,
            'provider':None,'provider_details':{},'cancel_terms':routing.CANCEL_TERMS,'partial_terms':terms,
            'data_handling_terms':'Reads only the selected ready UTF-8 .txt files in this workspace. The question and files are not sent to a model, search provider or external service. Deleting or expiring a source revokes the dependent report and exports.',
            'source_scope':'Selected workspace UTF-8 text files only','price_scope':'Existing provisional local research engineering credits; no paid search or model calls.'})
    return result

PUBLIC_TEXT_IDS=frozenset({'text-qwen35-9b','text-qwen38-27b','text-qwen38-27b-64k-bf16'})

def _public_text(ident,retention_days):
    # The full feed and explicit-request path share the exact same constructors.
    if ident=='text-qwen35-9b':
        from services.workers.text_registry import capability
    elif ident=='text-qwen38-27b':
        from services.workers.sglang_text import capability
    else:
        from services.workers.sglang64k_text import capability
    cap=capability(retention_days)
    # Preparation publishes this model revision under the public checkpoint
    # name. Preserve an explicit checkpoint field (e.g. vLLM) when provided.
    if ident=='text-qwen38-27b-64k-bf16'and 'checkpoint_revision'not in cap and isinstance(cap.get('upstream_revision'),str):
        cap['checkpoint_revision']=cap['upstream_revision']
    partial=routing.NATIVE_TEXT_PARTIAL_TERMS
    if ident=='text-qwen38-27b-64k-bf16':partial+=' The separate long-context execution is bounded to ten minutes; queue time is separate.'
    cap.update(cancel_terms=routing.CANCEL_TERMS,partial_terms=partial)
    return cap

def _finish(result):
    from services.workers.gpu_policy import profile_name
    from .fixed_json import decorate
    result=[decorate(cap) for cap in result]
    from .fixed_tools import decorate as decorate_tools
    result=[decorate_tools(cap) for cap in result]
    return {"schema_version":"1.0.0","price_version":config.PRICE_VERSION,"environment_profile":"cpu-dev","deployment_profile":profile_name(),"capabilities":result,"routing":routing.preview(result),"uploads":upload_policy()}

def capabilities(plan,workspace_id=None,*,capability_id=None):
    # Internal quote/admission optimization for exact public text selections.
    # Auto/full listing and dynamic tenant/private capabilities retain full scope.
    if isinstance(capability_id,str) and capability_id in PUBLIC_TEXT_IDS:
        return _finish([_public_text(capability_id,config.PLANS[plan]['retention_days'])])
    specs=[
      ("text-standard","text","Qwen interactive · fixture",20,"fixture-vllm","fixture-text-v1",{"max_input_tokens":8000,"max_output_tokens":2000}),
      ("research-brief","research_brief","Research Brief · frozen corpus",80,"fixture-sglang",FROZEN_RELEASE,{"max_searches":12,"max_pages":10,"max_output_tokens":2500}),
      ("research-deep","deep_research","Deep Research · frozen corpus",350,"fixture-sglang",FROZEN_RELEASE,{"max_searches":60,"max_pages":20,"max_output_tokens":6000}),
      ("song-standard","song","Song · synthetic codec test",50,"native-codec-fixture","fixture-media-v1",{"max_duration_seconds":120}),
      ("speech-standard","speech","Speech · synthetic codec test",60,"native-codec-fixture","fixture-media-v1",{"max_duration_seconds":60}),
      ("effects-standard","effects","Effects · synthetic codec test",50,"native-codec-fixture","fixture-media-v1",{"max_duration_seconds":30}),
      ("video-draft","video","Draft video · synthetic codec test",225,"native-codec-fixture","fixture-media-v1",{"max_duration_seconds":5,"resolution":"720p"}),
      ("video-quality","video","Quality video · synthetic codec test",500,"native-codec-fixture","fixture-media-v1",{"max_duration_seconds":6,"resolution":"1080p"}),
      ("external-video","video","Approved video provider · fixture",124,"fixture-provider-video","fixture-provider-v1",{"max_duration_seconds":5,"paid_only":True}),
      ("external-audio","song","Approved music provider · fixture",21,"fixture-provider-audio","fixture-provider-v1",{"max_duration_seconds":120,"paid_only":True}),
    ]
    result=[]
    for ident,mode,label,price,route,release,limits in specs:
        external=route.startswith("fixture-provider")
        allowed=not(plan=="free" and (mode in {"video","deep_research"} or external))
        controls={}
        if mode=="text":controls["max_output_tokens"]={"type":"integer","minimum":1,"maximum":2000,"default":512,"title":"Maximum output tokens"}
        elif "research" in mode:
            controls={"max_searches":{"type":"integer","minimum":1,"maximum":limits["max_searches"],"default":limits["max_searches"],"title":"Search budget"},"max_pages":{"type":"integer","minimum":1,"maximum":limits["max_pages"],"default":limits["max_pages"],"title":"Page budget"}}
        else:
            controls["duration_seconds"]={"type":"integer","minimum":1,"maximum":limits["max_duration_seconds"],"default":min(3,limits["max_duration_seconds"]),"title":"Duration (seconds)"}
            if mode=="video":
                controls["aspect_ratio"]={"type":"string","enum":["16:9","9:16","1:1"],"default":"16:9","title":"Aspect ratio"}
                if "resolution" in limits:controls["resolution"]={"type":"string","enum":[limits["resolution"]],"default":limits["resolution"],"title":"Resolution"}
        result.append({"id":ident,"label":label,"name":label,"mode":mode,"model_id":ident,"route":route,"release_id":release,"price_credits":price,"readiness":"dev_ready","qualified":False,"available":allowed,"unavailable_reason":None if allowed else "A paid plan is required.","environment_profile":"cpu-dev","languages":["en"],"inputs":["text"],"outputs":["text" if mode=="text" else "report" if "research" in mode else "audio" if mode in {"song","speech","effects"} else "video"],"limits":limits,"parameters":controls,"external":external,"paid_only":external or mode in {"video","deep_research"},"retention_days":config.PLANS[plan]["retention_days"],"provider":"fixture-provider" if external else None,"cancel_terms":routing.CANCEL_TERMS,"partial_terms":routing.PARTIAL_TERMS,"provider_details": {"id":"fixture-provider","name":"Local provider simulator","policy_version":"fixture-consent-v1","region":"us","retention":"No external transfer; local deterministic test only"} if external else {}})
    for ident in ('text-qwen35-9b','text-qwen38-27b','text-qwen38-27b-64k-bf16'):
        result.append(_public_text(ident,config.PLANS[plan]['retention_days']))
    from services.workers.text_registry import dedicated_capabilities
    for cap in dedicated_capabilities(config.PLANS[plan]['retention_days'],workspace_id):
        cap.update(cancel_terms=routing.CANCEL_TERMS,partial_terms=routing.NATIVE_TEXT_PARTIAL_TERMS)
        result.append(cap)
    from services.research.registry import capabilities as research_capabilities
    for cap in research_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.update(cancel_terms=routing.CANCEL_TERMS,partial_terms=routing.PARTIAL_TERMS)
        result.append(cap)
    from services.research.web import capabilities as web_research_capabilities
    for cap in web_research_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.PARTIAL_TERMS)
        result.append(cap)
    from services.research.web_reasoning import capabilities as reasoned_web_capabilities
    for cap in reasoned_web_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        result.append(cap)
    from services.research.frozen_reasoning import capabilities as original_reasoning_capabilities
    for cap in original_reasoning_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        result.append(cap)
    from services.research.registry import model_capabilities as research_model_capabilities
    for cap in research_model_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.PARTIAL_TERMS)
        result.append(cap)
    from .maya import capabilities as maya_capabilities
    for cap in maya_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.PARTIAL_TERMS)
        result.append(cap)
    from services.workers.media.native.registry import capabilities as native_media_capabilities
    for cap in native_media_capabilities(config.PLANS[plan]['retention_days'],plan=plan):
        cap.update(cancel_terms=routing.CANCEL_TERMS,partial_terms=routing.PARTIAL_TERMS)
        result.append(cap)
    from services.workers.media.native.music120 import capabilities as music120_capabilities
    for cap in music120_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.PARTIAL_TERMS)
        result.append(cap)
    from services.workers.media.native.video720 import capabilities as video720_capabilities
    for cap in video720_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.PARTIAL_TERMS)
        result.append(cap)
    from ml.pretrained_registry import capabilities as trained_capabilities
    from services.workers.media.native.video_hd import capabilities as video_hd_capabilities
    for cap in video_hd_capabilities(plan,config.PLANS[plan]['retention_days']):
        # The plain-text 720p profile can satisfy the ordinary Videos task.
        # Keep the larger 1080p and reference-conditioned profiles explicit.
        if cap['id']=='video-kandinsky-native720':cap['auto_eligible']=True
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.PARTIAL_TERMS)
        result.append(cap)
    from services.workers.media.native.conditioned_registry import capabilities as conditioned_capabilities
    for cap in conditioned_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        result.append(cap)
    from services.workers.media.native.story_video_spec import capabilities as story_capabilities
    story=story_capabilities(plan,config.PLANS[plan]['retention_days'])
    result.extend(story)
    for cap in trained_capabilities(config.PLANS[plan]['retention_days'],workspace_id):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.PARTIAL_TERMS)
        result.append(cap)
    from ml.private_registry import capabilities as private_capabilities
    for cap in private_capabilities(config.PLANS[plan]['retention_days'],workspace_id):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.NATIVE_TEXT_PARTIAL_TERMS)
        result.append(cap)
    from .native_private import capabilities as native_private_capabilities
    for cap in native_private_capabilities(config.PLANS[plan]['retention_days'],workspace_id):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms','Only a complete validated result is charged. Cancelled or withdrawn private inference releases the full hold.')
        result.append(cap)
    from services.workers.image.registry import capabilities as image_capabilities
    for cap in image_capabilities(plan,config.PLANS[plan]["retention_days"]):
        cap.update(cancel_terms=routing.CANCEL_TERMS,partial_terms=routing.PARTIAL_TERMS)
        result.append(cap)
    from services.workers.image.pair_catalog import capability as pair_image_capability
    pair_image=pair_image_capability(config.PLANS[plan]['retention_days'])
    pair_image.setdefault('cancel_terms',routing.CANCEL_TERMS)
    result.append(pair_image)
    from .provider_runtime import capabilities as provider_capabilities
    result.extend(provider_capabilities(plan,config.PLANS[plan]['retention_days']))
    from .external_text import capabilities as external_text_capabilities
    result.extend(external_text_capabilities(plan,config.PLANS[plan]['retention_days']))
    result.extend(workspace_document_capabilities(plan,config.PLANS[plan]['retention_days']))
    # Keep old exact releases addressable for accepted jobs and input history.
    # Only the full composer feed hides them once a new authority is configured.
    if capability_id is None and any(cap.get('runtime_image_digest') for cap in story):
        result=[cap for cap in result if cap.get('mode')!='video' or cap.get('id') in {item['id'] for item in story}]
    return _finish(result)
