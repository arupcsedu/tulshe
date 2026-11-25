"""Server-owned task/difficulty routing for the one-action composer.

Only catalogued eligible first-party routes participate in Auto. Resolution
runs at quote time and is frozen in the accepted quote; job retries never reroute.
"""
def fail(*args, **kwargs):
    # Keep catalog preview/generation dependency-free; HTTP errors are API-only.
    from .errors import fail as api_fail
    return api_fail(*args, **kwargs)

VERSION = "routing_2026_11_v3"
CANCEL_TERMS = "Queued cancellation releases all credits. Running work without usable output releases all credits."
PARTIAL_TERMS = "Explicit text stop saves the available partial and charges a proportional amount within the maximum."
NATIVE_TEXT_PARTIAL_TERMS = "Explicit stop saves available text. This staging profile releases the hold when authoritative terminal usage is unavailable."
DIFFICULTY_LEVELS = [
    {"id": "simple", "label": "Simple", "description": "Use the bounded entry route available for this task."},
    {"id": "standard", "label": "Standard", "description": "Use the standard route available for this task."},
    {"id": "advanced", "label": "Advanced", "description": "Use the broader research or quality video preset when eligible; other tasks may share one model."},
]
TASK_GROUPS = {"image": "image", "text": "text", "song": "music", "speech": "music", "effects": "music", "video": "video", "research": "research"}
GROUP_DEFAULTS = {"image": "image", "text": "text", "music": "song", "video": "video", "research": "research"}
MODE_TASKS = {"image": "image", "text": "text", "song": "song", "speech": "speech", "effects": "effects", "video": "video", "research_brief": "research", "deep_research": "research"}
ROUTES = {
    "image": {level: ["image-flux-klein"] for level in ("simple", "standard", "advanced")},
    "text": {level: ["text-qwen35-9b", "text-standard"] for level in ("simple", "standard", "advanced")},
    "song": {level: ["song-acestep15", "song-standard"] for level in ("simple", "standard", "advanced")},
    "speech": {level: ["speech-qwen3-06b", "speech-standard"] for level in ("simple", "standard", "advanced")},
    "effects": {level: ["effects-moss", "effects-standard"] for level in ("simple", "standard", "advanced")},
    "video": {"simple": ["video-kandinsky6-lite", "video-draft"], "standard": ["video-kandinsky6-lite", "video-draft"], "advanced": ["video-kandinsky6-lite", "video-quality", "video-draft"]},
    "research": {"simple": ["research-brief"], "standard": ["research-brief"], "advanced": ["research-deep", "research-brief"]},
}

def _external(cap):
    return cap.get("external") is True or cap.get("route", "").startswith("fixture-provider")

def _eligible(cap):
    return cap.get("available") is True and cap.get("readiness") in {"dev_ready", "staging_qualified", "production_eligible"}

def _request_options(body):
    difficulty = body.get("difficulty", "standard")
    if not isinstance(difficulty, str) or difficulty not in ROUTES["text"]:
        fail(422, "invalid_difficulty", "Choose Simple, Standard or Advanced difficulty.")
    group, task = body.get("mode_group"), body.get("task_type")
    if group is not None and (not isinstance(group, str) or group not in GROUP_DEFAULTS):
        fail(422, "invalid_mode_group", "Choose Texts, Images, Music, Videos or Research.")
    if task is not None and (not isinstance(task, str) or task not in TASK_GROUPS):
        fail(422, "unsupported_task", "Choose a supported task in the selected mode.")
    if group is not None and task is not None and TASK_GROUPS[task] != group:
        fail(422, "incompatible_task", "The task does not belong to the selected mode.")
    return group, task, difficulty

