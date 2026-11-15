"""D0 policy fault vectors using catalog copies; no real provider is invoked."""
from copy import deepcopy

from fastapi import HTTPException
import pytest

from services.api.catalog import capabilities
from services.api.routing import resolve


def request(group="video", difficulty="advanced"):
    return {"capability_id": "auto", "mode_group": group, "difficulty": difficulty}


def test_unavailable_preferred_route_falls_back_only_within_the_same_task():
    catalog = deepcopy(capabilities("team")["capabilities"])
    next(c for c in catalog if c["id"] == "video-quality")["available"] = False
    route, metadata = resolve(catalog, request())
    assert route["id"] == "video-draft" and route["mode"] == "video"
    assert metadata["limitation"] and "unavailable" in metadata["reason"]


def test_a_vendor_cannot_be_automatically_selected_even_under_a_preferred_id():
    catalog = deepcopy(capabilities("team")["capabilities"])
    next(c for c in catalog if c["id"] == "video-quality")["external"] = True
    route, _ = resolve(catalog, request())
    assert route["id"] == "video-draft"


def test_blocked_readiness_cannot_be_overridden_by_available_flag():
    catalog = deepcopy(capabilities("team")["capabilities"])
    for cap in catalog:
        if cap["id"] in {"video-draft", "video-quality"}:
            cap.update(available=True, readiness="blocked")
    with pytest.raises(HTTPException) as denied:
        resolve(catalog, request())
    assert denied.value.status_code == 403


def test_missing_speech_route_cannot_be_replaced_by_song_or_paid_provider():
    catalog = [c for c in capabilities("team")["capabilities"] if c["id"] != "speech-standard"]
    with pytest.raises(HTTPException) as denied:
        resolve(catalog, {**request("music"), "task_type": "speech"})
    assert denied.value.status_code == 503


@pytest.mark.parametrize("difficulty", ["simple", "standard", "advanced"])
def test_one_model_text_fixture_does_not_invent_a_difficulty_quality_claim(difficulty):
    route, metadata = resolve(capabilities("team")["capabilities"], request("text", difficulty))
    assert route["id"] == "text-standard"
    assert "one local fixture" in metadata["limitation"].lower()
