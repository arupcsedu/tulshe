"""Versioned business vectors shared by the three actual generated-model lanes.

Base snapshots remain the F0 public fixtures. Additional cases are intentional
boundary/compatibility examples, not randomly generated schema instances.
"""
from copy import deepcopy
import hashlib
import json

VERSION = "contract-vectors-v1"
SAFE_INTEGER = 9007199254740991


def build_vectors(fixtures):
    snapshots = []

    def add(ident, schema, value, **extra):
        snapshots.append(dict(id=ident, schema=schema, value=deepcopy(value), **extra))

    for name, (schema, value) in fixtures.items():
        if schema:
            add("canonical-" + name, schema, value)
    job = deepcopy(fixtures["job"][1])
    quote = deepcopy(fixtures["quote"][1])
    asset = deepcopy(fixtures["asset"][1])
    credits = deepcopy(fixtures["credits"][1])
    project = deepcopy(fixtures["project"][1])
    pair_refs = [{"asset_id": "asset_pair_"+str(i), "workspace_id": quote["workspace_id"],
        "project_id": quote["project_id"], "sha256": str(i)*64, "mime_type": "image/png",
        "size_bytes": 1024+i, "width": 256, "height": 256,
        "expires_at": "2026-11-15T20:00:00.123456+00:00"} for i in (1,2)]
    pair_quote = dict(quote, capability_id="image-flux-klein-pair-edit", mode="image",
        model_id="black-forest-labs/FLUX.2-klein-4B", route="native-diffusers-pair-image",
        release_id="flux2-klein-e7b7dc27-d037-pair-reference-v1",
        input={"prompt":"Combine two original geometric fixtures.","asset_ids":[r["asset_id"] for r in pair_refs]},
        parameters={"width":512,"height":512,"num_inference_steps":4,"seed":42},
        conditioning_refs={"references":pair_refs})
    add("quote-pair-image-ordered", "Quote", pair_quote)
    reversed_quote=deepcopy(pair_quote)
    reversed_quote["input"]["asset_ids"].reverse()
    reversed_quote["conditioning_refs"]["references"].reverse()
    add("quote-pair-image-reversed-order", "Quote", reversed_quote)
    add("quote-single-reference-legacy", "Quote", dict(quote, conditioning_refs={"reference":pair_refs[0]}))
    for state in ["queued", "processing", "validating", "completed", "partial", "failed", "cancelled"]:
        value = dict(job, state=state, charge_state="reserved", charged_credits=0,
                     released_credits=0, output_text="", result=None, error=None)
        if state in ["completed", "partial"]:
            value.update(charge_state="settled", charged_credits=7, released_credits=13,
                         output_text="বাংলা • Café • 🎵", result={"text": "বাংলা • Café • 🎵", "assets": []})
        if state in ["failed", "cancelled"]:
            value.update(charge_state="released", released_credits=20)
        if state == "failed":
            value["error"] = {"code": "worker_failed", "message": "Synthetic decoder failure."}
        add("job-" + state, "Job", value)
    add("provider-acceptance-unknown", "Job", dict(job, state="processing", route="fixture-mcp",
        charge_state="reserved", charged_credits=0, released_credits=0, reconciling=True,
        output_text="", result=None))
    add("job-native-forward-progress", "Job", dict(job, state="processing",
        progress={"phase":"denoising","completed_units":16,"total_units":80}))
    add("job-input-lineage", "Job", dict(job,parent_job_id="job_parent_fixture"))
    add("quote-input-lineage", "Quote", dict(quote,parent_job_id="job_parent_fixture"))
    add('quote-shorter-retention','Quote',dict(quote,retention_days=1))
    legacy_quote=deepcopy(quote);legacy_quote.pop('retention_days',None)
    add('quote-legacy-retention-absent','Quote',legacy_quote)
    export_quote=deepcopy(quote)
    export_quote.update(capability_id='export-pdf',mode='export',model_id='report-document-v1',
        route='editor-export',release_id='editor-export-v1',max_credits=5,
        input={'prompt':'Export project','asset_ids':[],'report_job_id':job['id'],'timeline_revision':1},
        parameters={},limits={'max_duration_seconds':180,'max_clips':16,'max_output_bytes':134217728},
        routing={'version':'editor-v1','selection':'explicit','mode_group':'export','task_type':'export',
            'difficulty':'standard','capability_id':'export-pdf','reason':'Immutable project export snapshot','limitation':None},
        export_source_expires_at='2026-11-15T20:00:00.123456+00:00')
    add('quote-export-source-expiry','Quote',export_quote)
    legacy_export=deepcopy(export_quote);legacy_export.pop('export_source_expires_at')
    add('quote-export-source-expiry-legacy-absent','Quote',legacy_export)
    legacy_clip={'asset_id':'asset_framing_fixture','duration_ms':1000}
    add('timeline-framing-legacy-absent','TimelineClip',legacy_clip)
    for name,x,y in [('near',0,0),('center',500,500),('far',1000,1000)]:
        add('timeline-framing-'+name,'TimelineClip',dict(legacy_clip,framing={'x':x,'y':y}))
    add("quote-private-workspace", "Quote", dict(quote,workspace_id="workspace_creator",
        workspace_namespace="workspace_creator",capability_id="text-private-smollm",
        model_id="HuggingFaceTB/SmolLM2-135M",route="trained-private-smollm-cpu",
        release_id="private-release-"+"a"*24,retention_days=1,
        environment_profile="cpu-private-pretrained-staging",checkpoint_digest="a"*64,
        runtime_image_digest="sha256:"+"b"*64))
    private_parameters={"workspace_id":"workspace_creator","source_release_id":"pretrained-release-"+"b"*16}
    add("private-staff-create", "AdminActionCreate", {"kind":"private.verify_fixture","parameters":private_parameters})
    add("private-staff-completed", "AdminActionDTO", {"id":"admin_"+"a"*32,"kind":"private.verify_fixture",
        "parameters":private_parameters,"state":"completed","cancellable":False,"cancel_requested":False,
        "result":{"release_id":"private-release-"+"a"*24,"workspace_namespace":"workspace_creator",
                  "checkpoint_digest":"a"*64,"actual_cpu_output":True,"private_training_performed":False},
        "error_code":None,"created_at":"2026-11-14T20:00:00Z","updated_at":"2026-11-14T20:00:00Z"})
    add("quote-native-two-minute-music", "Quote", dict(quote,capability_id="song-acestep15-120",
        mode="song",model_id="ACE-Step/Ace-Step1.5",route="native-acestep-music-120",
        release_id="acestep15-turbo-19671f40-native-120-v1",max_credits=100,
        funding_source="allowance",environment_profile="gpu-staging",adapter_digest="c"*64,
        parameters={"duration_seconds":120,"inference_steps":8,"seed":42,"bpm":120,"language":"en"},
        limits={"max_duration_seconds":120,"max_execution_seconds":600,"max_output_bytes":23040044},
        checkpoint_digest="70e07c353fbbfe2bc5b62743c8cee48a11c530d55765e52d746dbf9dba17c106",
        runtime_image_digest="sha256:"+"d"*64))
    from services.workers.media.native import video720
    video_limits=video720.capabilities('creator',30,health={},include_disabled=True)[0]['limits']
    add("quote-native-upscaled720-video", "Quote", dict(quote,capability_id=video720.CAPABILITY,
        mode="video",model_id=video720.MODEL,route=video720.ROUTE,release_id=video720.RELEASE,
        max_credits=225,funding_source="allowance",environment_profile="gpu-staging",
        adapter_digest="c"*64,parameters=video720.settings('Synthetic contract fixture'),
        limits=video_limits,checkpoint_digest=video720.CHECKPOINT,runtime_image_digest="sha256:"+"d"*64))
    web_pins = {"pipeline_release_id":"approved-web-extractive-v1", "pipeline_digest":"a"*64,
        "profile_id":"synthetic-codec-profile", "profile_sha256":"b"*64,
        "verifier":"exact-source-substring-sha256-v1", "source_relation_policy":"explicit-source-facts-v1"}
    add("quote-approved-web-source-pins", "Quote", dict(quote,capability_id="research-web-brief",
        mode="research_brief",model_id="approved-web-extractive",route="approved-web-readonly",
        release_id="synthetic-web-contract-v1",research_web_pins=web_pins,
        data_handling_terms="Synthetic contract codec fixture only; no network requests or source-policy approval."))
    from services.research.report import WEB_RELEASE
    add("quote-approved-web-sections-pins", "Quote", dict(quote,capability_id="research-web-brief",
        mode="research_brief",model_id="approved-web-extractive",route="approved-web-readonly",
        release_id="approved-web-synthetic-profile-"+"a"*12,
        research_web_pins={**web_pins,"pipeline_release_id":WEB_RELEASE},
        data_handling_terms="Synthetic current pipeline codec fixture only; no network requests or source-policy approval."))
    add("quote-provider-policy-pins", "Quote", dict(quote,provider_profile_id="synthetic-contract-profile",provider_profile_digest="b"*64,provider_details={"id":"fixture-provider","region":"us","policy_version":"fixture-consent-v1","retention_policy":"No external transfer; contract codec fixture only.","currency":"USD","max_spend_minor":65}))
    for state in ["uploading", "scanning", "ready", "rejected", "deleted", "expired"]:
        add("asset-" + state, "Asset", dict(asset, state=state))
    for tier in ["free", "creator", "pro", "team", "enterprise"]:
        add("tier-" + tier, "Workspace", dict(fixtures["session"][1]["workspaces"][0], plan=tier))
    for role in ["owner", "admin", "editor", "viewer", "billing_manager"]:
        add("role-" + role, "Workspace", dict(fixtures["session"][1]["workspaces"][0], role=role))
    add("money-safe-integer", "Credits", dict(credits, available_credits=SAFE_INTEGER,
        allowance_credits=SAFE_INTEGER - 1000, paid_credits=1000, lots=[], transactions=[{
            "id": "journal_reversal", "kind": "reversal", "credits": -1000,
            "job_id": None, "created_at": "2026-11-14T20:00:00Z", "reference": "fixture"}]))
    add("required-nullable-lot", "CreditLot", credits["lots"][1])
    for funding in ["allowance", "paid", "mixed"]:
        add("quote-funding-" + funding, "Quote", dict(quote, funding_source=funding))
    for status, code in [(400,"invalid_request"),(401,"unauthorized"),(402,"insufficient_credits"),
        (403,"forbidden"),(404,"not_found"),(409,"idempotency_conflict"),(409,"stale_quote"),
        (410,"replay_gap"),(413,"asset_too_large"),(422,"incompatible_input"),
        (429,"overloaded"),(503,"route_unavailable"),(503,"capacity_unavailable")]:
        error = {"error": {"code": code, "message": "Synthetic " + code.replace("_", " ") + ".",
                           "details": {"workspace_id": "workspace_alpha", "http_status": status}}}
        if status in [429,503]: error["error"]["retry_after"] = 3
        if code == "overloaded":
            error["error"].update(retry_after=2, details={"pool_id":"gpu-text","constraint":"admitted_jobs","retry_after_seconds":2})
        add("error-" + code, "ErrorResponse", error, http_status=status)
    for item in fixtures["events"][1]:
        add("event-" + str(item["sequence"]), "JobEvent", item)
    event = dict(fixtures["events"][1][0])
    for n, ty, data in [(6,"progress",{"percent":50}), (7,"usage",{"output_tokens":SAFE_INTEGER}),
                       (8,"error",{"code":"synthetic"}), (9,"snapshot",{"state":"completed"}),
                       (10,"terminal",{"state":"completed","charged_credits":20})]:
        add("event-" + ty, "JobEvent", dict(event,id="job_fixture:"+str(n),sequence=n,type=ty,data=data))
    add("future-event", "JobEvent", dict(event,id="job_fixture:11",sequence=11,
        type="future_diagnostic",data={"state":"failed","diagnostic":"ignore me"}), future_enum=True)
    add("event-native-forward-progress", "JobEvent", dict(event,id="job_fixture:12",sequence=12,
        type="progress",data={"progress":{"phase":"encoding","completed_units":80,"total_units":80}}))
    add("paged-projects", "ProjectList", {"items": [project], "next_cursor": "opaque:page:2"})
    add("last-project-page", "ProjectList", {"items": [], "next_cursor": None})
    add("ready-image", "ArtifactManifest", {"schema_version":"1.0.0","asset_id":asset["id"],
        "workspace_id":asset["workspace_id"],"project_id":asset["project_id"],"job_id":job["id"],
        "mime_type":"image/png","sha256":"a"*64,"size_bytes":1024,"width":512,"height":512,
        "release_id":"fixture-image-v1","environment_profile":"cpu-dev","synthetic":True})
    add("source-null-dates", "Source", dict(fixtures["report"][1]["sources"][0],
        published_at=None, modified_at=None))
    section_report=deepcopy(fixtures["report"][1])
    section_report['budget'].update(tokens_used=len(section_report['sources'][0]['passage'].split()),tokens_limit=12000)
    claim_ids=[claim['id'] for claim in section_report['claims']]
    section_report.update(layout_version="verified-evidence-sections-v1",sections=[
        {"id":"section_executive_summary","kind":"executive_summary","title":"Executive findings","claim_ids":claim_ids[:3],"relation_ids":[],"notes":[]},
        {"id":"section_findings","kind":"findings","title":"Findings","claim_ids":claim_ids,"relation_ids":[],"notes":[]},
        {"id":"section_limitations","kind":"limitations","title":"Limitations and open questions","claim_ids":[],"relation_ids":[],"notes":section_report['unresolved_questions']},
    ])
    add("structured-research-report","ResearchReport",section_report)
    add("job-structured-research-report","Job",dict(job,mode="research_brief",result={"report":section_report,"assets":[]}))
    document_fixture=fixtures['workspace-documents'][1]
    document_source=deepcopy(document_fixture['source']);document_id=document_source['asset_id']
    document_report=deepcopy(section_report)
    document_report.update(title='Original synthetic workspace research',summary=document_source['passage'],
        claims=[{'id':'claim_fixture_1','text':document_source['passage'],'source_ids':[document_source['id']],'supported':True,'conflict':False}],
        sources=[document_source],component_pins=document_fixture['pins'],evidence_relations=[],
        budget={'kind':'workspace_text','documents_used':1,'documents_limit':8,'input_bytes_used':document_fixture['snapshot']['size_bytes'],'input_bytes_limit':1048576,
            'captured_passages_used':1,'captured_passages_limit':12,'captured_chars_used':len(document_source['passage']),'captured_chars_limit':19200},
        qualification={'profile':'synthetic-contract-codec-only','synthetic_corpus':True,'live_search':False,'llm_synthesis':False})
    add('workspace-document-source','Source',document_source)
    add('workspace-document-report','ResearchReport',document_report)
    document_cap=next(cap for cap in fixtures['capabilities'][1]['capabilities'] if cap['id']=='research-documents-brief')
    document_quote=dict(quote,capability_id=document_cap['id'],mode='research_brief',model_id=document_fixture['model_id'],
        route=document_cap['route'],release_id=document_fixture['release_id'],environment_profile=document_cap['environment_profile'],
        limits=document_cap['limits'],max_credits=80,parameters={},input={'prompt':'When did the Sample Observatory open?','asset_ids':[document_id]},
        research_document_pins=document_fixture['pins'],document_sources=[document_fixture['snapshot']],
        document_source_expires_at=document_source['expires_at'],retention_days=30,
        data_handling_terms=document_cap['data_handling_terms'],partial_terms=document_cap['partial_terms'],cancel_terms=document_cap['cancel_terms'])
    document_quote['routing']={**quote['routing'],'mode_group':'research','task_type':'research','capability_id':document_cap['id'],
        'reason':'Using selected workspace text files.','limitation':'Synthetic contract codec example; no actual file upload.'}
    add('workspace-document-quote','Quote',document_quote)
    add('workspace-document-job','Job',dict(job,capability_id=document_cap['id'],mode='research_brief',route=document_cap['route'],state='partial',
        model_id=document_fixture['model_id'],release_id=document_fixture['release_id'],max_credits=80,charged_credits=80,
        document_source_expires_at=document_source['expires_at'],result={'report':document_report,'assets':[]}))
    add("project-branch", "ProjectBranch", dict(project, parent_project_id="project_origin",
        parent_revision=3, asset_mapping={"asset_origin":"asset_copy"}))
    add("export-pdf", "ExportQuoteRequest", {"format":"pdf","report_job_id":job["id"]})
    # New fields are recursively tolerated by all current models and the frozen
    # initial F0 consumer. They must never change the old declared values.
    for name in ["project", "quote", "job", "credits", "report", "capabilities", "session", "asset", "upload"]:
        schema, base = fixtures[name]
        value = deepcopy(base)
        value["future_server_field"] = {"version":2,"value":["বাংলা",None,False,SAFE_INTEGER]}
        if name == "credits": value["lots"][0]["future_lot_field"] = True
        if name == "report": value["sources"][0]["future_source_field"] = "opaque"
        add("additive-" + name, schema, value, additive=True)
    relation_report = deepcopy(fixtures["report"][1])
    facts = []
    relation_report["sources"] = []
    for index,year in enumerate([2020,2021],1):
        text = f"Synthetic Observatory was opened in {year}."
        digest = hashlib.sha256(text.encode()).hexdigest()
        source = dict(fixtures["report"][1]["sources"][0], id=f"source_relation_{index}", passage=text, digest=digest, conflict=True)
        relation_report["sources"].append(source)
        facts.append({"source_id":source["id"],"source_digest":digest,"quote":text,"entity":"synthetic observatory","attribute":"opened","unit":"year","as_of":None,"value":str(year)})
    relation_report["claims"] = [{"id":"claim_relation","text":facts[0]["quote"],"source_ids":[facts[0]["source_id"]],"supported":True,"conflict":True}]
    relation_report["evidence_relations"] = [{"id":"relation_fixture","kind":"possible_conflict","method":"explicit-source-facts-v1","entity":"synthetic observatory","attribute":"opened","unit":"year","as_of":None,"evidence":facts,"independent":False,"status":"unresolved"}]
    add("additive-report-evidence-relations", "ResearchReport", relation_report, additive=True)
    gpu_snapshot = {
        "schema_version":"1.0.0","observed_at":job["created_at"],"profile":"two-a100",
        "allowed_devices":[0,4],"maximum_a100_devices":2,"runtime_mode":"exclusive-cold-profiles",
        "controller_state":"observed","reason_code":None,
        "devices":[
            {"device":0,"cold_profiles":["text","research","image"],"running_profiles":[],
             "maintenance":False,"fault":False,"foreign_allocation_count":1,"blocked_reasons":["foreign_allocation"]},
            {"device":4,"cold_profiles":["speech","music","music120","video","video720","effects","conditioned-image","conditioned-audio","wan"],
             "running_profiles":[],"maintenance":False,"fault":False,"foreign_allocation_count":1,"blocked_reasons":["foreign_allocation"]},
        ],"model_health_checked":False,"live_model_qualification":False,
    }
    add("gpu-deployment-observed", "GPUDeploymentSnapshot", gpu_snapshot)
    unavailable = deepcopy(gpu_snapshot)
    unavailable.update(controller_state="unavailable",reason_code="observation_failed")
    for device in unavailable["devices"]:
        device.update(running_profiles=None,maintenance=None,fault=None,foreign_allocation_count=None,blocked_reasons=["observation_failed"])
    add("gpu-deployment-unavailable", "GPUDeploymentSnapshot", unavailable)
    add("gpu-staff-create", "AdminActionCreate", {"kind":"operations.gpu_snapshot","parameters":{}})
    gpu_action = {"id":"admin_"+"c"*32,"kind":"operations.gpu_snapshot","parameters":{},"state":"completed",
        "cancellable":False,"cancel_requested":False,"result":gpu_snapshot,"error_code":None,
        "created_at":job["created_at"],"updated_at":job["created_at"]}
    add("gpu-staff-completed", "AdminActionDTO", gpu_action)
    add("gpu-deployment-overview", "GPUDeploymentOverview", {"latest_action":gpu_action,"snapshot":gpu_snapshot})
    # Synthetic control-plane accounting examples, never hardware measurements
    # or authentic billing rates. Decimal USD must survive portable codecs.
    lease = {"id":"execution_fixture","job_id":job["id"],"workspace_id":job["workspace_id"],
        "claim_ordinal":1,"job_state":"completed","route":"native-sglang-text",
        "capability_id":"text-qwen38-27b","model_id":"synthetic-model","release_id":"synthetic-release",
        "pins_sha256":"a"*64,"task_queue":"research","pool_id":"gpu-research",
        "gpu_policy_profile":"two-a100","physical_device":0,"placement_status":"known",
        "claimed_at":"2026-11-14T20:00:00Z","last_confirmed_at":"2026-11-14T20:00:00Z",
        "last_expires_at":"2026-11-14T20:02:00Z","closed_at":"2026-11-14T20:00:30Z",
        "effective_end_at":"2026-11-14T20:00:30Z","close_reason":"completed","clock_anomaly":False,
        "interval_start":"2026-11-14T20:00:00Z","interval_end":"2026-11-14T20:00:30Z",
        "allocation_seconds":30,"rate_status":"configured","rate_profile_id":"synthetic-only",
        "rate_profile_version":"fixture-v1","rate_profile_sha256":"b"*64,"rate_currency":"USD","hourly_usd":"3.000000"}
    lease_summary = {"coverage":"recorded_leases_only","lease_count":1,"open_lease_count":0,
        "closed_lease_count":1,"failed_lease_count":0,"cancelled_lease_count":0,"cpu_lease_count":0,
        "unknown_placement_lease_count":0,"anomalous_lease_count":0,"missing_history_job_count":0,
        "recorded_job_count":1,"completed_job_count":1,"partial_job_count":0,"failed_job_count":0,
        "cancelled_job_count":0,"active_job_count":0,"held_job_count":0,"never_dispatched_job_count":0,
        "expired_lease_count":0,"allocation_seconds":30,"estimated_usd":"0.025",
        "estimated_usd_per_completed_job":"0.025","estimate_status":"available",
        "native_kernel_seconds":None,"actual_fiat_usd":None,
        "devices":[{"physical_device":0,"allocation_seconds":30,"estimated_usd":"0.025","rate_status":"configured"}]}
    lease_descriptor = {"report_version":1,"snapshot_id":"c"*64,"as_of":"2026-11-14T20:01:00Z",
        "window_start":"2026-11-13T20:01:00Z","expires_at":"2026-11-15T20:01:00Z",
        "scope":{"lookback_hours":24,"workspace_id":None,"pool_id":None},
        "row_count":1,"summary":lease_summary,"expired":False}
    lease_export = {**lease_descriptor,"schema_version":"1.0.0","action_id":"admin_"+"d"*32,"items":[lease]}
    add("execution-lease-declared-rate", "ExecutionLeaseRecord", lease)
    add("execution-lease-summary", "ExecutionReportSummary", lease_summary)
    add("execution-report-descriptor", "ExecutionReportDescriptor", lease_descriptor)
    add("execution-report-first-page", "ExecutionReportPage", {**lease_export,"next_cursor":"opaque-snapshot-cursor"})
    add("execution-report-export", "ExecutionReportExport", lease_export)
    cpu_lease = {**lease,"id":"execution_cpu_fixture","route":"fixture-vllm","pool_id":"cpu-interactive",
        "task_queue":"interactive","model_id":None,"release_id":None,"physical_device":None,
        "placement_status":"cpu","rate_status":"not_applicable","rate_profile_id":None,
        "rate_profile_version":None,"rate_profile_sha256":None,"rate_currency":None,"hourly_usd":None}
    add("execution-lease-cpu-unknown-cost", "ExecutionLeaseRecord", cpu_lease)
    add("execution-staff-create", "AdminActionCreate", {"kind":"operations.execution_report","parameters":{"lookback_hours":24}})
    add("execution-staff-compact-result", "AdminActionDTO", {**gpu_action,"kind":"operations.execution_report","result":lease_descriptor})
    # Synthetic wire examples exercise codecs, never tokenizer/model authority.
    json_profile={"version":1,"synthetic":True,"preset_id":"answer-json-v1",
        "schema_sha256":"3d2d881ceee329e1ebde091027eb7aecd874f2446b5fc7e3bc822d21377d15cc",
        "parser_id":"fixed-json-fixture-v1","parser_profile_id":"synthetic_answer_json_v1",
        "parser_profile_sha256":"a"*64,"runtime_settings_sha256":"b"*64,
        "tokenizer_protocol":"fixed-json-fixture-v1","tokenizer_policy_sha256":"c"*64,
        "tokenizer_evidence_sha256":"d"*64,"engine":"fixture-vllm","model_id":"text-standard",
        "release_id":"fixture-text-v1","checkpoint_digest":"e"*64,"tokenizer_digest":"f"*64,
        "template_digest":"1"*64,"image_digest":"sha256:"+"2"*64,"upstream_revision":"3"*40}
    json_value={"answer":"বাংলা · Café · 🎵 · literal <script>text</script>"}
    json_text=json.dumps(json_value,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    json_cancel_terms="Cancellation before a complete validated JSON result releases the hold; incomplete JSON is never delivered."
    json_partial_terms="Only a complete validated JSON object is delivered and charged within the quoted maximum. Malformed, truncated or incomplete JSON is not a usable partial result."
    add("fixed-json-value", "FixedJSONValue", json_value)
    add("fixed-json-profile", "FixedJSONOutputProfile", json_profile)
    add("job-fixed-json", "Job", dict(job,capability_id="text-standard",mode="text",
        model_id="text-standard",route="fixture-vllm",release_id="fixture-text-v1",
        state="completed",charge_state="settled",charged_credits=20,released_credits=0,
        output_text=json_text,output_profile=json_profile,
        result={"text":json_text,"structured_output":{"value":json_value,"output_profile":json_profile}}))
    add("quote-fixed-json", "Quote", dict(quote,capability_id="text-standard",model_id="text-standard",
        route="fixture-vllm",release_id="fixture-text-v1",parameters={"output_preset":"answer-json-v1"},
        output_profile=json_profile,cancel_terms=json_cancel_terms,partial_terms=json_partial_terms))
    json_catalog=deepcopy(fixtures["capabilities"][1])
    json_capability=next(row for row in json_catalog["capabilities"] if row["id"]=="text-standard")
    json_capability["output_presets"]=[{"preset_id":"answer-json-v1","label":"Answer JSON · synthetic fixture",
        "schema_sha256":json_profile["schema_sha256"],
        "cancel_terms":json_cancel_terms,"partial_terms":json_partial_terms}]
    add("capabilities-fixed-json", "Capabilities", json_catalog)
    add("fixed-json-answer-empty", "FixedJSONValue", {"answer":""})
    outline_profile={**json_profile,"preset_id":"outline-json-v1",
        "schema_sha256":"52b229b960cf21b2a30f709e2ba437e3ccf83715980d6fd6b37319e548d9302a",
        "parser_profile_id":"synthetic_outline_json_v1","parser_profile_sha256":"4"*64,
        "tokenizer_policy_sha256":"f58e0d4e34ec63fde5adbce1ff9d8a330411273253bbf40db6df8f82ea781ad2"}
    outline_value={"answer":"বাংলা · Café · 🎵","title":"A concise <outline>",
        "bullets":["First synthetic point.","Second point with literal <script>text</script>."]}
    outline_text=json.dumps(outline_value,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    structured_outline={"value":outline_value,"output_profile":outline_profile}
    add("outline-json-value", "OutlineJSONValue", outline_value)
    add("outline-json-value-eight-bullets", "OutlineJSONValue", {**outline_value,"bullets":[f"Point {n} · 🎵" for n in range(1,9)]})
    add("outline-json-profile", "FixedJSONOutputProfile", outline_profile)
    add("outline-json-structured", "StructuredOutput", structured_outline)
    add("job-outline-json", "Job", dict(job,capability_id="text-standard",mode="text",
        model_id="text-standard",route="fixture-vllm",release_id="fixture-text-v1",
        state="completed",charge_state="settled",charged_credits=20,released_credits=0,
        output_text=outline_text,output_profile=outline_profile,
        result={"text":outline_text,"structured_output":structured_outline}))
    add("quote-outline-json", "Quote", dict(quote,capability_id="text-standard",model_id="text-standard",
        route="fixture-vllm",release_id="fixture-text-v1",parameters={"output_preset":"outline-json-v1"},
        output_profile=outline_profile,cancel_terms=json_cancel_terms,partial_terms=json_partial_terms))
    multi_catalog=deepcopy(json_catalog)
    multi_capability=next(row for row in multi_catalog["capabilities"] if row["id"]=="text-standard")
    multi_capability.update(model_id=outline_profile['model_id'],release_id=outline_profile['release_id'],route='fixture-vllm')
    multi_capability["output_presets"].append({
        "preset_id":"outline-json-v1","label":"Outline JSON · synthetic fixture",
        "schema_sha256":outline_profile["schema_sha256"],"cancel_terms":json_cancel_terms,"partial_terms":json_partial_terms})
    add("capabilities-multiple-json-presets", "Capabilities", multi_catalog)
    # Registered format snapshots test the existing model codecs losslessly.
    # These public synthetic vectors supply no engine/parser authority.
    for index, definition in enumerate(fixtures["registered-json-formats"][1]["formats"]):
        encoded=lambda item:json.dumps(item,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
        fingerprint=hashlib.sha256(encoded({"version":1,**definition}).encode()).hexdigest()
        schema_json=encoded(definition["schema"])
        schema_sha=hashlib.sha256(schema_json.encode()).hexdigest()
        profile={**json_profile,"version":2,"preset_id":"registered-json-"+fingerprint,
            "schema_sha256":schema_sha,"format_sha256":fingerprint,"schema_json":schema_json}
        value=definition["fixture_value"];text=encoded(value)
        add(f"registered-json-{index}-value","FixedJSONValue",value)
        add(f"registered-json-{index}-profile","FixedJSONOutputProfile",profile)
        add(f"registered-json-{index}-structured","StructuredOutput",{"value":value,"output_profile":profile})
        add(f"registered-json-{index}-job","Job",dict(job,mode="text",model_id="text-standard",
            release_id="fixture-text-v1",output_text=text,output_profile=profile,
            result={"text":text,"structured_output":{"value":value,"output_profile":profile}}))
        add(f"registered-json-{index}-quote","Quote",dict(quote,model_id="text-standard",release_id="fixture-text-v1",
            parameters={"output_preset":profile["preset_id"]},output_profile=profile))
    add("registered-json-carrier-known-key-shapes","FixedJSONValue",
        {"answer":{"nested":True},"title":["arbitrary","approved"],"bullets":None,"score":0.75})
    # Synthetic codec examples grant no parser, tokenizer or serving authority.
    calculator_budget={"version":1,"max_model_calls":2,"max_tool_calls":1,"max_input_tokens":8000,
        "initial_input_tokens":3500,"phase2_input_reserve":4500,"min_output_tokens":512,
        "default_output_tokens":512,"max_output_tokens":2000,"call_output_tokens":256,"max_execution_seconds":180}
    calculator_profile={key:value for key,value in json_profile.items() if key not in ["schema_sha256"]}
    calculator_profile.update(preset_id="calculator-v1",tool_name="calculate_integer_v1",
        tool_schema_sha256="cae1923eb8475938c1ace2485aae1871f74c65ecabb8e8928ab10c21882f4944",
        final_schema_sha256="832d3b25e0af27be2cc20b8ba8a24aede35ff9934b470b7cd608be3a260d2431",
        budget_policy_sha256="cb12e61db63e1bd9d7f006c69b1ad12149976b30c9de5297980ceb4139b69d88",
        protocol="fixed-calculator-fixture-v1",parser_id="fixed-calculator-fixture-v1",
        parser_profile_id="synthetic_calculator_v1",tokenizer_protocol="fixed-calculator-fixture-v1")
    calculator_hash=hashlib.sha256(json.dumps(calculator_profile,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    calculator_cancel="Cancellation or Stop before a complete validated result is published releases the hold; no partial calculator output is delivered."
    calculator_partial="Only a complete validated final answer and verified calculator receipt are delivered and charged within the quoted maximum. Tool calls and intermediate results are not usable partial results."
    calculator_preset={key:calculator_profile[key] for key in ["preset_id","tool_name","tool_schema_sha256","final_schema_sha256","budget_policy_sha256"]}
    calculator_preset.update(label="Exact calculator · synthetic fixture",budget_policy=calculator_budget,
        tool_profile_sha256=calculator_hash,cancel_terms=calculator_cancel,partial_terms=calculator_partial)
    calculator_receipt={"preset_id":"calculator-v1","tool_name":"calculate_integer_v1",
        "tool_schema_sha256":calculator_profile["tool_schema_sha256"],"tool_profile_sha256":calculator_hash,
        "arguments":{"operation":"divide","left":-6,"right":8},"result":{"numerator":"-3","denominator":"4"}}
    add("calculator-budget-policy","CalculatorBudgetPolicy",calculator_budget)
    add("calculator-profile","CalculatorToolProfile",calculator_profile)
    add("calculator-preset","CalculatorToolPreset",calculator_preset)
    add("calculator-arguments","CalculatorArguments",calculator_receipt["arguments"])
    add("calculator-rational","ExactRational",calculator_receipt["result"])
    add("calculator-rational-large","ExactRational",{"numerator":"1000000000000000000","denominator":"1"})
    add("calculator-tool-result","CalculatorToolResult",calculator_receipt)
    add("job-calculator","Job",dict(job,capability_id="text-standard",mode="text",model_id="text-standard",
        route="fixture-vllm",release_id="fixture-text-v1",state="completed",charge_state="settled",
        charged_credits=20,released_credits=0,output_text="বাংলা · Exact result: -3/4. <result>",
        tool_profile=calculator_profile,tool_profile_sha256=calculator_hash,
        result={"text":"বাংলা · Exact result: -3/4. <result>","tool_result":calculator_receipt}))
    add("quote-calculator","Quote",dict(quote,capability_id="text-standard",model_id="text-standard",
        route="fixture-vllm",release_id="fixture-text-v1",parameters={"tool_preset":"calculator-v1","max_output_tokens":512},
        tool_profile=calculator_profile,tool_profile_sha256=calculator_hash,cancel_terms=calculator_cancel,partial_terms=calculator_partial))
    calculator_catalog=deepcopy(multi_catalog)
    calculator_capability=next(row for row in calculator_catalog["capabilities"] if row["id"]=="text-standard")
    calculator_capability["tool_presets"]=[calculator_preset]
    calculator_capability["parameters"].update(tool_preset={"type":"string","enum":["calculator-v1"]},
        max_output_tokens={"type":"integer","minimum":1,"maximum":2000,"default":512})
    add("capabilities-calculator","Capabilities",calculator_catalog)
    # Portable codec examples only: this fingerprint is no runtime attestation.
    sg_identity={"capability_id":"text-qwen38-27b","model_id":"Qwen/Qwen3.8-27B",
        "route":"native-sglang-text","release_id":"qwen38-27b-37561816-sglang-0519",
        "text_profile_sha256":"8"*64}
    sg_limits={"max_input_tokens":8000,"max_output_tokens":2000}
    sg_quote=dict(quote,**sg_identity,limits=sg_limits,parameters={"max_output_tokens":512})
    add("quote-sglang-text-profile", "Quote", sg_quote)
    sg_text="Synthetic SGLang contract codec sample; no model inference."
    add("job-sglang-text-profile", "Job", dict(job,**sg_identity,mode="text",
        state="completed",limits=sg_limits,output_text=sg_text,
        result={"text":sg_text,"provenance":{"synthetic":True,"scope":"contract codec only"}}))
    sg_catalog=deepcopy(fixtures["capabilities"][1])
    sg_capability=deepcopy(next(row for row in sg_catalog["capabilities"] if row["id"]=="text-standard"))
    sg_capability.update({key:value for key,value in sg_identity.items() if key!='capability_id'})
    sg_capability.update(id=sg_identity['capability_id'],name="SGLang · contract codec fixture",
        limits=sg_limits,available=True,readiness="dev_ready",qualified=False,
        environment_profile="gpu-staging",auto_eligible=False)
    sg_catalog["capabilities"].append(sg_capability)
    add("capabilities-sglang-text-profile", "Capabilities", sg_catalog)
    invalid = [
        {"id":"missing-required-nullable", "schema":"CreditLot", "value":{k:v for k,v in credits["lots"][1].items() if k!="expires_at"}},
        {"id":"missing-required-job-id", "schema":"Job", "value":{k:v for k,v in job.items() if k!="id"}},
        {"id":"wrong-integer-type", "schema":"Credits", "value":dict(credits,held_credits="20")},
        {"id":"quote-retention-boolean","schema":"Quote","value":dict(quote,retention_days=True)},
        {"id":"quote-export-source-expiry-boolean","schema":"Quote","value":dict(export_quote,export_source_expires_at=True)},
        {"id":"null-required-object", "schema":"ErrorResponse", "value":{"error":None}},
        {"id":"wrong-public-text-profile-digest-type", "schema":"Quote", "value":dict(sg_quote,text_profile_sha256=8)},
        {"id":"outline-bullets-not-array", "schema":"OutlineJSONValue", "value":{**outline_value,"bullets":"not an array"}},
        {"id":"calculator-operand-not-integer","schema":"CalculatorArguments","value":{"operation":"add","left":"1","right":2}},
        {"id":"calculator-numerator-not-string","schema":"ExactRational","value":{"numerator":1,"denominator":"1"}},
    ]
    invalid.append({'id':'timeline-framing-boolean','schema':'TimelineClip','value':dict(legacy_clip,framing={'x':True,'y':500})})
    expiry = [
        {"id":"one-ms-before","expires_at":"2026-11-14T20:05:00Z","now_ms":1794686699999,"expired":False},
        {"id":"exact-boundary","expires_at":"2026-11-14T20:05:00Z","now_ms":1794686700000,"expired":True},
        {"id":"one-ms-after","expires_at":"2026-11-14T20:05:00Z","now_ms":1794686700001,"expired":True},
        {"id":"fractional-before","expires_at":"2026-11-14T20:05:00.125Z","now_ms":1794686700124,"expired":False},
        {"id":"fractional-boundary","expires_at":"2026-11-14T20:05:00.125Z","now_ms":1794686700125,"expired":True},
        {"id":"malformed-fail-closed","expires_at":"not-a-date","now_ms":1794686700000,"expired":True},
    ]
    admissions = [
        {"id":"new-token","state":"processing","cursor":1,"job_id":"job_fixture","sequence":2,"accept":True},
        {"id":"duplicate","state":"processing","cursor":2,"job_id":"job_fixture","sequence":2,"accept":False},
        {"id":"older","state":"processing","cursor":3,"job_id":"job_fixture","sequence":2,"accept":False},
        {"id":"foreign-job","state":"processing","cursor":1,"job_id":"job_other","sequence":2,"accept":False},
        *[{"id":"terminal-"+s,"state":s,"cursor":5,"job_id":"job_fixture","sequence":6,"accept":False}
          for s in ["completed","partial","failed","cancelled"]],
    ]
    # Typed integer codecs do not implement JSON Schema range validation.
    # Keep producer/application range checks separate from primitive decoding.
    schema_invalid=[
        {'id':'timeline-framing-negative','schema':'TimelineClip','value':dict(legacy_clip,framing={'x':-1,'y':500})},
        {'id':'timeline-framing-over-limit','schema':'TimelineClip','value':dict(legacy_clip,framing={'x':500,'y':1001})},
        {'id':'timeline-framing-extra-key','schema':'TimelineClip','value':dict(legacy_clip,framing={'x':500,'y':500,'zoom':2})},
        {"id":"quote-retention-zero","schema":"Quote","value":dict(quote,retention_days=0)},
        {"id":"quote-retention-over-limit","schema":"Quote","value":dict(quote,retention_days=181)},
    ]
    return {"version":VERSION,"contract_version":"1.0.0","snapshots":snapshots,"invalid":invalid,"schema_invalid":schema_invalid,
        "expiry":expiry,"event_admission":admissions,"price_vectors":fixtures["price-book"][1]["premium_floor_vectors"],
        "signed_url_renewal":{"asset_id":asset["id"],"sha256":asset["sha256"],
          "old":{"url":"https://objects.example.test/asset?token=old","expires_at":"2026-11-14T20:05:00Z"},
          "renewed":{"url":"https://objects.example.test/asset?token=renewed","expires_at":"2026-11-14T20:15:00Z"},
          "persistent_identity_fields":["asset_id","sha256"]},
        "recovery":{"http_status":410,"error_code":"replay_gap","snapshot_id":"canonical-job",
                    "resume_cursor":"job_fixture:5","duplicate_sequences":[1,2,3,4,5],"next_sequence":6}}