def _auto_option(catalog, group, task, difficulty):
    preferred = ROUTES[task][difficulty]
    by_id = {cap["id"]: cap for cap in catalog}
    chosen = next((by_id[ident] for ident in preferred if ident in by_id and not _external(by_id[ident]) and MODE_TASKS.get(by_id[ident].get("mode")) == task and _eligible(by_id[ident])), None)
    limitation = None
    if chosen is None:
        known = [by_id[ident] for ident in preferred if ident in by_id]
        reason = next((cap.get("unavailable_reason") for cap in known if cap.get("unavailable_reason")), "No compatible route is currently available for this task.")
    elif task == "text" and chosen["id"] != preferred[0]:
        reason = "The local model is unavailable; using the disclosed CPU text fixture."
        limitation = "This is a deterministic local fixture; difficulty does not change its model."
    elif task == "text" and chosen.get("environment_profile")=="gpu-staging":
        reason = "Using the pinned local language model."
        limitation = "This staging model has not completed the full quality/load profile; difficulty currently shares the same model."
    elif task == "research" and chosen.get("route")=="wikipedia-readonly":
        reason = "Using the bounded live Wikipedia retrieval profile."
        limitation = "English Wikipedia summaries only; no independent corroboration, arbitrary-web search, or model synthesis."
        if difficulty == "advanced" and chosen["mode"] != "deep_research":
            limitation += " Deep Research is unavailable for this plan; using Brief limits."
    elif task == "research" and chosen.get("environment_profile")=="cpu-dev":
        reason = "Using the disclosed frozen-corpus research fixture."
        limitation = "Auto retains the private frozen corpus. Live Wikipedia retrieval requires an explicit model selection and visible data disclosure."
        if difficulty == "advanced" and chosen["mode"] != "deep_research":
            limitation += " This difficulty uses a lower route because of current plan or availability limits."
    elif task == "speech" and chosen.get("route")=="native-qwen3-tts":
        reason = "Using the pinned local stock-voice speech model."
        limitation = "English stock voices only; maximum duration may stop generation before all text is spoken. Full speech quality/load qualification remains open."
    elif task == "speech":
        reason = "The native speech model is unavailable; using the disclosed CPU codec fixture."
        limitation = "This synthetic audio fixture does not speak the requested text; difficulty does not change its model."
    elif task in {"song","video","effects"} and chosen.get("environment_profile")=="gpu-staging":
        reason = "Using the compatible pinned native media model."
        limitation = chosen.get("limitation") or "This native media profile has not completed quality/load qualification."
        limitation += " Difficulty does not replace this native model or upgrade its measured resolution."
    elif task in {"song","effects"}:
        reason = "The native audio model is unavailable; using the disclosed synthetic codec fixture."
        limitation = "This fixture does not generate requested music or lyrics; difficulty does not change its model."
    elif chosen["id"] != preferred[0]:
        reason = "The preferred advanced route is unavailable; using the eligible standard route."
        limitation = "This difficulty uses a lower route because of current plan or availability limits."
    elif task in {"text", "song", "speech", "effects"}:
        reason = "Using the available first-party route for this task."
        limitation = "Only one local fixture model is available for this task; difficulty does not change its model."
    elif task == "image":
        reason = "Using the compatible first-party image model."
        limitation = "One image model is ready in this staging profile; difficulty does not change models. Dimensions control the image size."
    elif task == "research":
        reason = "Advanced uses Deep Research." if difficulty == "advanced" else "Using the bounded Research Brief route."
    else:
        reason = "Advanced uses the quality video preset." if difficulty == "advanced" else "Using the draft video preset."
    if chosen is not None:
        profile_note = "Research uses a frozen synthetic corpus; no live web search is enabled." if task == "research" and chosen.get("environment_profile")=="cpu-dev" else "Video output is a synthetic codec test; real video generation remains unqualified." if task == "video" and chosen.get("environment_profile")=="cpu-dev" else None
        if profile_note: limitation = " ".join(value for value in (limitation, profile_note) if value)
    return {"mode_group": group, "task_type": task, "difficulty": difficulty, "capability_id": chosen["id"] if chosen else None, "available": chosen is not None, "reason": reason, "limitation": limitation}

