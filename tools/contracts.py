#!/usr/bin/env python3
"""Generate versioned Tulshe OpenAPI, SDK models and canonical contract fixtures.

No network or code-generation dependency is required. Run with --check in CI.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from services.research.report import FROZEN_RELEASE,WEB_RELEASE
VERSION = "1.0.0"
FIXTURE_PRICE_VERSION = "price_2026_11_v5"
NOW = "2026-11-14T20:00:00Z"
MODES = ["image", "text", "speech", "song", "effects", "video", "research_brief", "deep_research"]
JOB_MODES = [*MODES, "export"]
STATES = ["queued", "processing", "validating", "completed", "partial", "failed", "cancelled"]
S = {"type": "string"}
I = {"type": "integer", "minimum": 0}
B = {"type": "boolean"}
DT = {"type": "string", "format": "date-time"}
ANY = {"type": "object", "additionalProperties": True}
def ref(name): return {"$ref": f"#/components/schemas/{name}"}
def arr(item): return {"type": "array", "items": item}
def enum(values): return {"type": "string", "enum": values}
def obj(properties, required=(), **extra):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": True, **extra}
def nullable(schema): return {"anyOf": [schema, {"type": "null"}]}
def listof(name): return obj({"items": arr(ref(name)), "next_cursor": nullable(S)}, ["items", "next_cursor"])

schemas = {
 "ErrorDetail": obj({"code": S, "message": S, "details": ANY, "retry_after": I}, ["code", "message"]),
 "ErrorResponse": obj({"error": ref("ErrorDetail")}, ["error"]),
 "User": obj({"is_staff":B,"id": S, "email": S, "name": S}, ["id", "email", "name"]),
 "Workspace": obj({"id": S, "name": S, "role": enum(["owner", "admin", "editor", "viewer", "billing_manager"]), "plan": enum(["free", "creator", "pro", "team", "enterprise"])}, ["id", "name", "role", "plan"]),
 "DevSessionRequest": obj({"user_id": {"type":"string", "minLength":1, "examples":["user_alice", "user_bob", "user_viewer"]}}, ["user_id"]),
 "Session": obj({"is_staff":B,"user": ref("User"), "token": S, "csrf_token": S, "workspaces": arr(ref("Workspace"))}, ["user", "token", "csrf_token", "workspaces"]),
 "SessionSnapshot": obj({"is_staff":B,"user": ref("User"), "csrf_token": S, "workspaces": arr(ref("Workspace"))}, ["user", "workspaces"]),
 "ProjectCreate": obj({"name": {"type": "string", "minLength": 1, "maxLength": 160}}, ["name"]),
 "Project": obj({"id": S, "workspace_id": S, "name": S, "revision": I, "created_at": DT, "updated_at": DT, "archived": B, "is_archived": B,"parent_project_id":nullable(S),"parent_revision":nullable({"type":"integer","minimum":1})}, ["id", "workspace_id", "name", "revision", "created_at", "updated_at", "archived"]),
 "Capability": obj({"conditioning":ref("ConditioningRequirements"),"conditioning_adapter_digest":nullable(S),"id": S, "model_id": S, "name": S, "mode": enum(MODES), "route": S, "release_id": S, "readiness": enum(["dev_ready", "blocked", "staging_qualified", "production_eligible"]), "qualified": B, "environment_profile": S, "available": B, "unavailable_reason": nullable(S), "price_credits": I, "parameters": ANY, "limits": ANY, "languages": arr(S), "external": B, "provider": nullable(S), "retention_days": I, "paid_only": B, "provider_details": ANY, "cancel_terms": S, "partial_terms": S, "inputs": arr(S), "outputs": arr(S), "output_mime_types": arr(S), "supports_reference_images": B, "supports_reference_audio": B, "voices": arr(S), "checkpoint_revision": S, "checkpoint_digest": nullable(S), "runtime_image_digest": nullable(S), "runtime_version": S, "license": S, "price_scope": S, "source_scope": S, "data_handling_terms": S, "limitation": S, "research_model_pins": ANY, "tokenizer_digest": nullable(S), "template_digest": nullable(S), "upstream_revision": nullable(S)}, ["id", "model_id", "name", "mode", "route", "release_id", "readiness", "qualified", "environment_profile", "price_credits", "parameters"]),
 "DifficultyLevel": obj({"id": enum(["simple", "standard", "advanced"]), "label": S, "description": S}, ["id", "label", "description"]),
 "AutoRoute": obj({"mode_group": enum(["text", "image", "music", "video", "research"]), "task_type": enum(["text", "image", "song", "speech", "effects", "video", "research"]), "difficulty": enum(["simple", "standard", "advanced"]), "capability_id": nullable(S), "available": B, "reason": S, "limitation": nullable(S)}, ["mode_group", "task_type", "difficulty", "capability_id", "available", "reason", "limitation"]),
 "RoutingPreview": obj({"version": S, "difficulty_levels": arr(ref("DifficultyLevel")), "auto_routes": arr(ref("AutoRoute")),"document_auto_routes":arr(ref("AutoRoute")),"image_reference_auto_routes":arr(ref("AutoRoute"))}, ["version", "difficulty_levels", "auto_routes"]),
 "RoutingResolution": obj({"version": S, "selection": enum(["auto", "explicit"]), "mode_group": enum(["text", "image", "music", "video", "research", "export"]), "task_type": enum(["text", "image", "song", "speech", "effects", "video", "research", "export"]), "difficulty": enum(["simple", "standard", "advanced"]), "capability_id": S, "reason": S, "limitation": nullable(S)}, ["version", "selection", "mode_group", "task_type", "difficulty", "capability_id", "reason", "limitation"]),
 "UploadPolicy": obj({"max_size_bytes": I, "part_size_bytes": I, "multipart_part_size_bytes": I, "allowed_mime_types": arr(S)}, ["max_size_bytes", "part_size_bytes", "allowed_mime_types"]),
 "Capabilities": obj({"schema_version": S, "catalog_version": S, "price_version": S, "deployment_profile": enum(["two-a100", "legacy-four-a100"]), "capabilities": arr(ref("Capability")), "routing": ref("RoutingPreview"), "uploads": ref("UploadPolicy")}, ["schema_version", "capabilities"]),
 "Consent": obj({"accepted": B, "provider": S, "region": S, "retention_policy": S, "policy_version": S, "accepted_at": DT}, ["accepted", "provider", "region", "policy_version"]),
 "PerformerConsent": obj({"accepted":{"type":"boolean","const":True},"purpose":enum(["performer-animation"]),"version":enum(["performer-animation-v1"]),"subject_id":{"type":"string","minLength":1,"maxLength":128},"reference_asset_id":S,"evidence_id":{"type":"string","minLength":1,"maxLength":160},"accepted_at":DT},["accepted","purpose","version","subject_id","reference_asset_id","evidence_id","accepted_at"],additionalProperties=False),
 "ConditioningAssetRef": obj({"asset_id":S,"workspace_id":S,"project_id":S,"sha256":{"type":"string","pattern":"^[0-9a-f]{64}$"},"mime_type":S,"size_bytes":I,"width":I,"height":I,"expires_at":DT},["asset_id","sha256","mime_type","size_bytes","expires_at"],additionalProperties=False),
 "PairConditioningAssetRef": obj({
    "asset_id": {"type":"string","minLength":1,"maxLength":160},
    "workspace_id": {"type":"string","minLength":1,"maxLength":160},
    "project_id": {"type":"string","minLength":1,"maxLength":160},
    "sha256": {"type":"string","pattern":"^[0-9a-f]{64}$"},
    "mime_type": enum(["image/png","image/jpeg"]),
    "size_bytes": {"type":"integer","minimum":1,"maximum":10485760},
    "width": {"type":"integer","minimum":32,"maximum":1024,"multipleOf":32},
    "height": {"type":"integer","minimum":32,"maximum":1024,"multipleOf":32},
    "expires_at": DT,
 },["asset_id","workspace_id","project_id","sha256","mime_type","size_bytes","width","height","expires_at"],additionalProperties=False),
 "ConditioningRefs": obj({"reference":ref("ConditioningAssetRef"),"master":ref("ConditioningAssetRef"),"master_offset_ms":I,"duration_ms":{"type":"integer","minimum":1000,"maximum":30000,"multipleOf":1000},
    "references":{"type":"array","items":ref("PairConditioningAssetRef"),"minItems":2,"maxItems":2,"uniqueItems":True,
                  "description":"Exactly two ordered source identities. The pair variant cannot include legacy single-reference or master fields; the server additionally enforces distinct IDs/checksums and aggregate bounds."}},
    [],additionalProperties=False,allOf=[{"if":{"required":["references"]},"then":{"maxProperties":1}}]),
 "ConditioningRequirements": obj({"target":S,"reference_image":enum(["required","optional","unsupported"]),"master_audio":enum(["required","optional","editor-only","unsupported"]),"performer_consent_required":B,"model_conditions_on_audio":B,"adapter_digest":nullable(S)},["target","reference_image","master_audio","performer_consent_required","model_conditions_on_audio"]),
 "JobInput": obj({"reference_asset_id":S,"performer_consent":ref("PerformerConsent"),"prompt": {"type": "string", "minLength": 1, "maxLength": 262144, "description":"Bounded transport ceiling; only the explicit qualified BF16 64K capability accepts beyond legacy 32000 Unicode codepoints. Exact route UTF-8 and full-template token admission remain authoritative."}, "asset_ids": arr(S), "lyrics": S, "style": S, "master_asset_id": S, "master_offset_ms": I}, ["prompt"]),
 "QuoteRequest": obj({"project_id": S, "capability_id": {"type":"string", "description":"Use auto for server-owned task/difficulty routing, or an exact existing capability ID."}, "mode_group": enum(["text", "image", "music", "video", "research"]), "task_type": enum(["text", "image", "song", "speech", "effects", "video", "research"]), "difficulty": {**enum(["simple", "standard", "advanced"]), "default":"standard"}, "selection": enum(["auto", "explicit"]), "input": ref("JobInput"), "parameters": ANY, "consent": nullable(ref("Consent"))}, ["project_id", "capability_id", "input"]),
 "Quote": obj({"conditioning":ref("ConditioningRequirements"),"conditioning_refs":ref("ConditioningRefs"),"conditioning_adapter_digest":S,"id": S, "workspace_id": S, "project_id": S, "capability_id": S, "mode": enum(JOB_MODES), "model_id": S, "route": S, "release_id": S, "price_version": S, "max_credits": I, "funding_source": enum(["allowance", "paid", "mixed"]), "expires_at": DT, "created_at": DT, "input": ref("JobInput"), "parameters": ANY, "limits": ANY, "input_digest": S, "consent": nullable(ref("Consent")), "cancel_terms": S, "partial_terms": S, "data_handling_terms": S, "research_model_pins": ANY, "tokenizer_digest": nullable(S), "template_digest": nullable(S), "upstream_revision": nullable(S), "routing": ref("RoutingResolution")}, ["id", "workspace_id", "project_id", "capability_id", "mode", "model_id", "route", "release_id", "price_version", "max_credits", "funding_source", "expires_at", "input", "parameters", "limits", "input_digest"]),
 "TimelineFraming": obj({"x":{"type":"integer","minimum":0,"maximum":1000},"y":{"type":"integer","minimum":0,"maximum":1000}},["x","y"],additionalProperties=False),
 "TimelineClip": obj({"asset_id":{"type":"string","minLength":1,"maxLength":128},"offset_ms":{"type":"integer","minimum":0,"maximum":180000,"default":0},"duration_ms":{"type":"integer","minimum":100,"maximum":180000},"fade_in_ms":{"type":"integer","minimum":0,"maximum":3000,"default":0},"fade_out_ms":{"type":"integer","minimum":0,"maximum":3000,"default":0},"framing":ref("TimelineFraming")},["asset_id","duration_ms"]),
 "TimelineCaption": obj({"start_ms":{"type":"integer","minimum":0,"maximum":180000},"end_ms":{"type":"integer","minimum":1,"maximum":180000},"text":{"type":"string","minLength":1,"maxLength":500}},["start_ms","end_ms","text"]),
 "Timeline": obj({"clips":{"type":"array","items":ref("TimelineClip"),"maxItems":16},"captions":{"type":"array","items":ref("TimelineCaption"),"maxItems":100},"master_asset_id":nullable(S),"master_offset_ms":{"type":"integer","minimum":0,"maximum":180000,"default":0},"width":{"type":"integer","minimum":256,"maximum":1920,"multipleOf":2,"default":1280},"height":{"type":"integer","minimum":256,"maximum":1920,"multipleOf":2,"default":720}}),
 "ProjectTimeline": obj({"project_id":S,"revision":{"type":"integer","minimum":1},"timeline":ref("Timeline")},["project_id","revision","timeline"]),
 "TimelineUpdate": obj({"base_revision":{"type":"integer","minimum":1},"timeline":ref("Timeline")},["base_revision","timeline"]),
 "ExportQuoteRequest": obj({"format":enum(["mp4","wav","mp3","html","md","pdf"]),"timeline_revision":{"type":"integer","minimum":1},"report_job_id":S},["format"]),
 "ImageSettings": obj({"width":{"type":"integer","minimum":256,"maximum":1024,"multipleOf":32,"default":512},"height":{"type":"integer","minimum":256,"maximum":1024,"multipleOf":32,"default":512},"num_inference_steps":{"type":"integer","enum":[4,9]},"seed":{"type":"integer","minimum":0,"maximum":2147483647,"default":0}}),
 "ImageInput": obj({"prompt":{"type":"string","minLength":1,"maxLength":8000},"asset_ids":{"type":"array","items":S,"maxItems":0},"reference_asset_id":S},["prompt"]),
 "JobCreate": obj({"quote_id": S}, ["quote_id"]),
 "Source": obj({"id": S, "title": S, "url": S, "published_at": nullable(DT), "retrieved_at": DT, "passage": S, "digest": S, "canonical_url": S, "conflict": B, "modified_at": nullable(DT), "revision": S, "version_url": S, "license": S, "attribution": S, "expires_at": DT, "retention_days": {"type":"integer","minimum":1,"maximum":30}, "capture_policy": S, "publication_metadata": ANY, "response_sha256": {"type":"string","pattern":"^[0-9a-f]{64}$"}, "extraction_method": S}, ["id", "title", "url", "retrieved_at", "passage", "digest"]),
 "Claim": obj({"id": S, "text": S, "source_ids": arr(S), "supported": B, "conflict": B}, ["id", "text", "source_ids", "supported"]),
 "ResearchSection": obj({"id":{"type":"string","pattern":"^section_(executive_summary|background|findings|methods|applications|timeline|risks|discrepancies|limitations)$"},
     "kind":enum(["executive_summary","background","findings","methods","applications","timeline","risks","discrepancies","limitations"]),
     "title":{"type":"string","minLength":1,"maxLength":80},
     "claim_ids":{"type":"array","items":{"type":"string","minLength":1,"maxLength":160},"maxItems":200,"uniqueItems":True},
     "relation_ids":{"type":"array","items":{"type":"string","minLength":1,"maxLength":160},"maxItems":128,"uniqueItems":True},
     "notes":{"type":"array","items":{"type":"string","maxLength":2000},"maxItems":64}},
     ["id","kind","title","claim_ids","relation_ids","notes"],additionalProperties=False),
 "ResearchReport": obj({"layout_version":enum(["verified-evidence-sections-v1"]),"sections":{"type":"array","items":ref("ResearchSection"),"minItems":1,"maxItems":10},"evidence_relations": arr(ANY), "title": S, "summary": S, "claims": arr(ref("Claim")), "sources": arr(ref("Source")), "coverage": enum(["complete", "partial", "none"]), "completion_reason": S, "unresolved_questions": arr(S), "budget": ANY, "plan": ANY, "qualification": ANY, "component_pins": ANY, "model_stages": arr(ANY), "retrieval_usage": arr(ANY), "audit": ANY}, ["title", "summary", "claims", "sources", "coverage", "completion_reason", "unresolved_questions"],dependentRequired={"layout_version":["sections"],"sections":["layout_version"]}),
 "ArtifactManifest": obj({"reference_source_sha256":nullable(S),"conditioning_adapter_digest":S,"performer_consent_digest":nullable(S),"schema_version": S, "asset_id": S, "workspace_id": S, "project_id": S, "job_id": S, "mime_type": S, "sha256": S, "size_bytes": I, "color_mode": enum(["RGB", "RGBA", "L"]), "image_format": enum(["PNG", "JPEG"]), "num_inference_steps": I, "seed": I, "upstream_revision": S, "checkpoint_digest": S, "runtime_image_digest": S, "runtime_versions": ANY, "voice": S, "language": S, "instrumental": B, "lm_enabled": B, "source_revision": nullable(S), "codec_model_id": S, "codec_revision": S, "codec_digest": S, "frame_count": I, "av_drift_ms": I, "duration_limit_seconds": I, "duration_ms": I, "width": I, "height": I, "sample_rate": I, "channels": I, "frame_rate": {"type": "number"}, "audio_present": B, "codec": S, "model_id": S, "release_id": S, "engine": S, "environment_profile": S, "synthetic": B, "master_asset_id": nullable(S), "master_offset_ms": nullable(I), "master_source_sha256": nullable(S), "master_source_unchanged": B, "master_audio_preserved": B, "audio_preservation_policy": nullable(S), "reference_asset_id": nullable(S), "conditioning_target": S, "license": S, "created_at": DT, "expires_at": DT, "lineage": arr(S), "captions": arr(ANY)}, ["schema_version", "asset_id", "workspace_id", "project_id", "job_id", "mime_type", "sha256", "size_bytes", "release_id", "environment_profile", "synthetic"]),
 "JobResult": obj({"text": S, "assets": arr(ref("ArtifactManifest")), "report": ref("ResearchReport"), "provenance": ANY}),
 "JobActivity": obj({
    "id":{"type":"string","minLength":1,"maxLength":80},
    "sequence":{"type":"integer","minimum":1},
    "agent":{"type":"string","minLength":1,"maxLength":64},
    "label":{"type":"string","minLength":1,"maxLength":80},
    "status":enum(["planned","running","completed","failed"]),
    "summary":{"type":"string","minLength":1,"maxLength":800},
    "tool_name":{"type":"string","minLength":1,"maxLength":80},
    "source_ids":{"type":"array","items":{"type":"string","minLength":1,"maxLength":160},"maxItems":10},
    "decision_summary":{"type":"string","minLength":1,"maxLength":800},
 },["id","sequence","agent","label","status","summary"],additionalProperties=False),
 "Job": obj({"agent_activity":{"type":"array","items":ref("JobActivity"),"maxItems":64},"conditioning":ref("ConditioningRequirements"),"conditioning_refs":ref("ConditioningRefs"),"conditioning_adapter_digest":S,"id": S, "workspace_id": S, "project_id": S, "quote_id": S, "capability_id": S, "mode": enum(JOB_MODES), "model_id": S, "route": S, "release_id": S, "state": enum(STATES), "charge_state": enum(["reserved", "settled", "released"]), "reconciling": B, "cancel_requested": B, "max_credits": I, "charged_credits": I, "released_credits": I, "output_text": S, "result": nullable(ref("JobResult")), "created_at": DT, "updated_at": DT, "event_cursor": S, "error": nullable(ref("ErrorDetail")), "routing": ref("RoutingResolution")}, ["id", "workspace_id", "project_id", "quote_id", "capability_id", "mode", "model_id", "route", "release_id", "state", "charge_state", "reconciling", "cancel_requested", "max_credits", "charged_credits", "released_credits", "output_text", "created_at", "updated_at", "event_cursor"]),
 "JobEvent": obj({"id": S, "job_id": S, "sequence": {"type": "integer", "minimum": 1}, "type": enum(["state", "token", "progress", "usage", "result", "error", "snapshot", "terminal","activity"]), "data": obj({"activity":ref("JobActivity")}), "created_at": DT}, ["id", "job_id", "sequence", "type", "data", "created_at"],allOf=[{"if":{"properties":{"type":{"const":"activity"}},"required":["type"]},"then":{"properties":{"data":obj({"activity":ref("JobActivity")},["activity"],additionalProperties=False)}}}]),
 "CreditLot": obj({"id": S, "source": enum(["allowance", "paid"]), "available_credits": I, "held_credits": I, "expires_at": nullable(DT), "channel": S, "currency": S, "price_version": S}, ["id", "source", "available_credits", "held_credits", "expires_at"]),
 "CreditTransaction": obj({"id": S, "kind": S, "credits": {"type": "integer"}, "job_id": nullable(S), "created_at": DT, "reference": S}, ["id", "kind", "credits", "created_at"]),
 "Credits": obj({"workspace_id": S, "plan": enum(["free", "creator", "pro", "team", "enterprise"]), "price_version": S, "available_credits": I, "held_credits": I, "allowance_credits": I, "paid_credits": I, "lots": arr(ref("CreditLot")), "transactions": arr(ref("CreditTransaction")), "entitlements": ANY}, ["workspace_id", "plan", "price_version", "available_credits", "held_credits", "allowance_credits", "paid_credits", "lots", "transactions"]),
 "PendingUpload": obj({"asset":ref("Asset"),"upload_id":S,"part_size_bytes":I,"total_parts":I,"expires_at":DT},["asset","upload_id","part_size_bytes","total_parts","expires_at"]),
 "PendingUploadList": listof("PendingUpload"),
 "MultipartUpload": obj({"upload_id":S,"part_size_bytes":I,"total_parts":I},["upload_id","part_size_bytes","total_parts"]),
 "UploadPart": obj({"part_number":{"type":"integer","minimum":1},"size_bytes":I,"sha256":S,"etag":S},["part_number","size_bytes","etag"]),
 "UploadParts": obj({"asset_id":S,"upload_id":S,"part_size_bytes":I,"total_parts":I,"state":S,"expires_at":DT,"parts":arr(ref("UploadPart"))},["asset_id","upload_id","part_size_bytes","total_parts","state","expires_at","parts"]),
 "PartURL": obj({"part_number":{"type":"integer","minimum":1},"url":S,"expires_at":DT,"method":enum(["PUT"]),"headers":ANY},["part_number","url","expires_at","method","headers"]),
 "CompleteUploadRequest": obj({"sha256":S,"parts":arr(obj({"part_number":{"type":"integer","minimum":1},"etag":S},["part_number","etag"]))}),
 "AbortUpload": obj({"aborted":B},["aborted"]),
 "UploadRequest": obj({"multipart":B,"project_id": S, "filename": S, "mime_type": enum(["audio/wav", "audio/mpeg", "video/mp4", "image/png", "image/jpeg", "text/plain"]), "size_bytes": {"type": "integer", "minimum": 1, "maximum": 20971520}, "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}, ["project_id", "filename", "mime_type", "size_bytes", "sha256"]),
 "AssetTechnical": obj({"duration_ms":nullable(I),"width":nullable(I),"height":nullable(I)}),
 "ArchiveProjectRequest": obj({"archived":B},["archived"]),
 "Asset": obj({"technical":ref("AssetTechnical"),"id": S, "workspace_id": S, "project_id": S, "filename": S, "mime_type": S, "size_bytes": I, "sha256": S, "state": enum(["uploading", "scanning", "ready", "rejected", "deleted", "expired"]), "created_at": DT, "expires_at": nullable(DT), "rejection_reason": nullable(S), "manifest": nullable(ref("ArtifactManifest"))}, ["id", "workspace_id", "project_id", "filename", "mime_type", "size_bytes", "sha256", "state"]),
 "UploadReservation": obj({"asset": ref("Asset"), "upload_url": S, "expires_at": DT, "method": enum(["PUT"]), "headers": ANY,"multipart":ref("MultipartUpload")}, ["asset", "upload_url", "expires_at", "method"]),
 "AssetDownload": obj({"asset_id": S, "url": S, "expires_at": DT}, ["asset_id", "url", "expires_at"]),
 "PurchaseVerifyRequest": obj({"channel": enum(["fixture", "stripe", "apple", "google"]), "transaction_id": S, "product_id": S, "receipt": S}, ["channel", "transaction_id", "product_id", "receipt"]),
 "Purchase": obj({"id": S, "channel": S, "transaction_id": S, "product_id": S, "status": enum(["pending", "verified", "grace", "refunded", "revoked", "failed", "expired", "cancelled"]), "credits_granted": I, "workspace_id": S, "period_end": nullable(DT), "cancel_at_period_end": B, "fiat_verified": B}, ["id", "channel", "transaction_id", "product_id", "status", "credits_granted", "workspace_id"]),
 "PushPlatform": obj({"enabled":B,"app_ids":arr(S),"provider":enum(["apns","fcm"]),"environment":S,"reason":nullable(S)},["enabled","app_ids","provider","environment","reason"]),
 "PushPlatforms": obj({"ios":ref("PushPlatform"),"android":ref("PushPlatform")},additionalProperties=False),
 "PushConfiguration": obj({"schema_version":enum(["1.0.0"]),"enabled":B,"delivery_enabled":B,"consent_version":enum(["push-job-status-v1"]),"notify_states":arr(enum(["completed","partial","failed","cancelled"])),"payload_version":enum(["1"]),"token_max_age_days":I,"platforms":ref("PushPlatforms")},["schema_version","enabled","delivery_enabled","consent_version","notify_states","payload_version","token_max_age_days","platforms"]),
 "PushRegistrationRequest": obj({"installation_id":{"type":"string","format":"uuid"},"device_secret":{"type":"string","pattern":"^[A-Za-z0-9_-]{43,128}$","writeOnly":True},"binding_id":{"type":"string","format":"uuid"},"revocation_secret":{"type":"string","pattern":"^[A-Za-z0-9_-]{43,128}$","writeOnly":True},"client_revision":{"type":"integer","minimum":1,"maximum":9223372036854775807},"platform":enum(["ios","android"]),"app_id":{"type":"string","pattern":"^[A-Za-z0-9._-]{1,255}$"},"token":{"type":"string","minLength":16,"maxLength":4096,"writeOnly":True},"workspace_ids":{"type":"array","items":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,128}$"},"minItems":1,"maxItems":100,"uniqueItems":True},"permission":enum(["granted"]),"consent_version":enum(["push-job-status-v1"])},["installation_id","device_secret","binding_id","revocation_secret","client_revision","platform","app_id","token","workspace_ids","permission","consent_version"],additionalProperties=False),
 "PushRegistration": obj({"installation_id":{"type":"string","format":"uuid"},"binding_id":{"type":"string","format":"uuid"},"client_revision":{"type":"integer","minimum":1,"maximum":9223372036854775807},"token_revision":{"type":"integer","minimum":1},"platform":enum(["ios","android"]),"enabled":B,"workspace_ids":arr(S)},["installation_id","binding_id","client_revision","token_revision","platform","enabled","workspace_ids"]),
 "PushRevokeRequest": obj({"binding_id":{"type":"string","format":"uuid"},"revocation_secret":{"type":"string","pattern":"^[A-Za-z0-9_-]{43,128}$","writeOnly":True},"client_revision":{"type":"integer","minimum":1,"maximum":9223372036854775807},"workspace_id":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,128}$"}},["binding_id","revocation_secret","client_revision"],additionalProperties=False),
 "JobPushPayload": obj({"version":enum(["1"]),"event_id":{"type":"string","format":"uuid"},"installation_id":{"type":"string","format":"uuid"},"binding_id":{"type":"string","format":"uuid"},"job_id":S,"workspace_id":S,"state":enum(["completed","partial","failed","cancelled"])},["version","event_id","installation_id","binding_id","job_id","workspace_id","state"],additionalProperties=False),
 "WebhookAck": obj({"received": B, "duplicate": B}, ["received", "duplicate"]),
}
RESEARCH_SECTION_TITLES={"executive_summary":"Executive findings","background":"Background","findings":"Findings","methods":"Methods","applications":"Applications","timeline":"Timeline","risks":"Risks and tradeoffs","discrepancies":"Possible source discrepancies","limitations":"Limitations and open questions"}
schemas["ResearchSection"]["allOf"]=[{"if":{"properties":{"kind":{"const":kind}},"required":["kind"]},"then":{"properties":{"id":{"const":"section_"+kind},"title":{"const":title}}}} for kind,title in RESEARCH_SECTION_TITLES.items()]

schemas["ProjectBranchRequest"]=obj({"name":{"type":"string","minLength":1,"maxLength":160},"revision":{"type":"integer","minimum":1}},["name"],additionalProperties=False)
schemas["ProjectBranch"]=obj({**schemas["Project"]["properties"],"asset_mapping":{"type":"object","additionalProperties":S}},[*schemas["Project"]["required"],"asset_mapping"])
schemas["ExportAccountIdentity"]=obj({"email":S,"name":S},["email","name"])
schemas["ProjectHistoryEntry"]=obj({"project_id":S,"revision":{"type":"integer","minimum":1},"snapshot":ANY,"created_at":DT},["project_id","revision","snapshot"])
schemas["ExportedJob"]=obj({**schemas["Job"]["properties"],"input":nullable(ref("JobInput")),"accepted_terms":ANY},[*schemas["Job"]["required"],"input","accepted_terms"])
schemas["ExportedJobEvent"]=obj({"job_id":S,"sequence":{"type":"integer","minimum":1},"type":S,"data":ANY,"created_at":DT},["job_id","sequence","type","data","created_at"])
schemas["ArchiveLimits"]=obj({"max_bytes":I,"max_entries_per_section":I,"deadline_seconds":I,"storage":S},["max_bytes","max_entries_per_section","deadline_seconds","storage"])
schemas["AccountExport"]=obj({"schema_version":enum(["1.0.0"]),"user":ref("ExportAccountIdentity"),"user_id":S,"workspaces":arr(ref("Workspace")),"projects":arr(ref("Project")),"project_history":arr(ref("ProjectHistoryEntry")),"jobs":arr(ref("ExportedJob")),"job_events":arr(ref("ExportedJobEvent")),"assets":arr(ref("Asset")),"training_opt_in":{"type":"boolean","const":False},"scope":S,"archive_url":S,"archive_limits":ref("ArchiveLimits")},["schema_version","user","user_id","workspaces","projects","project_history","jobs","job_events","assets","training_opt_in","scope"])

schemas["JobUsage"]=obj({"input_tokens":I,"output_tokens":I,"cached_tokens":I,"total_tokens":I,"authoritative":B,"scope":S,"unknown_stages":arr(S)},["input_tokens","output_tokens","authoritative"])
schemas["JobResult"]["properties"]["usage"]=ref("JobUsage")
schemas["JobProgress"]=obj({"phase":{"type":"string","minLength":1,"maxLength":64},"completed_units":{"type":"integer","minimum":0,"maximum":1000000},"total_units":{"type":"integer","minimum":1,"maximum":1000000}},["phase","completed_units","total_units"],additionalProperties=False)
schemas["Job"]["properties"]["progress"]=ref("JobProgress")
schemas["ExportedJob"]["properties"]["progress"]=ref("JobProgress")
for name in ["QuoteRequest","Quote","Job","ExportedJob"]:
    schemas[name]["properties"]["parent_job_id"]={"type":"string","minLength":1,"maxLength":160}
schemas["JobDraft"]=obj({"schema_version":enum(["1.0.0"]),"parent_job_id":S,"project_id":S,"capability_id":S,"mode":enum(["text","research_brief","deep_research"]),"model_id":S,"release_id":S,"input":ref("JobInput"),"parameters":ANY,"selection":enum(["explicit"]),"difficulty":enum(["simple","standard","advanced"]),"mode_group":enum(["text","research"]),"task_type":enum(["text","research"])},["schema_version","parent_job_id","project_id","capability_id","mode","model_id","release_id","input","parameters","selection","difficulty","mode_group","task_type"],additionalProperties=False)
for _prompt_schema in ("QuoteRequest","Quote","JobDraft","ExportedJob"):
    schemas[_prompt_schema].setdefault("allOf",[]).append({"if":{"properties":{"capability_id":{"const":"text-qwen38-27b-64k-bf16"}},"required":["capability_id"]},"then":{"properties":{"input":{"properties":{"prompt":{"maxLength":262144}}}}},"else":{"properties":{"input":{"properties":{"prompt":{"maxLength":32000}}}}}})
for name in ["Capability","Quote"]:
    schemas[name]["properties"].update(provider_profile_id=S,provider_profile_digest={"type":"string","pattern":"^[0-9a-f]{64}$"})
    schemas[name]["properties"]["workspace_namespace"]={"type":"string","minLength":1,"maxLength":160}
for name in ["Capability","Quote","ArtifactManifest"]:
    schemas[name]["properties"]["adapter_digest"]={"type":"string","pattern":"^[0-9a-f]{64}$"}
schemas["Quote"]["properties"]["provider_details"]=ANY
schemas["ResearchWebPins"] = obj({
    "pipeline_release_id": enum(["approved-web-extractive-v1",WEB_RELEASE]),
    "pipeline_digest": {"type":"string","pattern":"^[0-9a-f]{64}$"},
    "profile_id": {"type":"string","minLength":1,"maxLength":64},
    "profile_sha256": {"type":"string","pattern":"^[0-9a-f]{64}$"},
    "verifier": enum(["exact-source-substring-sha256-v1"]),
    "source_relation_policy": enum(["explicit-source-facts-v1","explicit-source-facts-v2"]),
}, ["pipeline_release_id","pipeline_digest","profile_id","profile_sha256","verifier","source_relation_policy"], additionalProperties=False)
schemas['ResearchDocumentSource']=obj({
    'id':{'type':'string','minLength':1,'maxLength':160},'checksum':{'type':'string','pattern':'^[a-f0-9]{64}$'},
    'size_bytes':{'type':'integer','minimum':1,'maximum':262144},'mime_type':enum(['text/plain']),'expires_at':DT,
},['id','checksum','size_bytes','mime_type','expires_at'],additionalProperties=False)
schemas['ResearchDocumentPins']=obj({
    'version':{'type':'integer','const':1},'pipeline_release_id':{'type':'string','minLength':1,'maxLength':100},
    'pipeline_digest':{'type':'string','pattern':'^[a-f0-9]{64}$'},
    'verifier':enum(['workspace-text-byte-range-sha256-v1']),'source_scope':enum(['selected-workspace-text-v1']),
},['version','pipeline_release_id','pipeline_digest','verifier','source_scope'],additionalProperties=False)
for _document_schema in ('Capability','Quote'):
    schemas[_document_schema]['properties']['research_document_pins']=ref('ResearchDocumentPins')
schemas['Quote']['properties'].update(document_sources={'type':'array','items':ref('ResearchDocumentSource'),'minItems':1,'maxItems':8},document_source_expires_at=DT)
schemas['Quote']['properties']['retention_days']={'type':'integer','minimum':1,'maximum':180}
schemas['Quote']['properties']['export_source_expires_at']=DT
schemas['Job']['properties']['document_source_expires_at']=DT
for _document_schema,_document_required in [('Capability',['research_document_pins']),('Quote',['research_document_pins','document_sources','document_source_expires_at']),('Job',['document_source_expires_at'])]:
    schemas[_document_schema].setdefault('allOf',[]).append({'if':{'properties':{'route':{'const':'workspace-documents-readonly'}},'required':['route']},'then':{'required':_document_required}})
schemas['Source']['properties'].update(source_kind=enum(['workspace_text']),asset_id={'type':'string','minLength':1,'maxLength':160},
    full_asset_sha256={'type':'string','pattern':'^[a-f0-9]{64}$'},start_byte={'type':'integer','minimum':0,'maximum':262143},
    end_byte={'type':'integer','minimum':1,'maximum':262144},filename={'type':'string','minLength':1,'maxLength':255},expires_at=DT)
schemas['Source']['allOf']=[{'if':{'properties':{'source_kind':{'const':'workspace_text'}},'required':['source_kind']},
    'then':{'required':['asset_id','full_asset_sha256','start_byte','end_byte','filename','expires_at','conflict'],
            'properties':{'url':{'type':'string','pattern':'^workspace-text:[A-Za-z0-9_-]{1,160}#bytes=[0-9]+-[0-9]+$'}}}}]
for _research_schema in ("Capability", "Quote"):
    schemas[_research_schema]["properties"]["research_web_pins"] = ref("ResearchWebPins")
# Additive staff metadata must not precede the original Kotlin positional
# constructor fields. JSON object order has no wire meaning.
for name in ["Session","SessionSnapshot"]:
    fields=schemas[name]["properties"]
    fields["is_staff"]=fields.pop("is_staff")
schemas["Asset"]["properties"]["safety_case_id"]=nullable(S)
schemas['ReferenceCopySource']=obj({'asset_id':S,'workspace_id':S,'project_id':S,'sha256':{'type':'string','pattern':'^[a-f0-9]{64}$'},'mime_type':enum(['image/png','image/jpeg']),'size_bytes':{'type':'integer','minimum':1,'maximum':20971520}},['asset_id','workspace_id','project_id','sha256','mime_type','size_bytes'],additionalProperties=False)
schemas['AssetReferenceCopy']=obj({'purpose':enum(['video-reference-copy-v1','image-reference-copy-v1']),'policy_version':enum(['video-reference-copy-v1','image-reference-copy-v1']),'source_assets':{'type':'array','items':ref('ReferenceCopySource'),'minItems':1,'maxItems':1},'original_sources_unchanged':{'type':'boolean','const':True},'no_crop':{'type':'boolean'}},['purpose','policy_version','source_assets','original_sources_unchanged','no_crop'],additionalProperties=False)
schemas['Asset']['properties'].update(reference_copy_eligible=B,reference_copy=nullable(ref('AssetReferenceCopy')))
schemas['AssetReferenceCopy']['allOf']=[
    {'if':{'properties':{'purpose':{'const':policy}}},
     'then':{'properties':{'policy_version':{'const':policy},'no_crop':{'const':no_crop}}}}
    for policy,no_crop in [('video-reference-copy-v1',True),('image-reference-copy-v1',False)]]

for item in ["Capability", "Quote"]:
    schemas[item]["properties"].update({"cache_profile_id":S,"cache_profile_digest":S,"deployment_cell_id":S,"resource_pool_id":S})
schemas["Capability"]["properties"].update({"cache_qualified":B,"auto_eligible":B})

for item in ["Project", "Workspace", "Job", "Asset", "CreditTransaction", "Purchase"]:
    schemas[f"{item}List"] = listof(item)

fixed_json_digest={"type":"string","pattern":"^[a-f0-9]{64}$"}
fixed_json_pin={"type":"string","minLength":1,"maxLength":512}
json_preset_ids=["answer-json-v1","outline-json-v1"]
json_preset_hashes={"answer-json-v1":"3d2d881ceee329e1ebde091027eb7aecd874f2446b5fc7e3bc822d21377d15cc",
    "outline-json-v1":"52b229b960cf21b2a30f709e2ba437e3ccf83715980d6fd6b37319e548d9302a"}
def json_preset_hash_rules():
    return [{"if":{"properties":{"preset_id":{"const":preset}}},
             "then":{"properties":{"schema_sha256":{"const":sha}}}} for preset,sha in json_preset_hashes.items()]
registered_json_id={"type":"string","pattern":"^registered-json-[a-f0-9]{64}$"}
json_preset_identity={"type":"string","pattern":"^(answer-json-v1|outline-json-v1|registered-json-[a-f0-9]{64})$"}
fixed_json_fields={"version":{"type":"integer","enum":[1,2]},"synthetic":B,
    "preset_id":json_preset_identity,"schema_sha256":fixed_json_digest,
    "parser_id":fixed_json_pin,"parser_profile_id":fixed_json_pin,
    "parser_profile_sha256":fixed_json_digest,"runtime_settings_sha256":fixed_json_digest,
    "tokenizer_protocol":enum(["fixed-json-request-v1","fixed-json-fixture-v1"]),
    "tokenizer_policy_sha256":fixed_json_digest,"tokenizer_evidence_sha256":fixed_json_digest,
    **{key:fixed_json_pin for key in ["engine","model_id","release_id","checkpoint_digest",
        "tokenizer_digest","template_digest","image_digest","upstream_revision"]}}
fixed_json_required=list(fixed_json_fields)
fixed_json_fields.update(format_sha256=fixed_json_digest,
    schema_json={"type":"string","minLength":2,"maxLength":32768,
        "description":"Exact UTF-8 schema text bound by schema_sha256 for a registered version2 format; never a caller-supplied schema."})
schemas["FixedJSONOutputProfile"]=obj(fixed_json_fields,fixed_json_required,additionalProperties=False,
    allOf=[*json_preset_hash_rules(),
        {"if":{"properties":{"version":{"const":1}}},"then":{"properties":{
            "preset_id":enum(json_preset_ids),"format_sha256":False,"schema_json":False}}},
        {"if":{"properties":{"version":{"const":2}}},"then":{
            "required":["format_sha256","schema_json"],"properties":{"preset_id":registered_json_id}}}])
answer_value=obj({"answer":{"type":"string","maxLength":4096}},["answer"],additionalProperties=False)
outline_fields={"answer":{"type":"string","minLength":1,"maxLength":4096},"title":{"type":"string","minLength":1,"maxLength":160},
    "bullets":{"type":"array","minItems":1,"maxItems":8,"items":{"type":"string","minLength":1,"maxLength":512}}}
schemas["OutlineJSONValue"]=obj(outline_fields,list(outline_fields),additionalProperties=False)
# A lossless object carrier. The containing profile selects validation: legacy
# formats retain their exact value schemas; registered values are additionally
# validated against the hash-bound schema by worker, API and browser.
schemas["FixedJSONValue"]=obj({},[],additionalProperties=True,maxProperties=64)
schemas["StructuredOutput"]=obj({"value":ref("FixedJSONValue"),"output_profile":ref("FixedJSONOutputProfile")},["value","output_profile"],additionalProperties=False,
    allOf=[{"if":{"properties":{"output_profile":{"properties":{"preset_id":{"const":preset}}}}},
            "then":{"properties":{"value":schema}}} for preset,schema in [("answer-json-v1",answer_value),("outline-json-v1",ref("OutlineJSONValue"))]])
schemas["StructuredOutputPreset"]=obj({"preset_id":json_preset_identity,"label":{"type":"string","minLength":1,"maxLength":128},"schema_sha256":fixed_json_digest,"cancel_terms":S,"partial_terms":S},["preset_id","label","schema_sha256","cancel_terms","partial_terms"],additionalProperties=False,allOf=json_preset_hash_rules())
schemas["Capability"]["properties"]["output_presets"]={"type":"array","items":ref("StructuredOutputPreset"),"maxItems":18}
for item in ["Quote","Job"]:
    schemas[item]["properties"]["output_profile"]=ref("FixedJSONOutputProfile")
for item in ["Capability","Quote","Job"]:
    schemas[item]["properties"]["text_profile_sha256"]={**fixed_json_digest,
        "description":"Server-frozen fingerprint of the approved public text runtime profile; omitted for routes without that profile."}
schemas["JobResult"]["properties"]["structured_output"]=ref("StructuredOutput")

# One server-owned local tool. These are wire contracts, never runtime authority.
calculator_schema_sha="cae1923eb8475938c1ace2485aae1871f74c65ecabb8e8928ab10c21882f4944"
calculator_final_sha="832d3b25e0af27be2cc20b8ba8a24aede35ff9934b470b7cd608be3a260d2431"
calculator_budget_sha="cb12e61db63e1bd9d7f006c69b1ad12149976b30c9de5297980ceb4139b69d88"
calculator_budget={"version":1,"max_model_calls":2,"max_tool_calls":1,"max_input_tokens":8000,
    "initial_input_tokens":3500,"phase2_input_reserve":4500,"min_output_tokens":512,
    "default_output_tokens":512,"max_output_tokens":2000,"call_output_tokens":256,"max_execution_seconds":180}
schemas["CalculatorBudgetPolicy"]=obj({key:{"type":"integer","const":value} for key,value in calculator_budget.items()},list(calculator_budget),additionalProperties=False)
calculator_fields={"version":{"type":"integer","const":1},"synthetic":B,
    "preset_id":enum(["calculator-v1"]),"tool_name":enum(["calculate_integer_v1"]),
    "tool_schema_sha256":{**fixed_json_digest,"const":calculator_schema_sha},
    "final_schema_sha256":{**fixed_json_digest,"const":calculator_final_sha},
    "budget_policy_sha256":{**fixed_json_digest,"const":calculator_budget_sha},
    "protocol":enum(["fixed-calculator-roundtrip-v1","fixed-calculator-fixture-v1"]),
    "parser_id":fixed_json_pin,"parser_profile_id":fixed_json_pin,
    "parser_profile_sha256":fixed_json_digest,"runtime_settings_sha256":fixed_json_digest,
    "tokenizer_protocol":enum(["fixed-calculator-request-v1","fixed-calculator-fixture-v1"]),
    "tokenizer_policy_sha256":fixed_json_digest,"tokenizer_evidence_sha256":fixed_json_digest,
    **{key:fixed_json_pin for key in ["engine","model_id","release_id","checkpoint_digest",
        "tokenizer_digest","template_digest","image_digest","upstream_revision"]}}
schemas["CalculatorToolProfile"]=obj(calculator_fields,list(calculator_fields),additionalProperties=False,
    allOf=[{"if":{"properties":{"synthetic":{"const":synthetic}}},"then":{"properties":{
        "protocol":{"const":"fixed-calculator-fixture-v1" if synthetic else "fixed-calculator-roundtrip-v1"},
        "tokenizer_protocol":{"const":"fixed-calculator-fixture-v1" if synthetic else "fixed-calculator-request-v1"}}}} for synthetic in [True,False]])
tool_preset_fields={"preset_id":enum(["calculator-v1"]),"label":{"type":"string","minLength":1,"maxLength":128},
    "tool_name":enum(["calculate_integer_v1"]),"tool_schema_sha256":{**fixed_json_digest,"const":calculator_schema_sha},
    "final_schema_sha256":{**fixed_json_digest,"const":calculator_final_sha},
    "budget_policy_sha256":{**fixed_json_digest,"const":calculator_budget_sha},
    "budget_policy":ref("CalculatorBudgetPolicy"),"tool_profile_sha256":fixed_json_digest,"cancel_terms":S,"partial_terms":S}
schemas["CalculatorToolPreset"]=obj(tool_preset_fields,list(tool_preset_fields),additionalProperties=False)
schemas["CalculatorArguments"]=obj({"operation":enum(["add","subtract","multiply","divide"]),
    "left":{"type":"integer","minimum":-1000000000,"maximum":1000000000},
    "right":{"type":"integer","minimum":-1000000000,"maximum":1000000000}},["operation","left","right"],additionalProperties=False)
schemas["ExactRational"]=obj({"numerator":{"type":"string","pattern":"^(0|-?[1-9][0-9]*)$","maxLength":20},
    "denominator":{"type":"string","pattern":"^[1-9][0-9]*$","maxLength":10}},["numerator","denominator"],additionalProperties=False)
receipt_fields={"preset_id":enum(["calculator-v1"]),"tool_name":enum(["calculate_integer_v1"]),
    "tool_schema_sha256":{**fixed_json_digest,"const":calculator_schema_sha},"tool_profile_sha256":fixed_json_digest,
    "arguments":ref("CalculatorArguments"),"result":ref("ExactRational")}
schemas["CalculatorToolResult"]=obj(receipt_fields,list(receipt_fields),additionalProperties=False)
schemas["Capability"]["properties"]["tool_presets"]={"type":"array","items":ref("CalculatorToolPreset"),"maxItems":1}
for item in ["Quote","Job"]:
    schemas[item]["properties"].update(tool_profile=ref("CalculatorToolProfile"),tool_profile_sha256=fixed_json_digest)
    schemas[item].setdefault("allOf",[]).extend([
        {"not":{"required":["output_profile","tool_profile"]}},
        {"if":{"required":["tool_profile"]},"then":{"required":["tool_profile_sha256"]}},
        {"if":{"required":["tool_profile_sha256"]},"then":{"required":["tool_profile"]}}])
schemas["JobResult"]["properties"]["tool_result"]=ref("CalculatorToolResult")

ADMIN_KINDS=["native_training.dataset_fixture","native_training.train","native_training.resume","native_training.evaluate","native_training.register","native_training.deploy","native_training.withdraw","native_training.pause","training.verify","training.music_verify","training.register","private.verify_fixture","registry.warm","registry.pause","registry.resume","registry.promote","registry.rollback","cache.invalidate","operations.backup_verify","operations.registry_backup_verify","operations.key_inventory","operations.gpu_snapshot","operations.execution_report"]
schemas["AdminActionCreate"]=obj({"kind":enum(ADMIN_KINDS),"parameters":ANY},["kind"],additionalProperties=False)
schemas["AdminActionDTO"]=obj({"id":S,"kind":enum(ADMIN_KINDS),"parameters":ANY,"state":enum(["queued","running","completed","failed","cancelled"]),"cancellable":B,"cancel_requested":B,"result":nullable(ANY),"error_code":nullable(S),"created_at":DT,"updated_at":DT},["id","kind","parameters","state","cancellable","cancel_requested","result","error_code","created_at","updated_at"])
schemas["AdminOverview"]=obj({"schema_version":S,"readiness":ANY,"metrics":ANY,"controls":arr(ANY),"safety_cases":arr(ANY),"workspaces":arr(ANY),"actions":arr(ref("AdminActionDTO")),"training":ANY,"cache":ANY,"provider_reconciliation_configured":B},["schema_version","readiness","metrics","controls","safety_cases","workspaces","actions","training","cache","provider_reconciliation_configured"])

GPU_PROFILES=["text","research","image","speech","music","music120","video","video720","effects","conditioned-image","conditioned-audio","wan","image-reference","zimage","video-native720","video-native1080"]
gpu_profiles={"type":"array","items":enum(GPU_PROFILES),"maxItems":12,"uniqueItems":True}
schemas["GPUDeviceSnapshot"]=obj({"device":{"type":"integer","enum":[0,4]},"cold_profiles":gpu_profiles,"running_profiles":nullable(gpu_profiles),"maintenance":nullable(B),"fault":nullable(B),"foreign_allocation_count":nullable(I),"blocked_reasons":{"type":"array","items":enum(["maintenance","fault","foreign_allocation","unconfigured","observation_failed"]),"maxItems":5,"uniqueItems":True}},["device","cold_profiles","running_profiles","maintenance","fault","foreign_allocation_count","blocked_reasons"],additionalProperties=False)
schemas["GPUDeploymentSnapshot"]=obj({"schema_version":{"type":"string","const":"1.0.0"},"observed_at":DT,"profile":{"type":"string","const":"two-a100"},"allowed_devices":{"type":"array","items":{"type":"integer","enum":[0,4]},"minItems":2,"maxItems":2,"uniqueItems":True},"maximum_a100_devices":{"type":"integer","const":2},"runtime_mode":{"type":"string","const":"exclusive-cold-profiles"},"controller_state":enum(["observed","unconfigured","unavailable"]),"reason_code":nullable(enum(["not_applied","profile_mismatch","configuration_invalid","observation_failed"])),"devices":{"type":"array","items":ref("GPUDeviceSnapshot"),"minItems":2,"maxItems":2},"model_health_checked":{"type":"boolean","const":False},"live_model_qualification":{"type":"boolean","const":False}},["schema_version","observed_at","profile","allowed_devices","maximum_a100_devices","runtime_mode","controller_state","reason_code","devices","model_health_checked","live_model_qualification"],additionalProperties=False)
schemas["GPUDeploymentOverview"]=obj({"latest_action":nullable(ref("AdminActionDTO")),"snapshot":nullable(ref("GPUDeploymentSnapshot"))},["latest_action","snapshot"],additionalProperties=False)
schemas["AdminOverview"]["properties"]["gpu_deployment"]=ref("GPUDeploymentOverview")

# These are control-plane lease intervals and declared-rate estimates. They
# cannot represent engine kernel time, confirmed CUDA release or actual fiat.
lease_number={"type":"number","minimum":0}
lease_usd={"type":"string","pattern":"^[0-9]+(?:\\.[0-9]+)?$","maxLength":128}
lease_digest={"type":"string","pattern":"^[0-9a-f]{64}$"}
lease_device={"type":"integer","enum":[0,4]}
schemas["ExecutionReportScope"]=obj({"lookback_hours":{"type":"integer","minimum":1,"maximum":168},"workspace_id":nullable(S),"pool_id":nullable(S)},["lookback_hours","workspace_id","pool_id"],additionalProperties=False)
execution_device_fields={"physical_device":lease_device,"allocation_seconds":lease_number,"estimated_usd":nullable(lease_usd),"rate_status":enum(["configured","unrated","mixed","anomalous"])}
schemas["ExecutionDeviceEstimate"]=obj(execution_device_fields,list(execution_device_fields),additionalProperties=False)
execution_summary_fields={"coverage":enum(["recorded_leases_only"]),
    **{key:I for key in ["lease_count","open_lease_count","closed_lease_count","failed_lease_count","cancelled_lease_count","cpu_lease_count","unknown_placement_lease_count","anomalous_lease_count","missing_history_job_count","recorded_job_count","completed_job_count","partial_job_count","failed_job_count","cancelled_job_count","active_job_count","held_job_count","never_dispatched_job_count","expired_lease_count"]},
    "allocation_seconds":lease_number,"estimated_usd":nullable(lease_usd),"estimated_usd_per_completed_job":nullable(lease_usd),"estimate_status":enum(["available","unavailable","not_applicable"]),"native_kernel_seconds":{"type":"null"},"actual_fiat_usd":{"type":"null"},"devices":{"type":"array","items":ref("ExecutionDeviceEstimate"),"maxItems":2}}
schemas["ExecutionReportSummary"]=obj(execution_summary_fields,list(execution_summary_fields),additionalProperties=False)
execution_row_fields={"id":S,"job_id":S,"workspace_id":S,"claim_ordinal":{"type":"integer","minimum":1},"job_state":enum(STATES),"route":S,"capability_id":S,"model_id":nullable(S),"release_id":nullable(S),"pins_sha256":lease_digest,"task_queue":S,"pool_id":S,"gpu_policy_profile":S,"physical_device":nullable(lease_device),"placement_status":enum(["cpu","known","unknown"]),"claimed_at":DT,"last_confirmed_at":DT,"last_expires_at":DT,"closed_at":nullable(DT),"effective_end_at":nullable(DT),"close_reason":nullable(enum(["completed","partial","failed","cancelled","safety_hold","provider_deferred","expired","superseded"])),"clock_anomaly":B,"interval_start":DT,"interval_end":DT,"allocation_seconds":nullable(lease_number),"rate_status":enum(["configured","missing","invalid","not_applicable","unknown_placement"]),"rate_profile_id":nullable(S),"rate_profile_version":nullable(S),"rate_profile_sha256":nullable(lease_digest),"rate_currency":nullable(enum(["USD"])),"hourly_usd":nullable(lease_usd)}
schemas["ExecutionLeaseRecord"]=obj(execution_row_fields,list(execution_row_fields),additionalProperties=False)
execution_descriptor_fields={"report_version":{"type":"integer","const":1},"snapshot_id":lease_digest,"as_of":DT,"window_start":DT,"expires_at":DT,"scope":ref("ExecutionReportScope"),"row_count":{"type":"integer","minimum":0,"maximum":10000},"summary":ref("ExecutionReportSummary"),"expired":B}
schemas["ExecutionReportDescriptor"]=obj(execution_descriptor_fields,list(execution_descriptor_fields),additionalProperties=False)
execution_export_fields={**execution_descriptor_fields,"schema_version":enum(["1.0.0"]),"action_id":S,"items":{"type":"array","items":ref("ExecutionLeaseRecord"),"maxItems":10000}}
schemas["ExecutionReportExport"]=obj(execution_export_fields,list(execution_export_fields),additionalProperties=False)
execution_page_fields={**execution_export_fields,"items":{"type":"array","items":ref("ExecutionLeaseRecord"),"maxItems":200},"next_cursor":nullable(S)}
schemas["ExecutionReportPage"]=obj(execution_page_fields,list(execution_page_fields),additionalProperties=False)

schemas["AdminTrainingSnapshot"]=obj({"available":B,"local_only":B,"production_eligible":{"type":"boolean","const":False},"routing":ANY,"profiles":arr(ANY),"warm_cells":arr(obj({"release_id":S,"port":{"type":"integer","minimum":18200,"maximum":18209}},["release_id","port"])),"releases":arr(ANY)},["available","local_only","production_eligible","routing","profiles","warm_cells","releases"])
schemas["AdminOverview"]["properties"]["training"]=ref("AdminTrainingSnapshot")
schemas["WriterPromotion"]=obj({"active_cell":{"type":"string","minLength":1,"maxLength":80,"pattern":"^[a-zA-Z0-9_.-]+$"},"expected_epoch":{"type":"integer","minimum":1},"minutes":{"type":"integer","minimum":1,"maximum":60,"default":5}},["active_cell","expected_epoch"],additionalProperties=False)
schemas["WriterState"]=obj({"active_cell":S,"epoch":{"type":"integer","minimum":1},"lease_until":DT,"valid":B,"updated_at":DT},["active_cell","epoch","lease_until"])
schemas["AdminBillingEvent"]=obj({"event_id":{"type":"string","minLength":1,"maxLength":128,"pattern":"^[A-Za-z0-9_-]+$"},"transaction_id":{"type":"string","minLength":1,"maxLength":160},"version":{"type":"integer","minimum":1,"maximum":2147483647},"state":enum(["pending","verified","grace","expired","refunded","revoked","failed"])},["event_id","transaction_id","version","state"],additionalProperties=False)
schemas["Purchase"]["properties"]["version"]=I
schemas["AdminPurchaseList"]=obj({"items":arr(ref("Purchase")),"next_cursor":nullable(S),"local_only":{"type":"boolean","const":True}},["items","next_cursor","local_only"])
schemas["AdminBillingResult"]=obj({"accepted":B,"duplicate":B,"stale":B,"purchase":ref("Purchase"),"local_only":{"type":"boolean","const":True},"vendor_verified":{"type":"boolean","const":False}},["accepted","local_only","vendor_verified"])
schemas["SupportDiagnostics"]=obj({"workspace_id":S,"jobs":arr(obj({"state":enum(STATES),"charge_state":enum(["reserved","settled","released"]),"jobs":I},["state","charge_state","jobs"])),"redacted":{"type":"boolean","const":True},"prompts_included":{"type":"boolean","const":False},"media_included":{"type":"boolean","const":False},"payment_details_included":{"type":"boolean","const":False}},["workspace_id","jobs","redacted","prompts_included","media_included","payment_details_included"])

schemas["PushRegistrationRequest"]["allOf"]=[{"if":{"properties":{"platform":{"const":"ios"}},"required":["platform"]},"then":{"properties":{"token":{"type":"string","pattern":"^(?:[0-9a-fA-F]{2}){16,256}$"}}},"else":{"properties":{"token":{"type":"string","minLength":16,"maxLength":4096,"pattern":"^[!-~]+$"}}}}]

schemas.update({
 "SafetyCase": obj({
     "id":S,"workspace_id":S,"job_id":nullable(S),"asset_id":nullable(S),
     "phase":enum(["input","output","upload"]),
     "status":enum(["allow","review","block","released","appealed","cancelled","expired"]),
     "created_at":DT,"updated_at":DT,"expires_at":DT,"recheckable":B,
     "rechecked":B,"original_case_id":S,"duplicate":B},
     ["id","workspace_id","job_id","asset_id","phase","status","created_at","updated_at","expires_at"]),
 "SafetyRecheckRequest": obj({},additionalProperties=False),
 "SafetyAppealRequest": obj({"reason":{"type":"string","minLength":10,"maxLength":2000}},["reason"],additionalProperties=False),
})

schemas['PreparationDescriptor']=obj({'available':B,'profile_id':enum(['qwen35-9b-plain-v1','flux-klein-pair-v1','qwen38-27b-64k-bf16-v1','flux-klein-base-v1','flux-klein-reference-v1','acestep15-song-v1','kandinsky6-lite-video-v1','kandinsky6-native720-v1','wan22-performer-v1','ltx25-audio-v1','ltx25-story-v1','wan22-ti2v-story-v1']),'estimated_wait_seconds':I,'max_wait_seconds':I},['available','profile_id','estimated_wait_seconds','max_wait_seconds'],additionalProperties=False)
schemas['PreparationError']=obj({'code':S,'message':S},['code','message'],additionalProperties=False)
schemas['ModelPreparation']=obj({'schema_version':enum(['1.0.0']),'id':S,'workspace_id':S,'capability_id':enum(['text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16','image-flux-klein','image-flux-klein-edit','song-acestep15','video-kandinsky6-lite','video-kandinsky-native720','video-wan22-performer','video-ltx25-audio','video-ltx25','video-wan22']),'profile_id':S,'state':enum(['queued','preparing','ready','failed','uncertain','expired']),'created_at':DT,'expires_at':DT,'ready_until':nullable(DT),'error':nullable(ref('PreparationError')),'generation_calls':{'type':'integer','const':0},'credits_reserved':{'type':'integer','const':0}},['schema_version','id','workspace_id','capability_id','profile_id','state','created_at','expires_at','ready_until','error','generation_calls','credits_reserved'],additionalProperties=False)
schemas['ModelPreparationCreate']=obj({'capability_id':enum(['text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16','image-flux-klein','image-flux-klein-edit','song-acestep15','video-kandinsky6-lite','video-kandinsky-native720','video-wan22-performer','video-ltx25-audio','video-ltx25','video-wan22'])},['capability_id'],additionalProperties=False)
schemas['Capability']['properties']['preparation']=ref('PreparationDescriptor')

_video_cue=enum(['subject_scene','action_motion_or_still'])
schemas['VideoPromptAnalysisRequest']=obj({
    'prompt':{'type':'string','maxLength':32000},
    'has_reference':{'type':'boolean','default':False},
    'has_master':{'type':'boolean','default':False}},['prompt'],additionalProperties=False)
schemas['VideoPromptDefault']=obj({
    'cue':_video_cue,'text':{'type':'string','minLength':1,'maxLength':256},
    'label':{'type':'string','minLength':1,'maxLength':80}},['cue','text','label'],additionalProperties=False)
schemas['VideoPromptSelectedSources']=obj({'reference':B,'master':B},['reference','master'],additionalProperties=False)
schemas['VideoPromptGuidance']=obj({
    'schema_version':enum(['video-prompt-guidance-v1']),
    'analysis_method':enum(['deterministic-cues-v1']),
    'sufficient':B,
    'missing_cues':{**arr(_video_cue),'maxItems':2,'uniqueItems':True},
    'guidelines':{**arr({'type':'string','minLength':1,'maxLength':256}),'minItems':4,'maxItems':4},
    'suggested_prompt':{'type':'string','maxLength':32768},
    'added_defaults':{**arr(ref('VideoPromptDefault')),'maxItems':2},
    'original_prompt_preserved':{'type':'boolean','const':True},
    'requires_user_approval':B,'selected_sources':ref('VideoPromptSelectedSources'),
    'quality_qualified':{'type':'boolean','const':False}},
    ['schema_version','analysis_method','sufficient','missing_cues','guidelines','suggested_prompt',
     'added_defaults','original_prompt_preserved','requires_user_approval','selected_sources','quality_qualified'],
    additionalProperties=False)
schemas['VideoPromptGuidance']['allOf']=[
    {'if':{'properties':{'sufficient':{'const':True}}},
     'then':{'properties':{'missing_cues':{'maxItems':0},'added_defaults':{'maxItems':0},'requires_user_approval':{'const':False}}},
     'else':{'properties':{'missing_cues':{'minItems':1},'added_defaults':{'minItems':1},'requires_user_approval':{'const':True}}}},
    *[{'if':{'properties':{'missing_cues':{'const':cues}}},
       'then':{'properties':{'added_defaults':{'minItems':len(cues),'maxItems':len(cues),
           'prefixItems':[{'properties':{'cue':{'const':cue}}}for cue in cues]}}}}
      for cues in (['subject_scene'],['action_motion_or_still'],['subject_scene','action_motion_or_still'])],
    {'properties':{'missing_cues':{'enum':[[],['subject_scene'],['action_motion_or_still'],['subject_scene','action_motion_or_still']]}}},
]

# Durable research-grounded pre-generation video planning.
from services.api.video_planning_protocol import CONTEXT_SCHEMA,CRITIC_SCHEMA
H={'type':'string','pattern':'^[a-f0-9]{64}$'}
VSTR=lambda n:{'type':'string','minLength':1,'maxLength':n}
schemas['VideoPlanningContext']=CONTEXT_SCHEMA
schemas['VideoPlanningCritic']=CRITIC_SCHEMA
schemas['VideoPlanningSource']=obj({'id':S,'url':{'type':'string','format':'uri'},'title':VSTR(400),'captured_at':DT,'expires_at':DT,'license':VSTR(400),'source_kind':enum(['primary','encyclopedia'])},['id','url','title','captured_at','expires_at','license','source_kind'],additionalProperties=False)
schemas['VideoPlanningFact']=obj({'id':S,'source_id':S,'quote':VSTR(1200),'quote_sha256':H},['id','source_id','quote','quote_sha256'],additionalProperties=False)
schemas['VideoPlanningScene']=obj({'index':I,'duration_seconds':{'type':'integer','minimum':1,'maximum':5},'description':VSTR(700),'fact_ids':arr(S),'creative_choice_ids':arr(S)},['index','duration_seconds','description','fact_ids','creative_choice_ids'],additionalProperties=False)
schemas['VideoGroundedProposal']=obj({'schema_version':enum(['video-grounded-proposal-v1']),'original_prompt':VSTR(32000),'context':ref('VideoPlanningContext'),'verified_facts':arr(ref('VideoPlanningFact')),'sources':arr(ref('VideoPlanningSource')),'corrections':arr(obj({'original_text':VSTR(400),'replacement_fact_id':S,'explanation':VSTR(300)},['original_text','replacement_fact_id','explanation'],additionalProperties=False)),'creative_choices':arr(obj({'id':S,'text':VSTR(240)},['id','text'],additionalProperties=False)),'scenes':arr(ref('VideoPlanningScene')),'compiled_prompt':VSTR(2000),'grounding_sha256':H,'proposal_sha256':H,'requires_user_approval':{'const':True,'type':'boolean'},'quality_qualified':{'const':False,'type':'boolean'},'unresolved_questions':arr(S)},['schema_version','original_prompt','context','verified_facts','sources','corrections','creative_choices','scenes','compiled_prompt','grounding_sha256','proposal_sha256','requires_user_approval','quality_qualified','unresolved_questions'],additionalProperties=False)
schemas['VideoPlanCreate']=obj({'prompt':VSTR(2000),'capability_id':enum(['video-wan22','video-ltx25']),'parameters':ANY,'project_id':S,'reference_asset_id':S,'master_asset_id':S,'master_offset_ms':I},['prompt','capability_id'],additionalProperties=False)
from services.workers.media.native.story_video_spec import output_formats as video_output_formats
_video_formats=video_output_formats()
schemas['VideoOutputFormat']=obj({
    'resolution':enum(['480p','720p','1080p']), 'aspect_ratio':enum(['16:9','9:16']),
    **{key:{'type':'integer','enum':sorted({row[key]for row in _video_formats})}
       for key in ('width','height','native_width','native_height','crop_x','crop_y')}
},list(_video_formats[0]),additionalProperties=False,
    oneOf=[{'properties':{key:{'const':value}for key,value in row.items()}}for row in _video_formats])
schemas['ArtifactManifest']['properties'].update(
    resolution=enum(['480p','720p','1080p']),aspect_ratio=enum(['16:9','9:16']),
    native_width=I,native_height=I,crop_x=I,crop_y=I,
    output_geometry_policy=enum(['native-64-grid-center-crop-no-rescale']))
schemas['VideoPlanApprove']=obj({'prompt':VSTR(2000),'draft_sha256':H},['prompt','draft_sha256'],additionalProperties=False)
schemas['VideoPlanStage']=obj({'id':S,'agent':S,'label':S,'status':enum(['pending','running','completed','failed','blocked']),'summary':S},['id','agent','label','status','summary'],additionalProperties=False)
schemas['VideoPlanBudget']=obj({'max_model_calls':{'type':'integer','const':6},'model_calls_used':{'type':'integer','minimum':0,'maximum':6},'max_credits':{'type':'integer','const':120},'charged_credits':I,'reserved_credits':I,'source_pages_limit':{'type':'integer','const':3}},['max_model_calls','model_calls_used','max_credits','charged_credits','reserved_credits','source_pages_limit'],additionalProperties=False)
schemas['VideoPlan']=obj({'schema_version':enum(['video-plan-v1']),'id':S,'workspace_id':S,'project_id':S,'capability_id':enum(['video-wan22','video-ltx25']),'duration_seconds':{'type':'integer','minimum':1,'maximum':30},'original_prompt':VSTR(2000),'draft_sha256':H,'created_at':DT,'expires_at':DT,'state':enum(['queued','resolving','researching','planning','critiquing','repairing','ready','blocked','failed','uncertain','approved','expired','cancelled']),'proposal':nullable(ref('VideoGroundedProposal')),'critic':nullable(ref('VideoPlanningCritic')),'stages':arr(ref('VideoPlanStage')),'budget':ref('VideoPlanBudget'),'error':nullable(ref('PreparationError')),'approved_prompt':nullable(VSTR(2000)),'approval_id':nullable(S),'approved_at':nullable(DT),'quality_qualified':{'type':'boolean','const':False}},['schema_version','id','workspace_id','project_id','capability_id','duration_seconds','original_prompt','draft_sha256','created_at','expires_at','state','proposal','critic','stages','budget','error','approved_prompt','approval_id','approved_at','quality_qualified'],additionalProperties=False)
schemas['VideoPlanningReceipt']=obj({'id':S,'approval_id':S,'original_prompt':VSTR(2000),'approved_prompt':VSTR(2000),'proposal_sha256':H,'grounding_sha256':H,'approved_at':DT,'expires_at':DT,'source_urls':arr(S),'quality_qualified':{'const':False,'type':'boolean'}},['id','approval_id','original_prompt','approved_prompt','proposal_sha256','grounding_sha256','approved_at','expires_at','source_urls','quality_qualified'],additionalProperties=False)
schemas['VideoPlan']['properties']['output_format']=ref('VideoOutputFormat')
schemas['QuoteRequest']['properties'].update(video_plan_id=S,video_approval_id=S)

# Personal conversations retain user-authored messages independently from output expiry.
schemas['ChatFeature']=obj({'enabled':B,'version':S},['enabled','version'])
schemas['Capabilities']['properties']['chat']=ref('ChatFeature')
schemas['ChatSummary']=obj({'id':S,'workspace_id':S,'user_id':S,'project_id':nullable(S),'title':{'type':'string','minLength':1,'maxLength':160},'title_source':enum(['automatic','custom']),'created_at':DT,'updated_at':DT,'last_used_at':DT,'memory_tier':enum(['short_term','intermediate','long_term']),'turn_count':I,'revision':I},['id','workspace_id','user_id','project_id','title','title_source','created_at','updated_at','last_used_at','memory_tier','turn_count','revision'])
schemas['ChatTurn']=obj({'id':S,'ordinal':I,'prompt':S,'mode':enum(['text','music','image','video','research']),'capability_id':nullable(S),'job_id':nullable(S),'created_at':DT,'content_state':enum(['available','expired','removed'])},['id','ordinal','prompt','mode','capability_id','job_id','created_at','content_state'])
schemas['ChatDetail']=obj({'chat':ref('ChatSummary'),'turns':arr(ref('ChatTurn'))},['chat','turns'])
schemas['ChatList']=obj({'items':arr(ref('ChatSummary')),'next_cursor':nullable(S),'policy':ANY},['items','next_cursor','policy'])
schemas['ChatCreate']=obj({'project_id':S},[],additionalProperties=False)
schemas['ChatRename']=obj({'title':{'type':'string','minLength':1,'maxLength':160}},['title'],additionalProperties=False)
schemas['ChatTurnCreate']=obj({'prompt':{'type':'string','minLength':1,'maxLength':262144},'mode':enum(['text','music','image','video','research']),'capability_id':nullable(S)},['prompt','mode'],additionalProperties=False)
schemas['ChatTurnReceipt']=obj({'chat':ref('ChatSummary'),'turn':ref('ChatTurn')},['chat','turn'])
schemas['ChatDeleted']=obj({'id':S,'deleted':B},['id','deleted'])
schemas['ChatQuoteMetadata']=obj({'chat_id':S,'turn_id':S,'prompt_sha256':S,'request_sha256':S,'context':ANY},['chat_id','turn_id','prompt_sha256'])
schemas['QuoteRequest']['properties'].update(chat_id=S,chat_turn_id=S)
schemas['Quote']['properties'].update(chat=ref('ChatQuoteMetadata'),chat_context_expires_at=DT,private_chat_ids={'type':'array','items':S,'minItems':1,'maxItems':32,'uniqueItems':True},private_source_job_ids={'type':'array','items':S,'minItems':1,'maxItems':64,'uniqueItems':True})
schemas['Job']['properties'].update(chat_id=S,chat_turn_id=S,chat_context_expires_at=DT)
schemas['VideoPlanCreate']['properties'].update(chat_id=S,chat_turn_id=S)

schemas['Quote']['properties']['video_planning']=ref('VideoPlanningReceipt')

paths = {}
def operation(path, method, name, response=None, request=None, *, scoped=True, status=200, description="", params=()):
    parameters = list(params)
    if scoped:
        parameters.append({"$ref": "#/components/parameters/WorkspaceId"})
    for part in path.split("/"):
        if part.startswith("{"):
            parameters.append({"name": part[1:-1], "in": "path", "required": True, "schema": S})
    if method in ["post", "patch", "put", "delete"]:
        parameters.append({"$ref": "#/components/parameters/CsrfToken"})
    responses = {str(status): {"description": "Success", **({"content": {"application/json": {"schema": ref(response)}}} if response else {})}}
    for code in [401, 402, 403, 404, 409, 410, 413, 422, 429, 503]:
        responses[str(code)] = {"description": {401: "Authentication required", 402: "Insufficient eligible credits", 403: "Forbidden", 404: "Resource unavailable", 409: "Conflict or stale quote", 410: "Expired resource or event cursor", 413:"Bounded transfer or object count exceeded", 422: "Incompatible input", 429: "Quota or overload; honor Retry-After", 503: "Unqualified dependency"}[code], "content": {"application/json": {"schema": ref("ErrorResponse")}}}
    op = {"operationId": name, "description": description, "parameters": parameters, "responses": responses, "security": [{"SessionCookie": []}, {"BearerSession": []}]}
    if request: op["requestBody"] = {"required": True, "content": {"application/json": {"schema": ref(request)}}}
    paths.setdefault(path, {})[method] = op

operation("/v1/auth/dev-session", "post", "createDevSession", "Session", "DevSessionRequest", scoped=False, description="CPU-dev fixture identity only. Disabled outside explicit fixture profile.")
paths["/v1/auth/dev-session"]["post"]["security"] = []
operation("/v1/me", "get", "getSession", "SessionSnapshot", scoped=False)
operation("/v1/auth/logout", "post", "logout", scoped=False, status=204)
operation("/v1/workspaces", "get", "listWorkspaces", "WorkspaceList", scoped=False)
operation("/v1/capabilities", "get", "listCapabilities", "Capabilities")
operation('/v1/video-prompts/analyze','post','analyzeVideoPrompt','VideoPromptGuidance','VideoPromptAnalysisRequest',scoped=False,
          description='Authenticated read-only video prompt guidance before preparation or quotes. Requires a meaningful subject/scene plus motion or explicit still intent; camera/style are optional. Source flags are advisory only. Suggestions preserve the exact original prompt, label added defaults and require explicit user use/edit approval; never automatically generate from a revision. No quote, model preparation, generation or credit hold is created.')
operation('/v1/model-preparations','post','prepareModel','ModelPreparation','ModelPreparationCreate',status=202,params=[{'name':'Idempotency-Key','in':'header','required':True,'schema':{'type':'string','minLength':16,'maxLength':160}}],description='Authenticated bounded pre-quote readiness request. Same key/body recovers one original intent. No quote, generation, reservation or credit charge; uncertain lifecycle is never automatically replayed.')
operation('/v1/model-preparations/{preparation_id}','get','modelPreparation','ModelPreparation',description='Read only the original workspace preparation state. Ready never submits a creation automatically.')

pageparams = [{"name": "cursor", "in": "query", "schema": S}, {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50}}]
operation("/v1/projects", "get", "listProjects", "ProjectList", params=[*pageparams,{"name":"include_archived","in":"query","schema":{"type":"boolean","default":False}}])
operation("/v1/projects", "post", "createProject", "Project", "ProjectCreate", status=201)
operation("/v1/projects/{project_id}", "get", "getProject", "Project")
operation("/v1/projects/{project_id}", "patch", "updateProject", "Project", "ProjectCreate")
operation("/v1/projects/{project_id}", "delete", "deleteProject", status=204)
operation("/v1/projects/{project_id}/archive", "post", "archiveProject", "Project", "ArchiveProjectRequest")
operation("/v1/projects/{ident}/branches", "post", "branchProject", "ProjectBranch", "ProjectBranchRequest",status=201,description="Copy an authorized retained revision and exact ready asset bytes within the same workspace; remap timeline references and preserve origin/expiry. No generation or credit charge. The initial bound is100 assets/256MiB/120seconds.")
operation("/v1/projects/{project_id}/assets", "get", "listProjectAssets", "AssetList",params=[{"in":"query","name":"include_unready","required":False,"schema":{"type":"boolean","default":False},"description":"Include metadata-only uploading, scanning and rejected assets in the scoped project."},{"in":"query","name":"cursor","required":False,"schema":{"type":"string","maxLength":2048},"description":"Opaque position bound to this workspace, project and include_unready mode. Invalid or mismatched positions return400 invalid_cursor. Continue while next_cursor is present, including an empty page after safety filtering."},{"in":"query","name":"limit","required":False,"schema":{"type":"integer","minimum":1,"maximum":100,"default":100}}],description="List authorized retained project assets in created_at descending, id ascending order. A cursor preserves its boundary if the previous asset is removed. Newer insertions do not shift older pages.")
operation("/v1/projects/{project_id}/timeline", "get", "getProjectTimeline", "ProjectTimeline")
operation("/v1/projects/{project_id}/timeline", "put", "updateProjectTimeline", "ProjectTimeline", "TimelineUpdate")
operation("/v1/projects/{project_id}/exports/quote", "post", "createExportQuote", "Quote", "ExportQuoteRequest", status=201)
operation("/v1/assets/uploads", "post", "reserveUpload", "UploadReservation", "UploadRequest", status=201)
operation("/v1/assets/uploads", "get", "listPendingUploads", "PendingUploadList", params=pageparams)
operation("/v1/assets/{asset_id}", "get", "getAsset", "Asset")
operation("/v1/assets/{asset_id}/complete", "post", "completeUpload", "Asset", "CompleteUploadRequest")
operation('/v1/assets/{asset_id}/reference-copy','post','createReferenceCopy','Asset',description='Create or recover one zero-credit bounded PNG copy of a ready original image upload for native video conditioning. The original remains unchanged; scope, safety, lineage and expiry are preserved. Generated/private-image origins cannot be copied by this endpoint. No model loading, quote or generation is admitted.')
operation('/v1/assets/{asset_id}/image-reference-copy','post','createImageReferenceCopy','Asset',description='Create or recover one zero-credit PNG reference for native single-image editing. Normalize JPEG display orientation, proportionally resize to at most 1024 pixels per side, then center crop at most 31 pixels per side to the required 32-pixel grid. Preserve the original upload, scope, safety, source lineage and expiry. Original uploads only; no model loading, quote or generation is admitted.')
paths["/v1/assets/{asset_id}/complete"]["post"]["requestBody"]["required"]=False
operation("/v1/assets/{asset_id}/parts", "get", "listUploadParts", "UploadParts")
operation("/v1/assets/{asset_id}/parts/{part_number}/url", "post", "createPartUploadURL", "PartURL")
operation("/v1/assets/{asset_id}/abort", "post", "abortUpload", "AbortUpload")
operation("/v1/assets/{asset_id}/download", "get", "getAssetDownload", "AssetDownload")
operation("/v1/assets/{asset_id}", "delete", "deleteAsset", status=204)
operation('/v1/video-plans','post','createVideoPlan','VideoPlan','VideoPlanCreate',status=202,params=({'name':'Idempotency-Key','in':'header','required':True,'schema':S},),description='Resolve context and capture approved sources using up to6 ordinary admitted native text passes. At most one planner repair and one explicit edited-prompt critic. No video preparation, quote or generation until approval.')
operation('/v1/video-plans/{id}','get','getVideoPlan','VideoPlan')
operation('/v1/video-plans/{id}/approve','post','approveVideoPlan','VideoPlan','VideoPlanApprove',description='Approve the exact current proposal or request its single bounded edited-prompt check. Only approved state authorizes generation.')
operation('/v1/video-plans/{id}/cancel','post','cancelVideoPlan','VideoPlan')
operation('/v1/chats','post','createChat','ChatSummary','ChatCreate',status=201,params=({'name':'Idempotency-Key','in':'header','required':True,'schema':S},))
operation('/v1/chats','get','listChats','ChatList',params=({'name':'limit','in':'query','schema':{'type':'integer','minimum':1,'maximum':100}},{'name':'cursor','in':'query','schema':S}))
operation('/v1/chats/{id}','get','getChat','ChatDetail',params=({'name':'id','in':'path','required':True,'schema':S},))
operation('/v1/chats/{id}/open','post','openChat','ChatDetail',params=({'name':'id','in':'path','required':True,'schema':S},),description='Explicit use rehydrates the conversation and advances its least-recently-used timestamp. Listing and polling do not.')
operation('/v1/chats/{id}','patch','renameChat','ChatSummary','ChatRename',params=({'name':'id','in':'path','required':True,'schema':S},))
operation('/v1/chats/{id}','delete','deleteChat','ChatDeleted',params=({'name':'id','in':'path','required':True,'schema':S},))
operation('/v1/chats/{id}/turns','post','appendChatTurn','ChatTurnReceipt','ChatTurnCreate',status=201,params=({'name':'id','in':'path','required':True,'schema':S},{'name':'Idempotency-Key','in':'header','required':True,'schema':S}))
operation("/v1/quotes", "post", "createQuote", "Quote", "QuoteRequest", status=201, description="Read-only quote; never reserves credits. Auto resolves eligible first-party task/difficulty routes, while an explicit ID remains exact. Freeze input, route, release, terms and price. Clients may quote internally behind one Create action; changed visible terms require another deliberate Create action, never silent submission. Reuse an accepted quote and submission key after an ambiguous response.")
operation("/v1/jobs", "post", "createJob", "Job", "JobCreate", status=201, params=[{"name": "Idempotency-Key", "in": "header", "required": True, "schema": {"type": "string", "minLength": 1, "maxLength": 128}}], description="Atomic entitlement recheck, eligible lot lock, reservation, durable job and outbox. Replayed identical key returns original job; changed body returns 409.")
operation("/v1/jobs", "get", "listJobs", "JobList", params=pageparams)
operation("/v1/jobs/{job_id}", "get", "getJob", "Job")
operation("/v1/jobs/{job_id}/draft", "get", "getJobDraft", "JobDraft", description="Scoped retained original text/research inputs for a new draft. Requires a current creating role and eligible source project. No quote, submission key or consent is reused. A later fresh quote carries immutable parent_job_id and rechecks source eligibility before admission.")
operation("/v1/jobs/{job_id}/cancel", "post", "cancelJob", "Job")
operation("/v1/jobs/{job_id}/stop", "post", "stopText", "Job", description="Explicit text stop persists validated saved partial text. Cancellation is a separate operation.")
operation("/v1/jobs/{job_id}/events", "get", "streamJobEvents", "JobEvent", params=[{"name": "Last-Event-ID", "in": "header", "schema": S}], description="Authenticated SSE; ID job_id:positive_sequence; monotonic per job; replay then live events. Duplicate IDs are ignored by clients. Heartbeat comments every 15 seconds. 410 replay_gap requires GET canonical snapshot then reconnect from event_cursor. Disconnect never cancels work. Poll GET /jobs/{id} when streaming unavailable.")
paths["/v1/jobs/{job_id}/events"]["get"]["responses"]["200"]["content"] = {"text/event-stream": {"schema": {"type": "string"}, "example": "id: job_fixture:1\nevent: state\ndata: {\"id\":\"job_fixture:1\",\"job_id\":\"job_fixture\",\"sequence\":1,\"type\":\"state\",\"data\":{\"state\":\"queued\"},\"created_at\":\"2026-11-14T20:00:00Z\"}\n\n"}}
operation("/v1/billing/credits", "get", "getCredits", "Credits")
operation("/v1/purchases", "get", "listPurchases", "PurchaseList")
operation("/v1/purchases/verify", "post", "verifyPurchase", "Purchase", "PurchaseVerifyRequest")
operation("/webhooks/{channel}", "post", "acceptWebhook", "WebhookAck", scoped=False, description="Channel-specific authenticated signature and replay-window verification; durable inbox dedupe before value grant. Live adapters fail closed until configured.")
paths["/webhooks/{channel}"]["post"]["security"] = []
operation("/v1/push/config", "get", "getPushConfiguration", "PushConfiguration", scoped=False)
paths["/v1/push/config"]["get"]["security"]=[]
operation("/v1/push/installations", "post", "registerPushInstallation", "PushRegistration", "PushRegistrationRequest", scoped=False, description="Explicit OS permission and current account/workspace consent; monotonic intent revisions bind one opaque device installation. Tokens and device secrets are write-only.")
operation("/v1/push/installations/{ident}/revoke", "post", "revokePushBinding", request="PushRevokeRequest", scoped=False, status=204, description="Secret-bound revocation survives logout; it can revoke only its installation/binding or selected workspace. No user session required.")
paths["/v1/push/installations/{ident}/revoke"]["post"]["security"]=[]
operation("/v1/push/installations/{ident}", "delete", "deleteOwnedPushInstallation", scoped=False, status=204)
operation("/v1/account/export", "get", "exportAccount", "AccountExport",scoped=False,description="Authenticated recent step-up exports currently authorized retained content, project history, own jobs/accepted terms/events and ready asset manifests. training_opt_in remains false. archive_url downloads original bytes separately.")
operation("/v1/account/export/archive", "get", "exportAccountArchive", scoped=False,params=[{"name":"workspace_id","in":"query","schema":S},{"name":"project_id","in":"query","schema":S}],description="Authenticated recent step-up returns a private no-store ZIP with account.json and original authorized unexpired asset bytes.512MiB,1000assets/section,120seconds; optional workspace/project filters. Memory scratch is removed after response or bounded crash cleanup.")
paths["/v1/account/export/archive"]["get"]["responses"]["200"]["content"]={"application/zip":{"schema":{"type":"string","format":"binary"}}}
operation("/v1/account", "delete", "deleteAccount", scoped=False, status=204)

operation("/v1/admin/overview","get","adminOverview","AdminOverview",scoped=False)
for _native_schema in ("Capability","Quote"):
    schemas[_native_schema]["properties"]["native_private_pins"]=ANY
schemas["NativeTrainingOverview"]=obj({"profiles":arr(ANY),"datasets":arr(ANY),"runs":arr(ANY),"releases":arr(ANY),"training_paused":B},["profiles","datasets","runs","releases","training_paused"])
operation("/v1/admin/native-training","get","nativeTrainingOverview","NativeTrainingOverview")
operation("/v1/admin/actions","post","adminActionCreate","AdminActionDTO","AdminActionCreate",scoped=False,status=202,params=[{"in":"header","name":"Idempotency-Key","required":True,"schema":{"type":"string","minLength":1,"maxLength":128}}])
operation("/v1/admin/actions/{ident}","get","adminActionStatus","AdminActionDTO",scoped=False)
operation("/v1/admin/actions/{ident}/cancel","post","adminActionCancel","AdminActionDTO",scoped=False)
operation("/v1/admin/actions/{ident}/execution-report","get","adminExecutionReportPage","ExecutionReportPage",scoped=False,params=[{"in":"query","name":"limit","schema":{"type":"integer","minimum":1,"maximum":200,"default":100}},{"in":"query","name":"cursor","schema":S}])
operation("/v1/admin/actions/{ident}/execution-report/export","get","adminExecutionReportExport","ExecutionReportExport",scoped=False)

operation("/v1/admin/writer","get","adminWriter","WriterState",scoped=False)
operation("/v1/admin/writer/promote","post","adminWriterPromote","WriterState","WriterPromotion",scoped=False)
operation("/v1/admin/billing/purchases","get","adminPurchases","AdminPurchaseList",scoped=False,params=[{"in":"query","name":"workspace_id","required":True,"schema":S}])
operation("/v1/admin/billing/events","post","adminBillingEvent","AdminBillingResult","AdminBillingEvent",scoped=False)
operation("/v1/admin/support/{workspace_id}/diagnostics","get","adminSupportDiagnostics","SupportDiagnostics",scoped=False)

operation("/v1/safety/cases/{ident}","get","safetyCase","SafetyCase")
operation("/v1/safety/cases/{ident}/appeal","post","appealSafetyCase","SafetyCase","SafetyAppealRequest")
operation("/v1/safety/cases/{ident}/recheck","post","recheckSafetyCase","SafetyCase","SafetyRecheckRequest",
          description="Rescan only the existing retained output under current policy. Does not create a job, reserve more credits or start another generation. Server recheckable determines eligibility; manual review and original expiry are preserved.")
for safety_path in ("/v1/safety/cases/{ident}/appeal","/v1/safety/cases/{ident}/recheck"):
    for status in ("410","503"):
        paths[safety_path]["post"]["responses"][status]={"description":"Expired safety case" if status=="410" else "Safety publication service unavailable", "content":{"application/json":{"schema":ref("ErrorResponse")}}}

openapi = {"openapi": "3.1.0", "info": {"title": "Tulshe API", "version": VERSION, "description": "Versioned local development baseline. Qualification is explicit per capability; fixture passes carry no production evidence."}, "servers": [{"url": "http://localhost:8000"}], "paths": paths, "components": {"schemas": schemas, "parameters": {"WorkspaceId": {"name": "X-Workspace-ID", "in": "header", "required": True, "schema": S}, "CsrfToken": {"name": "X-CSRF-Token", "in": "header", "required": False, "schema": S, "description": "Required for cookie-authenticated mutations; Bearer sessions are not cookie authenticated."}}, "securitySchemes": {"SessionCookie": {"type": "apiKey", "in": "cookie", "name": "tulshe_session"}, "BearerSession": {"type": "http", "scheme": "bearer"}}}}

def jsontext(value): return json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n"

def language_type(schema, lang):
    if "$ref" in schema: return schema["$ref"].rsplit("/", 1)[1]
    if "anyOf" in schema:
        base = next(s for s in schema["anyOf"] if s.get("type") != "null")
        return language_type(base, lang) + {"ts": " | null", "swift": "?", "kotlin": "?"}[lang]
    t = schema.get("type")
    if lang == "ts" and "enum" in schema: return " | ".join(json.dumps(x) for x in schema["enum"])
    if t=="object" and isinstance(schema.get("additionalProperties"),dict):
        child=language_type(schema["additionalProperties"],lang)
        return {"ts":f"Record<string, {child}>","swift":f"[String: {child}]","kotlin":f"Map<String, {child}>"}[lang]
    if t == "array":
        child = language_type(schema["items"], lang)
        return {"ts": f"Array<{child}>", "swift": f"[{child}]", "kotlin": f"List<{child}>"}[lang]
    return {"string": {"ts": "string", "swift": "String", "kotlin": "String"}, "integer": {"ts": "number", "swift": "Int64", "kotlin": "Long"}, "number": {"ts": "number", "swift": "Double", "kotlin": "Double"}, "boolean": {"ts": "boolean", "swift": "Bool", "kotlin": "Boolean"}, "object": {"ts": "Record<string, unknown>", "swift": "[String: JSONValue]", "kotlin": "Map<String, JsonElement>"}, "null": {"ts": "null", "swift": "JSONValue", "kotlin": "JsonElement"}}.get(t, {"ts": "unknown", "swift": "JSONValue", "kotlin": "JsonElement"})[lang]

def generated_ts():
    out = ["// Generated by tools/contracts.py; do not edit.", f"export const schemaVersion = '{VERSION}' as const;", "export type JobMode = " + " | ".join(repr(x) for x in JOB_MODES) + ";", "export type JobState = " + " | ".join(repr(x) for x in STATES) + ";"]
    for name, schema in schemas.items():
        out.append(f"export interface {name} {{")
        if name=="FixedJSONValue":out.append("  [key: string]: unknown;")
        for field, spec in schema["properties"].items():
            out.append(f"  {field}{'' if field in schema['required'] else '?'}: {language_type(spec, 'ts')};")
        out.append("}")
    out.extend(["", "export class TulsheApiError extends Error {", "  constructor(public status: number, public detail: ErrorDetail) { super(detail.message); }", "}", "export class TulsheClient {", "  constructor(public baseUrl = '', public workspaceId = '', public csrfToken = '', public token = '') {}", "  async request<T>(path: string, options: RequestInit = {}): Promise<T> {", "    const headers = new Headers(options.headers);", "    if (this.workspaceId) headers.set('X-Workspace-ID', this.workspaceId);", "    if (this.csrfToken) headers.set('X-CSRF-Token', this.csrfToken);", "    if (this.token) headers.set('Authorization', `Bearer ${this.token}`);", "    if (options.body) headers.set('Content-Type', 'application/json');", "    const response = await fetch(this.baseUrl + path, {...options, headers, credentials: 'include'});", "    if (!response.ok) {", "      const body = await response.json().catch(() => ({error:{code:'HTTP_ERROR',message:response.statusText}}));", "      throw new TulsheApiError(response.status, body.error ?? {code:'HTTP_ERROR', message:response.statusText});", "    }", "    return response.status === 204 ? undefined as T : response.json();", "  }", "  createDevSession(user_id: DevSessionRequest['user_id']) { return this.request<Session>('/v1/auth/dev-session', {method:'POST', body:JSON.stringify({user_id})}); }", "  capabilities() { return this.request<Capabilities>('/v1/capabilities'); }", "  projects() { return this.request<ProjectList>('/v1/projects'); }", "  createProject(input: ProjectCreate) { return this.request<Project>('/v1/projects', {method:'POST', body:JSON.stringify(input)}); }", "  quote(input: QuoteRequest) { return this.request<Quote>('/v1/quotes', {method:'POST', body:JSON.stringify(input)}); }", "  submit(quote_id: string, idempotencyKey: string) { return this.request<Job>('/v1/jobs', {method:'POST', headers:{'Idempotency-Key':idempotencyKey}, body:JSON.stringify({quote_id})}); }", "  job(id: string) { return this.request<Job>(`/v1/jobs/${encodeURIComponent(id)}`); }", "  credits() { return this.request<Credits>('/v1/billing/credits'); }", "}"])
    out.insert(len(out)-1,"  analyzeVideoPrompt(input: VideoPromptAnalysisRequest) { return this.request<VideoPromptGuidance>('/v1/video-prompts/analyze', {method:'POST', body:JSON.stringify(input)}); }")
    out.insert(len(out)-1,"  createVideoPlan(input:VideoPlanCreate,key:string) { return this.request<VideoPlan>('/v1/video-plans',{method:'POST',headers:{'Idempotency-Key':key},body:JSON.stringify(input)}); }")
    out.insert(len(out)-1,"  videoPlan(id:string) { return this.request<VideoPlan>(`/v1/video-plans/${encodeURIComponent(id)}`); }")
    out.insert(len(out)-1,"  approveVideoPlan(id:string,input:VideoPlanApprove) { return this.request<VideoPlan>(`/v1/video-plans/${encodeURIComponent(id)}/approve`,{method:'POST',body:JSON.stringify(input)}); }")
    out.insert(len(out)-1,"  cancelVideoPlan(id:string) { return this.request<VideoPlan>(`/v1/video-plans/${encodeURIComponent(id)}/cancel`,{method:'POST'}); }")

    return "\n".join(out) + "\n"

SWIFT_JSON = '''public enum JSONValue: Codable, Sendable, Equatable {
    case string(String), integer(Int64), number(Double), bool(Bool), object([String: JSONValue]), array([JSONValue]), null
    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(Int64.self) { self = .integer(v) }
        else if let v = try? c.decode(Double.self) { self = .number(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([String: JSONValue].self) { self = .object(v) }
        else { self = .array(try c.decode([JSONValue].self)) }
    }
    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .string(let v): try c.encode(v)
        case .integer(let v): try c.encode(v)
        case .number(let v): try c.encode(v)
        case .bool(let v): try c.encode(v)
        case .object(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .null: try c.encodeNil()
        }
    }
}
'''
SWIFT_JSON_OBJECT = '''// Preserve arbitrary registered fields without dropping unknown JSON.
public struct FixedJSONValue: Codable, Sendable {
    public let fields: [String: JSONValue]
    public init(fields: [String: JSONValue]) { self.fields = fields }
    public init(answer: String, title: String? = nil, bullets: [String]? = nil) {
        var fields: [String: JSONValue] = ["answer": .string(answer)]
        if let title { fields["title"] = .string(title) }
        if let bullets { fields["bullets"] = .array(bullets.map { .string($0) }) }
        self.fields = fields
    }
    // Legacy conveniences; raw fields remain authoritative for registered formats.
    public var answer: String { if case .string(let value) = fields["answer"] { return value }; return "" }
    public var title: String? { if case .string(let value) = fields["title"] { return value }; return nil }
    public var bullets: [String]? {
        guard case .array(let values) = fields["bullets"] else { return nil }
        var result: [String] = []
        for value in values { guard case .string(let text) = value else { return nil }; result.append(text) }
        return result
    }
    public init(from decoder: Decoder) throws {
        self.fields = try decoder.singleValueContainer().decode([String: JSONValue].self)
    }
    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer(); try container.encode(fields)
    }
}
'''

def generated_swift():
    out = ["// Generated by tools/contracts.py; do not edit.", "import Foundation", SWIFT_JSON]
    for name, schema in schemas.items():
        if name=="FixedJSONValue":
            out.append(SWIFT_JSON_OBJECT)
            continue
        if not schema["properties"] and schema.get("additionalProperties") is False:
            out.extend([f"public struct {name}: Codable, Sendable {{",
                "    public init() {}",
                "    public init(from decoder: Decoder) throws {",
                "        let c = try decoder.singleValueContainer()",
                "        let fields = try c.decode([String: JSONValue].self)",
                "        guard fields.isEmpty else { throw DecodingError.dataCorruptedError(in: c, debugDescription: \"Expected an empty request object\") }",
                "    }", "    public func encode(to encoder: Encoder) throws {",
                "        var c = encoder.singleValueContainer()",
                "        try c.encode([String: JSONValue]())", "    }", "}"])
            continue
        out.append(f"public struct {name}: Codable, Sendable {{")
        for field, spec in schema["properties"].items():
            ty = language_type(spec, "swift")
            if field not in schema["required"] and not ty.endswith("?"): ty += "?"
            out.append(f"    public let `{field}`: {ty}")
        out.append("}")
        # Keep these initializers in an extension so the existing memberwise
        # initializer remains available to clients compiled in the same module.
        # Synthesized Codable uses decode/encodeIfPresent for every Optional,
        # losing the distinction between required-nullable and absent fields.
        out.extend([f"extension {name} {{", "    private enum CodingKeys: String, CodingKey {"])
        for field in schema["properties"]:
            out.append(f"        case `{field}`")
        out.extend(["    }", "    public init(from decoder: Decoder) throws {", "        let c = try decoder.container(keyedBy: CodingKeys.self)"])
        for field, spec in schema["properties"].items():
            ty = language_type(spec, "swift")
            required = field in schema["required"]
            method = "decode" if required else "decodeIfPresent"
            if not required: ty = ty.removesuffix("?")
            out.append(f"        self.`{field}` = try c.{method}({ty}.self, forKey: .`{field}`)")
        out.extend(["    }", "    public func encode(to encoder: Encoder) throws {", "        var c = encoder.container(keyedBy: CodingKeys.self)"])
        for field in schema["properties"]:
            method = "encode" if field in schema["required"] else "encodeIfPresent"
            out.append(f"        try c.{method}(self.`{field}`, forKey: .`{field}`)")
        out.extend(["    }", "}"])
        if name=="TimelineClip":
            # Optional let fields add required memberwise arguments in Swift.
            # An extension overload preserves old source callers while retaining
            # the new full memberwise initializer and explicit Codable fields.
            out.extend(["extension TimelineClip {",
                "    public init(asset_id: String, offset_ms: Int64?, duration_ms: Int64, fade_in_ms: Int64?, fade_out_ms: Int64?) {",
                "        self.asset_id = asset_id", "        self.offset_ms = offset_ms",
                "        self.duration_ms = duration_ms", "        self.fade_in_ms = fade_in_ms",
                "        self.fade_out_ms = fade_out_ms", "        self.framing = nil", "    }", "}"])
        if name=="ConditioningRefs":
            out.extend(["extension ConditioningRefs {",
                "    public init(reference: ConditioningAssetRef?, master: ConditioningAssetRef?, master_offset_ms: Int64?, duration_ms: Int64?) {",
                "        self.reference = reference", "        self.master = master",
                "        self.master_offset_ms = master_offset_ms", "        self.duration_ms = duration_ms",
                "        self.references = nil", "    }", "}"])
        if name=="FixedJSONValue":
            # Optional let fields do not supply default memberwise arguments.
            # Retain the original answer-only initializer for source consumers.
            out.extend(["extension FixedJSONValue {", "    public init(answer: String) {",
                "        self.answer = answer", "        self.title = nil", "        self.bullets = nil", "    }", "}"])
    return "\n".join(out) + "\n"

KOTLIN_JSON_OBJECT = '''// Preserve arbitrary registered fields without dropping unknown JSON.
@Serializable(with = FixedJSONValueSerializer::class)
data class FixedJSONValue(val fields: Map<String, JsonElement>) {
    constructor(answer: String, title: String? = null, bullets: List<String>? = null) : this(
        buildMap {
            put("answer", kotlinx.serialization.json.JsonPrimitive(answer))
            if (title != null) put("title", kotlinx.serialization.json.JsonPrimitive(title))
            if (bullets != null) put("bullets", kotlinx.serialization.json.JsonArray(bullets.map { kotlinx.serialization.json.JsonPrimitive(it) }))
        })
    // Legacy conveniences; raw fields remain authoritative for registered formats.
    val answer: String get() = (fields["answer"] as? kotlinx.serialization.json.JsonPrimitive)?.takeIf { it.isString }?.content ?: ""
    val title: String? get() = (fields["title"] as? kotlinx.serialization.json.JsonPrimitive)?.takeIf { it.isString }?.content
    val bullets: List<String>? get() {
        val values = fields["bullets"] as? kotlinx.serialization.json.JsonArray ?: return null
        return values.map { (it as? kotlinx.serialization.json.JsonPrimitive)?.takeIf { item -> item.isString }?.content ?: return null }
    }
}
object FixedJSONValueSerializer : kotlinx.serialization.KSerializer<FixedJSONValue> {
    override val descriptor = kotlinx.serialization.json.JsonObject.serializer().descriptor
    override fun serialize(encoder: kotlinx.serialization.encoding.Encoder, value: FixedJSONValue) {
        val json = encoder as? kotlinx.serialization.json.JsonEncoder ?: throw kotlinx.serialization.SerializationException("JSON object required")
        json.encodeJsonElement(kotlinx.serialization.json.JsonObject(value.fields))
    }
    override fun deserialize(decoder: kotlinx.serialization.encoding.Decoder): FixedJSONValue {
        val json = decoder as? kotlinx.serialization.json.JsonDecoder ?: throw kotlinx.serialization.SerializationException("JSON object required")
        val value = json.decodeJsonElement() as? kotlinx.serialization.json.JsonObject ?: throw kotlinx.serialization.SerializationException("JSON object required")
        return FixedJSONValue(value.toMap())
    }
}
'''

def generated_kotlin():
    out = ["// Generated by tools/contracts.py; do not edit.", "@file:kotlinx.serialization.UseSerializers(StrictLongSerializer::class)", "package com.tulshe.sdk", "", "import kotlinx.serialization.Serializable", "import kotlinx.serialization.json.JsonElement", KOTLIN_LONG]
    for name, schema in schemas.items():
        if name=="FixedJSONValue":
            out.append(KOTLIN_JSON_OBJECT)
            continue
        if not schema["properties"]:
            out.extend(["@Serializable", f"class {name}"])
            continue
        out.extend(["@Serializable", f"data class {name}("])
        for field, spec in schema["properties"].items():
            ty = language_type(spec, "kotlin")
            optional = field not in schema["required"]
            if optional and not ty.endswith("?"): ty += "?"
            out.append(f"    val `{field}`: {ty}{' = null' if optional else ''},")
        out.append(")")
    return "\n".join(out) + "\n"

KOTLIN_LONG = '''
// The default JSON Long codec also accepts quoted decimal strings. Public
// credits, minor money and measured units must remain JSON integer values.
object StrictLongSerializer : kotlinx.serialization.KSerializer<Long> {
    override val descriptor = kotlinx.serialization.descriptors.PrimitiveSerialDescriptor("TulsheInteger", kotlinx.serialization.descriptors.PrimitiveKind.LONG)
    override fun serialize(encoder: kotlinx.serialization.encoding.Encoder, value: Long) = encoder.encodeLong(value)
    override fun deserialize(decoder: kotlinx.serialization.encoding.Decoder): Long {
        if (decoder !is kotlinx.serialization.json.JsonDecoder) return decoder.decodeLong()
        val value = decoder.decodeJsonElement() as? kotlinx.serialization.json.JsonPrimitive
            ?: throw kotlinx.serialization.SerializationException("Expected a JSON integer")
        if (value.isString) throw kotlinx.serialization.SerializationException("Quoted integers are not permitted")
        return value.content.toLongOrNull()
            ?: throw kotlinx.serialization.SerializationException("Expected an exact signed 64-bit integer")
    }
}
'''

def registered_format_fixtures():
    """Public synthetic definitions for codecs and local integration, not qualification."""
    return {"version":1,"formats":[
        {"label":"Action items","instruction":"Extract a bounded action list from the request. Keep unresolved due dates null.",
         "schema":{"type":"object","properties":{
             "items":{"type":"array","minItems":1,"maxItems":5,"items":{"type":"object","properties":{
                 "owner":{"type":"string","maxLength":64},"task":{"type":"string","minLength":1,"maxLength":256},
                 "due_date":{"type":["string","null"],"maxLength":32},"done":{"type":"boolean"}},
                 "required":["owner","task","due_date","done"],"additionalProperties":False}},
             "status":{"type":"string","enum":["ready","blocked"]}},"required":["items","status"],"additionalProperties":False},
         "fixture_value":{"items":[{"owner":"Alice","task":"Write the বাংলা · Café · 🎵 runbook","due_date":None,"done":False}],"status":"ready"}},
        {"label":"Classified extraction","instruction":"Classify the request and extract named entities with bounded confidence.",
         "schema":{"type":"object","properties":{
             "classification":{"type":"string","enum":["bug","feature","question"]},
             "confidence":{"type":"number","minimum":0,"maximum":1},
             "entities":{"type":"array","minItems":0,"maxItems":8,"items":{"type":"object","properties":{
                 "name":{"type":"string","maxLength":64},"kind":{"type":"string","enum":["person","organization","place"]}},
                 "required":["name","kind"],"additionalProperties":False}}},
             "required":["classification","confidence","entities"],"additionalProperties":False},
         "fixture_value":{"classification":"feature","confidence":0.75,"entities":[{"name":"Tulshe","kind":"organization"}]}},
    ]}

def workspace_document_fixture():
    """Original synthetic wire bytes, never an upload or runtime attestation."""
    from services.research.documents import MODEL,RELEASE,component_pins
    content='Original synthetic workspace notes\r\nThe Sample Observatory opened in 1901. বাংলা · Café · 🎵\r\n'
    raw=content.encode('utf-8');ident='asset_'+'a'*32;checksum=hashlib.sha256(raw).hexdigest()
    identity={'asset_id':ident,'full_asset_sha256':checksum,'start_byte':0,'end_byte':len(raw)}
    fingerprint=hashlib.sha256(json.dumps(identity,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    source={'id':'document_'+fingerprint,'title':'workspace-notes.txt','filename':'workspace-notes.txt',
        'url':f'workspace-text:{ident}#bytes=0-{len(raw)}','retrieved_at':NOW,'passage':content,'digest':checksum,
        'source_kind':'workspace_text',**identity,'expires_at':'2026-12-14T20:00:00Z','conflict':False}
    snapshot={'id':ident,'checksum':checksum,'size_bytes':len(raw),'mime_type':'text/plain','expires_at':source['expires_at']}
    return {'scope':'Original synthetic contract-codec fixture only; no file upload or model/GPU inference.',
        'content':content,'source':source,'snapshot':snapshot,'pins':component_pins(),'model_id':MODEL,'release_id':RELEASE}

def fixtures():
    ws = {"id": "workspace_alpha", "name": "Alpha Studio", "role": "owner", "plan": "creator"}
    project = {"id": "project_fixture", "workspace_id": "workspace_alpha", "name": "First creation", "revision": 1, "created_at": NOW, "updated_at": NOW, "archived": False}
    qinput = {"prompt": "Write a short welcome to Tulshe.", "asset_ids": []}
    digest = hashlib.sha256(json.dumps({"input":qinput,"parameters":{}},sort_keys=True,separators=(",", ":")).encode()).hexdigest()
    quote = {"id": "quote_fixture", "workspace_id": ws["id"], "project_id": project["id"], "capability_id": "text-standard", "mode": "text", "model_id": "fixture-text", "route": "fixture-vllm", "release_id": "fixture-text-v1", "price_version": FIXTURE_PRICE_VERSION, "max_credits": 20, "funding_source": "allowance", "expires_at": "2026-11-14T20:05:00Z", "created_at": NOW, "input": qinput, "parameters": {}, "limits": {"input_tokens": 8000, "output_tokens": 2000}, "input_digest": digest, "consent": None, "cancel_terms": "Queued cancellation releases all credits; running fixture without usable output also releases.", "partial_terms": "Explicit text stop saves a partial and settles no more than the quoted maximum."}
    job = {"id": "job_fixture", "workspace_id": ws["id"], "project_id": project["id"], "quote_id": quote["id"], "capability_id": quote["capability_id"], "mode": "text", "model_id": quote["model_id"], "route": quote["route"], "release_id": quote["release_id"], "state": "completed", "charge_state": "settled", "reconciling": False, "cancel_requested": False, "max_credits": 20, "charged_credits": 20, "released_credits": 0, "output_text": "Welcome to Tulshe.", "result": {"text": "Welcome to Tulshe.", "assets": [], "provenance": {"environment_profile": "cpu-dev", "synthetic": True}}, "created_at": NOW, "updated_at": NOW, "event_cursor": "job_fixture:5", "error": None}
    credits = {"workspace_id": ws["id"], "plan": "creator", "price_version": FIXTURE_PRICE_VERSION, "available_credits": 5000, "held_credits": 0, "allowance_credits": 4000, "paid_credits": 1000, "lots": [{"id": "lot_alpha_allowance", "source": "allowance", "available_credits": 4000, "held_credits": 0, "expires_at": "2026-12-14T20:00:00Z", "channel": "fixture"}, {"id": "lot_alpha_paid", "source": "paid", "available_credits": 1000, "held_credits": 0, "expires_at": None, "channel": "fixture"}], "transactions": []}
    source = {"id": "source_fixture_1", "title": "Synthetic observatory record", "url": "https://evidence.example.test/observatory", "canonical_url": "https://evidence.example.test/observatory", "retrieved_at": NOW, "published_at": "2026-11-01T00:00:00Z", "passage": "The synthetic observatory used solar power in 2026.", "digest": hashlib.sha256(b"The synthetic observatory used solar power in 2026.").hexdigest(), "conflict": False}
    report = {"title": "Synthetic observatory brief", "summary": "One supported finding; funding details remain unresolved.", "claims": [{"id": "claim_fixture_1", "text": source["passage"], "source_ids": [source["id"]], "supported": True, "conflict": False}], "sources": [source], "coverage": "partial", "completion_reason": "source_budget_exhausted", "unresolved_questions": ["Who funded the observatory?"], "budget": {"searches_used": 1, "searches_limit": 12, "pages_used": 1, "pages_limit": 10}}
    asset = {"id": "asset_fixture", "workspace_id": ws["id"], "project_id": project["id"], "filename": "evidence.txt", "mime_type": "text/plain", "size_bytes": 18, "sha256": hashlib.sha256(b"Synthetic evidence").hexdigest(), "state": "uploading", "created_at": NOW, "expires_at": "2026-12-14T20:00:00Z"}
    events = [{"id": f"job_fixture:{seq}", "job_id": "job_fixture", "sequence": seq, "type": ty, "data": data, "created_at": NOW} for seq, ty, data in [(1,"state",{"state":"queued"}),(2,"state",{"state":"processing"}),(3,"token",{"text":"Welcome to Tulshe."}),(4,"state",{"state":"validating"}),(5,"result",{"state":"completed","charged_credits":20,"released_credits":0})]]
    caps = []
    for id_, mode, price, route, release, paid, limits in [("text-standard","text",20,"fixture-vllm","fixture-text-v1",False,{"input_tokens":8000,"output_tokens":2000}),("research-brief","research_brief",80,"fixture-sglang",FROZEN_RELEASE,False,{"searches":12,"pages":10}),("research-deep","deep_research",350,"fixture-sglang",FROZEN_RELEASE,True,{"searches":60,"pages":20}),("song-standard","song",50,"native-codec-fixture","fixture-media-v1",False,{"duration_seconds":120}),("speech-standard","speech",60,"native-codec-fixture","fixture-media-v1",False,{"duration_seconds":60}),("effects-standard","effects",50,"native-codec-fixture","fixture-media-v1",False,{"duration_seconds":30}),("video-draft","video",225,"native-codec-fixture","fixture-media-v1",True,{"duration_seconds":5,"width":1280,"height":720}),("video-quality","video",500,"native-codec-fixture","fixture-media-v1",True,{"duration_seconds":6,"width":1920,"height":1080})]:
        caps.append({"id":id_,"name":id_.replace("-"," ").title(),"mode":mode,"model_id":"fixture-text" if mode=="text" else "fixture-research" if mode in ["research_brief","deep_research"] else "fixture-media", "route":route,"release_id":release,"readiness":"dev_ready","qualified":False,"environment_profile":"cpu-dev","available":True,"unavailable_reason":None,"price_credits":price,"parameters":{},"limits":limits,"languages":["en"],"external":False,"provider":None,"retention_days":30,"paid_only":paid})
    for ext_id, ext_mode, ext_price in [("external-video", "video", 124), ("external-audio", "song", 21)]:
        caps.append({"id": ext_id, "name": ext_id.replace("-", " ").title() + " fixture", "mode": ext_mode, "model_id": ext_id + "-fixture", "route": "fixture-mcp", "release_id": "fixture-provider-v1", "readiness": "dev_ready", "qualified": False, "environment_profile": "cpu-dev", "available": True, "price_credits": ext_price, "parameters": {}, "limits": {"duration_seconds": 5 if ext_mode == "video" else 120}, "languages": ["en"], "external": True, "provider": "fixture-provider", "paid_only": True, "provider_details": {"region": "us", "retention_policy": "fixture-no-external-transfer", "policy_version": "fixture-consent-v1", "data_destination": "local deterministic fixture", "live_enabled": False}})
    users = [{"id":"user_alice","email":"alice@example.test","name":"Alice","workspaces":[ws]},{"id":"user_bob","email":"bob@example.test","name":"Bob","workspaces":[{"id":"workspace_beta","name":"Beta Studio","role":"owner","plan":"free"}]},{"id":"user_viewer","email":"viewer@example.test","name":"Viewer","workspaces":[dict(ws, role="viewer")]}]
    from services.api.routing import preview, CANCEL_TERMS, PARTIAL_TERMS,VERSION as ROUTING_VERSION
    from services.api.catalog import workspace_document_capabilities
    caps.extend(workspace_document_capabilities('creator',30))
    from services.workers.image.registry import capabilities as image_capabilities
    caps.extend(image_capabilities("creator",30,status={}))
    from services.workers.media.native.registry import capabilities as native_media_capabilities
    caps.extend(native_media_capabilities(30,health={}))
    from services.workers.media.native.video720 import capabilities as video720_capabilities
    caps.extend(video720_capabilities('creator',30,health={},include_disabled=True))
    from services.workers.media.native.video_hd import capabilities as video_hd_capabilities
    caps.extend(video_hd_capabilities('creator',30,health={},include_disabled=True))
    from services.workers.media.native.music120 import capabilities as music120_capabilities
    caps.extend(music120_capabilities('creator',30,health={},include_disabled=True))
    from services.workers.media.native.conditioned_registry import capabilities as conditioned_capabilities
    caps.extend(conditioned_capabilities("creator",30,health={}))
    from services.research.registry import capabilities as research_capabilities
    caps.extend(research_capabilities('creator',30,enabled=False))
    for cap in caps:
        cap.setdefault('retention_days',30)
        cap.setdefault("cancel_terms",CANCEL_TERMS);cap.setdefault("partial_terms",PARTIAL_TERMS)
    quote.update(retention_days=30,cancel_terms=CANCEL_TERMS,partial_terms=PARTIAL_TERMS,routing={"version":ROUTING_VERSION,"selection":"explicit","mode_group":"text","task_type":"text","difficulty":"standard","capability_id":"text-standard","reason":"Using your explicitly selected model.","limitation":"Difficulty does not replace an explicitly selected model."})
    job["routing"]=quote["routing"]
    vectors = {"schema_version":VERSION,"profile":"cpu-dev","users":users,"funding_sources":["allowance","paid"],"fixture_behaviors":{"oidc":"synthetic-session-only","provider":"stable-request-id-unknown-then-reconciled","object_storage":"checksum-bound-upload-expiring-download","checkout":"signed-fixture-receipt-only","search":"frozen-corpus-read-only"},"scenarios":[{"id":"idempotent-replay","expected_jobs":1,"expected_debits":1},{"id":"changed-body","http_status":409,"error_code":"idempotency_conflict"},{"id":"stale-quote","http_status":409,"error_code":"stale_quote"},{"id":"insufficient-credit","http_status":402,"error_code":"insufficient_credits"},{"id":"cross-workspace","http_status":404},{"id":"viewer-submit","http_status":403},{"id":"event-replay-gap","http_status":410,"error_code":"replay_gap"},{"id":"provider-unknown","reconciling":True,"charge_state":"reserved","max_submit_attempts":1},{"id":"queued-cancel","state":"cancelled","charged_credits":0},{"id":"duplicate-settle","settlement_entries":1},{"id":"signed-link-renewal","old_link_rejected":True,"new_link_allowed":True}]}
    book = {"version":FIXTURE_PRICE_VERSION,"currency":"USD","effective_at":NOW,"credits_are_integers":True,"money_is_minor_units":True,"tiers":[{"id":tier,"monthly_minor":minor,"included_credits":allowance,"active_jobs":active,"retention_days":retention} for tier,minor,allowance,active,retention in [("free",0,100,1,7),("creator",1999,4000,2,30),("pro",3999,9500,4,90),("team",9999,22500,10,180),("enterprise",None,None,None,None)]],"packs":[{"id":"credits_1000","price_minor":1000,"credits":1000,"expires":False,"paid_only":True},{"id":"credits_3000","price_minor":3000,"credits":3000,"expires":False,"paid_only":True}],"skus":[{"capability_id":c["id"],"mode":c["mode"],"credits":c["price_credits"],"limits":c["limits"]} for c in caps],"premium_floor_vectors":[{"name":name,"delivered_cost_minor":cost,"gross_value_per_credit_minor":"1","channel_fee":"0.30","margin_target":"0.25","fixed_fee_minor":0,"expected_credits":expected} for name,cost,expected in [("runway_illustrative",65,124),("veo_lite_illustrative",24,46),("veo_fast_illustrative",45,86),("lyria_illustrative",11,21)]],"live_rates_verified":False,"store_eligibility_verified":False}
    return {"session":("Session",{"user":{k:v for k,v in users[0].items() if k!="workspaces"},"token":"fixture-token-not-a-real-credential","csrf_token":"fixture-csrf-not-a-real-credential","workspaces":[ws]}),"project":("Project",project),"quote":("Quote",quote),"job":("Job",job),"credits":("Credits",credits),"asset":("Asset",asset),"upload":("UploadReservation",{"asset":asset,"upload_url":"http://localhost:8000/v1/assets/asset_fixture/content?token=fixture","expires_at":"2026-11-14T20:15:00Z","method":"PUT","headers":{"Content-Type":"text/plain"}}),"report":("ResearchReport",report),"capabilities":("Capabilities",{"schema_version":VERSION,"catalog_version":"catalog_2026_11_v1","price_version":FIXTURE_PRICE_VERSION,"capabilities":caps,"routing":preview(caps),"uploads":{"max_size_bytes":20971520,"part_size_bytes":5242880,"multipart_part_size_bytes":5242880,"allowed_mime_types":["audio/mpeg","audio/wav","image/jpeg","image/png","text/plain","video/mp4"]}}),"events":(None,events),"seed":(None,vectors),"price-book":(None,book),"registered-json-formats":(None,registered_format_fixtures()),"workspace-documents":(None,workspace_document_fixture())}

WORKER = obj({"schema_version":S,"request_id":S,"attempt_id":S,"job_id":S,"workspace_id":S,"project_id":S,"mode":enum(JOB_MODES),"model_id":S,"release_id":S,"checkpoint_digest":S,"engine_build":S,"deployment_cell":S,"input":ref("JobInput"),"input_asset_refs":arr(obj({"asset_id":S,"sha256":S,"url":S,"expires_at":DT},["asset_id","sha256","url","expires_at"])),"limits":ANY,"deadline":DT,"lease_id":S,"billing_unit":S,"price_version":S,"region":S,"consent":nullable(ref("Consent")),"tenant_cache_namespace":S},["schema_version","request_id","attempt_id","job_id","workspace_id","project_id","mode","model_id","release_id","checkpoint_digest","engine_build","deployment_cell","input","limits","deadline","lease_id","billing_unit","price_version","region","tenant_cache_namespace"])
PROVIDER = obj({"schema_version":S,"request_id":S,"attempt_id":S,"job_id":S,"reservation_id":S,"provider_id":S,"model_id":S,"region":S,"rate_revision":S,"max_spend_minor":I,"currency":S,"max_units":I,"unit":S,"consent":ref("Consent"),"asset_refs":arr(obj({"asset_id":S,"url":S,"expires_at":DT},["asset_id","url","expires_at"])),"input":ref("JobInput"),"deadline":DT},["schema_version","request_id","attempt_id","job_id","reservation_id","provider_id","model_id","region","rate_revision","max_spend_minor","currency","max_units","unit","consent","asset_refs","input","deadline"])
# Legacy deterministic envelopes remain compatible; the two real text-only
# protocols require the scoped, paid-only normalized invocation fields.
PROVIDER["properties"].update(workspace_id=S,parameters=ANY,funding_source=enum(["paid"]))
PROVIDER["allOf"]=[{"if":{"properties":{"provider_id":enum(["runway","vertex-lyria"])},"required":["provider_id"]},"then":{"required":["workspace_id","parameters","funding_source"],"properties":{"schema_version":enum(["1.0.0"]),"unit":enum(["milliseconds"]),"max_units":{"type":"integer","minimum":1},"asset_refs":{"maxItems":0},"consent":{"properties":{"accepted":{"const":True}},"required":["retention_policy"]}}}}]
MANIFEST = obj({"schema_version":S,"release_id":S,"model_id":S,"checkpoint_digest":S,"tokenizer_digest":S,"template_digest":S,"engine":S,"engine_image_digest":S,"precision":S,"capabilities":arr(S),"regions":arr(S),"license":S,"license_reviewed":B,"runtime_qualified":B,"quality_qualified":B,"tenant_namespace":nullable(S),"adapter_digest":nullable(S),"evaluation_digest":S,"rollback_release_id":nullable(S),"created_at":DT,"signature":S},["schema_version","release_id","model_id","checkpoint_digest","tokenizer_digest","template_digest","engine","engine_image_digest","precision","capabilities","regions","license","license_reviewed","runtime_qualified","quality_qualified","evaluation_digest","created_at","signature"])

def internal(schema):
    return {"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"https://tulshe.local/contracts/1.0.0/"+hashlib.sha256(jsontext(schema).encode()).hexdigest()[:12],**schema,"components":{"schemas":schemas}}

def outputs():
    out = {"contracts/openapi.json":jsontext(openapi),"sdk/typescript/index.ts":generated_ts(),"sdk/swift/TulsheModels.swift":generated_swift(),"sdk/kotlin/TulsheModels.kt":generated_kotlin(),"contracts/internal/worker-envelope.schema.json":jsontext(internal(WORKER)),"contracts/internal/provider-envelope.schema.json":jsontext(internal(PROVIDER)),"contracts/internal/model-release.schema.json":jsontext(internal(MANIFEST))}
    from services.api.video_prompt_guidance import analyze_video_prompt
    guidance_vectors=json.loads((ROOT/'contracts/video_prompt_guidance_vectors.json').read_text())
    out['contracts/video_prompt_guidance_responses.json']=jsontext({
        'schema_version':'video-prompt-guidance-v1',
        'scope':'Authentic pure-analyzer outputs for cross-language frontend/backend parser parity; fictional regression inputs only.',
        'cases':[{'id':row['id'],'input':{'prompt':row['prompt'],'has_reference':row.get('has_reference',False),'has_master':row.get('has_master',False)},
                  'guidance':analyze_video_prompt(row['prompt'],has_reference=row.get('has_reference',False),has_master=row.get('has_master',False))}
                 for row in guidance_vectors['cases']]})
    for name, (_,value) in fixtures().items(): out[f"contracts/fixtures/{name}.json"] = jsontext(value)
    from contracts.checks.vectors import build_vectors
    out["contracts/fixtures/contract-vectors.json"] = jsontext(build_vectors(fixtures()))
    return out

def validate():
    import jsonschema
    validator = jsonschema.Draft202012Validator
    document = {"components":{"schemas":schemas}}
    resolver = jsonschema.RefResolver.from_schema(document)
    for name, (schema_name, value) in fixtures().items():
        if schema_name: validator(ref(schema_name),resolver=resolver).validate(value)
        elif name=="events":
            for event in value: validator(ref("JobEvent"),resolver=resolver).validate(event)
    for schema in schemas.values(): validator.check_schema(schema)
    from services.workers.text_parsing import check_schema, validate as validate_format
    for definition in registered_format_fixtures()["formats"]:
        check_schema(definition["schema"]);validate_format(definition["fixture_value"],definition["schema"])
    for schema in [WORKER,PROVIDER,MANIFEST]: validator.check_schema(internal(schema))
    from contracts.checks.vectors import build_vectors
    corpus = build_vectors(fixtures())
    assert len({row["id"] for row in corpus["snapshots"]}) == len(corpus["snapshots"])
    for row in corpus["snapshots"]:
        schema = ref(row["schema"])
        if row.get("future_enum"):
            # This fixture tests a future consumer input, not permission for
            # today's producer to emit an undocumented enum value.
            assert not validator(schema,resolver=resolver).is_valid(row["value"])
            schema = {**schemas[row["schema"]], "properties": {**schemas[row["schema"]]["properties"], "type": S}}
        validator(schema,resolver=resolver).validate(row["value"])
    for row in [*corpus["invalid"],*corpus.get('schema_invalid',[])]:
        assert not validator(ref(row["schema"]),resolver=resolver).is_valid(row["value"]), row["id"]
    # Exact rational arithmetic is deliberate: no binary float economics.
    from fractions import Fraction
    for row in fixtures()["price-book"][1]["premium_floor_vectors"]:
        fraction=(Fraction(row["delivered_cost_minor"])+Fraction(row["fixed_fee_minor"]))/ (Fraction(row["gross_value_per_credit_minor"])*(1-Fraction(row["channel_fee"]))*(1-Fraction(row["margin_target"])))
        actual=-(-fraction.numerator//fraction.denominator)
        assert actual==row["expected_credits"], (row,actual)
    events=fixtures()["events"][1]
    assert [e["sequence"] for e in events]==list(range(1,len(events)+1))
    assert all(e["id"]==f"{e['job_id']}:{e['sequence']}" for e in events)
    print(f"PASS: {len(schemas)} schemas, {len(fixtures())} canonical fixtures, {len(corpus['snapshots'])} shared snapshots, 4 exact price vectors, monotonic SSE")

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--check",action="store_true");parser.add_argument("--validate",action="store_true");args=parser.parse_args()
    changed=[]
    for path,content in outputs().items():
        target=ROOT/path
        if args.check:
            if not target.exists() or target.read_text()!=content: changed.append(path)
        else:
            target.parent.mkdir(parents=True,exist_ok=True); target.write_text(content)
    if changed: raise SystemExit("Generated contract drift: "+", ".join(changed))
    if args.validate: validate()
    print("Contract generation clean" if args.check else "Contracts and SDK models generated")
if __name__=="__main__":main()
