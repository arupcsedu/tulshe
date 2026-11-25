from . import config, routing
from .limits import upload_policy
from services.research.report import FROZEN_RELEASE

def capabilities(plan,workspace_id=None):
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
    from services.workers.text_registry import capability as text_capability
    native_text=text_capability(config.PLANS[plan]["retention_days"])
    native_text.update(cancel_terms=routing.CANCEL_TERMS,partial_terms=routing.NATIVE_TEXT_PARTIAL_TERMS)
    result.append(native_text)
    from services.workers.sglang_text import capability as sglang_capability
    native_sglang=sglang_capability(config.PLANS[plan]['retention_days'])
    native_sglang.update(cancel_terms=routing.CANCEL_TERMS,partial_terms=routing.NATIVE_TEXT_PARTIAL_TERMS)
    result.append(native_sglang)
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
    from services.research.registry import model_capabilities as research_model_capabilities
    for cap in research_model_capabilities(plan,config.PLANS[plan]['retention_days']):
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
    from services.workers.media.native.conditioned_registry import capabilities as conditioned_capabilities
    for cap in conditioned_capabilities(plan,config.PLANS[plan]['retention_days']):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        result.append(cap)
    for cap in trained_capabilities(config.PLANS[plan]['retention_days'],workspace_id):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.PARTIAL_TERMS)
        result.append(cap)
    from ml.private_registry import capabilities as private_capabilities
    for cap in private_capabilities(config.PLANS[plan]['retention_days'],workspace_id):
        cap.setdefault('cancel_terms',routing.CANCEL_TERMS)
        cap.setdefault('partial_terms',routing.NATIVE_TEXT_PARTIAL_TERMS)
        result.append(cap)
    from services.workers.image.registry import capabilities as image_capabilities
    for cap in image_capabilities(plan,config.PLANS[plan]["retention_days"]):
        cap.update(cancel_terms=routing.CANCEL_TERMS,partial_terms=routing.PARTIAL_TERMS)
        result.append(cap)
    from .provider_runtime import capabilities as provider_capabilities
    result.extend(provider_capabilities(plan,config.PLANS[plan]['retention_days']))
    from .fixed_json import decorate
    result=[decorate(cap) for cap in result]
    from .fixed_tools import decorate as decorate_tools
    result=[decorate_tools(cap) for cap in result]
    return {"schema_version":"1.0.0","price_version":config.PRICE_VERSION,"environment_profile":"cpu-dev","capabilities":result,"routing":routing.preview(result),"uploads":upload_policy()}