def _document_option(catalog,difficulty):
    preferred=['research-documents-deep','research-documents-brief'] if difficulty=='advanced' else ['research-documents-brief']
    by_id={cap['id']:cap for cap in catalog}
    chosen=next((by_id[ident] for ident in preferred if ident in by_id and _eligible(by_id[ident])
                 and not _external(by_id[ident]) and by_id[ident].get('route')=='workspace-documents-readonly'),None)
    limitation='Exact excerpts from selected workspace text files only; no model, web search or independent corroboration.'
    if chosen and difficulty=='advanced' and chosen['mode']!='deep_research':limitation+=' Using Brief limits for the current plan.'
    return {'mode_group':'research','task_type':'research','difficulty':difficulty,'capability_id':chosen['id'] if chosen else None,
            'available':chosen is not None,'reason':'Using local workspace text files.' if chosen else 'A compatible workspace-file research route is unavailable.',
            'limitation':limitation}

def preview(catalog):
    return {"version": VERSION, "difficulty_levels": [dict(level) for level in DIFFICULTY_LEVELS], "auto_routes": [_auto_option(catalog, group, task, level["id"]) for task, group in TASK_GROUPS.items() for level in DIFFICULTY_LEVELS],
            'document_auto_routes':[_document_option(catalog,level['id']) for level in DIFFICULTY_LEVELS]}

def resolve(catalog, body):
    """Return an exact eligible capability plus immutable routing metadata."""
    group, task, difficulty = _request_options(body)
    capability_id = body.get("capability_id")
    if not isinstance(capability_id, str) or not capability_id:
        fail(422, "unsupported_capability", "Choose Auto or an available model capability.")
    inferred = "auto" if capability_id == "auto" else "explicit"
    selection = inferred if body.get("selection") is None else body["selection"]
    if not isinstance(selection, str) or selection not in {"auto", "explicit"} or selection != inferred:
        fail(422, "incompatible_selection", "Automatic selection uses capability_id auto; an explicit model uses its exact capability ID.")
    if selection == "auto":
        group = group or (TASK_GROUPS[task] if task else "text")
        task = task or GROUP_DEFAULTS[group]
        document_request=task=='research' and bool(body.get('input',{}).get('asset_ids'))
        option = _document_option(catalog,difficulty) if document_request else _auto_option(catalog, group, task, difficulty)
        if not option["available"]:
            ids=['research-documents-brief','research-documents-deep'] if document_request else ROUTES[task][difficulty]
            matched = [cap for cap in catalog if cap.get("id") in ids]
            unavailable = "route_unavailable" if not matched or any(cap.get("unavailable_code")=="route_unavailable" for cap in matched) else "entitlement_required"
            fail(503 if unavailable=="route_unavailable" else 403, unavailable, option["reason"])
        cap = next(cap for cap in catalog if cap["id"] == option["capability_id"])
    else:
        cap = next((cap for cap in catalog if cap["id"] == capability_id), None)
        if cap is None: fail(422, "unsupported_capability", "Choose an available model capability.")
        if not _eligible(cap):
            unavailable=cap.get("unavailable_code") or "entitlement_required"
            fail(503 if unavailable=="route_unavailable" else 403, unavailable, cap.get("unavailable_reason") or "The selected model is not currently available.")
        actual_task = MODE_TASKS.get(cap.get("mode"))
        if actual_task is None: fail(422, "unsupported_task", "The selected model has no compatible composer task.")
        actual_group = TASK_GROUPS[actual_task]
        if group is not None and group != actual_group or task is not None and task != actual_task:
            fail(422, "incompatible_task", "The explicit model does not support the selected mode or task.")
        group, task = actual_group, actual_task
        option = {"mode_group": group, "task_type": task, "difficulty": difficulty, "capability_id": cap["id"], "available": True, "reason": "Using your explicitly selected model.", "limitation": "Difficulty does not replace an explicitly selected model."}
    metadata = {"version": VERSION, "selection": selection, **{key: value for key, value in option.items() if key != "available"}}
    return cap, metadata
