"""A separate, extractive media planning stage with no model or GPU calls.

This agent checks the accepted brief and fixed controls. It does not understand
uploaded pixels/audio, invent scene details, rewrite native prompts, or expose
private model reasoning. Every reported cue includes its original source span;
the surrounding clause is retained so that negations remain visible.
"""
from copy import deepcopy
import hashlib
import json
import re


SCHEMA_VERSION = "media-scene-plan-v1"
AGENT = "media-scene-planner"
METHOD = "rule-based-grounded-v1"
MEDIA_MODES = frozenset({"song", "speech", "effects", "image", "video"})
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_EVIDENCE = 6

# Cues identify source mentions, not inferred facts or an instruction to a model.
_CUES = {
    "subject": r"(?:subject|character|performer|বিষয়|চরিত্র)\s*:",
    "action": r"\b(?:action|walk(?:s|ing)?|run(?:s|ning)?|danc(?:e|es|ing)|sing(?:s|ing)?|turn(?:s|ing)?|rotat(?:e|es|ing)|jump(?:s|ing)?)\b|নাচ|হাঁট|গান গা",
    "location": r"(?:location|setting|place|স্থান|দৃশ্যপট)\s*:|\b(?:forest|beach|city|street|studio|mountain|ocean|garden|indoors|outdoors)\b|সমুদ্র|বাগান|পাহাড়",
    "light": r"\b(?:light(?:ing)?|sunrise|sunset|golden hour|neon|backlit|moonlight|candlelight|shadow(?:s)?)\b|আলো|সূর্যোদয়|সূর্যাস্ত",
    "camera": r"\b(?:camera|close[- ]?up|wide shot|medium shot|aerial|overhead|portrait|macro|eye[- ]level|low[- ]angle|high[- ]angle)\b|ক্যামেরা",
    "motion": r"\b(?:pan(?:s|ning)?|zoom(?:s|ing)?|dolly|orbit(?:s|ing)?|track(?:s|ing)?|static|still|slow[- ]motion|movement|motion)\b|স্থির|ধীর গতিতে",
    "audio_style": r"\b(?:piano|guitar|drums?|bass|violin|flute|orchestra(?:l)?|acoustic|electronic|jazz|rock|folk|ambient|instrumental|vocals?|voice|bpm|tempo|lullaby|melody|rhythm|music|sound|audio)\b|বাঁশি|বেহালা|তবলা|সুর|সংগীত|কণ্ঠ",
    "continuity": r"\b(?:continuity|same (?:subject|character|outfit|person)|consistent|single (?:take|shot)|one (?:take|shot)|no cuts?|without cuts?)\b|একই চরিত্র|একটানা",
    "visual_style": r"\b(?:watercolou?r|cinematic|photoreal(?:istic)?|illustration|anime|cartoon|oil painting|line art|documentary|black[- ]and[- ]white)\b|জলরং|সাদাকালো",
}
_PATTERNS = {name: re.compile(pattern, re.IGNORECASE) for name, pattern in _CUES.items()}
_PARAMETERS = frozenset({
    "width", "height", "duration_seconds", "duration_ms", "seed",
    "num_inference_steps", "guidance_scale", "negative_prompt", "resolution",
    "aspect_ratio", "frame_count", "frame_rate", "fps", "voice", "language",
    "bpm", "tempo", "reference_strength", "strength", "quality",
})
_IDENTITY = (
    "capability_id", "model_id", "route", "release_id", "checkpoint_revision",
    "checkpoint_digest", "runtime_image_digest", "conditioning_adapter_digest",
    "resource_pool_id", "price_credits", "retention_days",
)


def _canonical(payload):
    try:
        value = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeError):
        raise ValueError("Media planner requires finite UTF-8 JSON input") from None
    if len(value) > MAX_SOURCE_BYTES:
        raise ValueError("Media planner input exceeds its bounded source size")
    return value


def _clauses(text, source="input.prompt"):
    # Delimiters are excluded only from the evidence view, never from the input.
    # Keep a whole clause rather than dropping 'no', 'without', or qualifiers.
    for match in re.finditer(r"[^\n\r;.!?।]+", text):
        start, end = match.span()
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start < end:
            yield {"source": source, "text": text[start:end], "start": start, "end": end}


def _outline(prompt, style):
    result = {}
    clauses = list(_clauses(prompt))
    for name, pattern in _PATTERNS.items():
        sources = clauses
        if name in {"audio_style", "visual_style"}:
            sources = clauses + list(_clauses(style, "input.style"))
        evidence = [clause for clause in sources if pattern.search(clause["text"])]
        result[name] = {
            "status": "source_mentions" if evidence else "unspecified",
            "evidence": evidence[:MAX_EVIDENCE],
            "omitted_evidence_count": max(0, len(evidence) - MAX_EVIDENCE),
        }
    return result


def plan_media(payload):
    """Return a source-bound scene/audio plan without changing accepted input.

    The caller supplies the immutable accepted job payload, not a mutable job
    record. Offsets are Python/Unicode code-point offsets into input.prompt.
    Source hashing binds *all* accepted fields, including lyrics, consent,
    references, prices, limits and native pins, without publishing private paths.
    Missing semantic details stay unspecified. This is explicitly rule based.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("mode"), str) or payload["mode"] not in MEDIA_MODES:
        raise ValueError("Media planner requires an accepted media mode")
    source = _canonical(payload)
    inputs = payload.get("input")
    if not isinstance(inputs, dict) or not isinstance(inputs.get("prompt"), str) or not inputs["prompt"].strip():
        raise ValueError("Media planner requires a nonempty accepted prompt")
    parameters = payload.get("parameters", {})
    if not isinstance(parameters, dict):
        raise ValueError("Media planner requires accepted parameter fields")
    for key in ("lyrics", "style"):
        if key in inputs and not isinstance(inputs[key], str):
            raise ValueError("Media planner requires textual lyrics/style fields")
    prompt = inputs["prompt"]
    conditioning_refs = payload.get("conditioning_refs", {})
    if not isinstance(conditioning_refs, dict):
        raise ValueError("Media planner requires accepted reference fields")
    lyrics = inputs.get("lyrics", "")
    sections = [
        {"label": match.group(1), "start": match.start(), "end": match.end()}
        for match in re.finditer(r"(?m)^\s*\[([^\]\r\n]{1,80})\]", lyrics)
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "agent": AGENT,
        "method": METHOD,
        "model_calls": 0,
        "mode": payload["mode"],
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "source_character_count": len(prompt),
        "source_offset_unit": "unicode_code_points",
        "brief": {"source": "input.prompt", "text": prompt, "start": 0, "end": len(prompt)},
        "outline": _outline(prompt, inputs.get("style", "")),
        "constraints": {
            "selection": {key: deepcopy(payload[key]) for key in _IDENTITY if key in payload},
            "parameters": {key: deepcopy(value) for key, value in parameters.items() if key in _PARAMETERS},
            "additional_parameter_names": sorted(key for key in parameters if key not in _PARAMETERS),
            "lyrics_provided": bool(lyrics),
            "lyrics_character_count": len(lyrics),
            "lyrics_sections": sections,
            "style_provided": bool(inputs.get("style", "")),
            "reference_roles": sorted(conditioning_refs),
            "performer_consent_provided": bool(inputs.get("performer_consent")),
            "master_offset_ms": deepcopy(inputs.get("master_offset_ms")),
        },
        "scope": {
            "label": "Rule-based scene planner",
            "original_generation_input_unchanged": True,
            "cues_are_source_mentions_not_inferred_facts": True,
            "uploaded_media_inspected": False,
            "quality_or_lip_sync_assessed": False,
            "unspecified_details_invented": False,
        },
    }


def activity(plan):
    """Return a concise, bounded public activity summary for a completed plan.

    Never place the complete prompt, lyrics, paths, consent evidence or model
    chain of thought into an activity log. The caller can retain the plan under
    the same access/retention boundary as its accepted job payload.
    """
    if not isinstance(plan, dict) or plan.get("schema_version") != SCHEMA_VERSION or plan.get("method") != METHOD:
        raise ValueError("Expected a grounded media scene plan")
    dimensions = [name.replace("_", " ") for name, row in plan["outline"].items()
                  if row["status"] == "source_mentions"]
    cue_text = ", ".join(dimensions) if dimensions else "no labelled or recognized scene cues"
    summary = "Rule-based scene planner checked " + cue_text + "; original prompt and settings preserved."
    parameters = plan["constraints"]["parameters"]
    return {
        "agent": AGENT,
        "stage": "scene_planning",
        "method": METHOD,
        "status": "completed",
        "summary": summary,
        "details": {
            "mode": plan["mode"],
            "source_sha256": plan["source_sha256"],
            "source_character_count": plan["source_character_count"],
            "recognized_dimensions": dimensions,
            "fixed_parameter_names": sorted(parameters),
            "lyrics_provided": plan["constraints"]["lyrics_provided"],
            "reference_roles": [role for role in plan["constraints"]["reference_roles"] if role in {"reference", "master"}],
            "reference_count": len(plan["constraints"]["reference_roles"]),
            "model_calls": 0,
            "uploaded_media_inspected": False,
            "original_generation_input_unchanged": True,
        },
    }
