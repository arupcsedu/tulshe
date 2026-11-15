"""D1: schema-check actual HTTP responses, beyond validating their canned fixtures."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
import pytest

ROOT = Path(__file__).resolve().parents[3]


def validate(payload, name):
    contract = json.loads((ROOT / "contracts/openapi.json").read_text())
    schema = {"$ref": f"#/components/schemas/{name}", "components": contract["components"]}
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(payload)


@pytest.mark.parametrize("path,name", [
    ("/v1/me", "SessionSnapshot"),
    ("/v1/workspaces", "WorkspaceList"),
    ("/v1/capabilities", "Capabilities"),
    ("/v1/billing/credits", "Credits"),
    ("/v1/projects", "ProjectList"),
    ("/v1/jobs", "JobList"),
])
def test_runtime_read_responses_match_openapi(alice, path, name):
    response = alice.request("GET", path)
    assert response.status_code == 200, response.text
    validate(response.json(), name)


def test_project_quote_and_job_match_shared_contract(alice):
    project = alice.create_project()
    validate(project, "Project")
    quote = alice.quote(project)
    validate(quote, "Quote")
    response = alice.submit(quote)
    assert response.status_code in (200, 201, 202), response.text
    job = response.json()
    validate(job, "Job")
    assert job["release_id"] == quote["release_id"]
    assert job["max_credits"] == quote["max_credits"]
    response = alice.request("POST", f"/v1/jobs/{job['id']}/cancel")
    assert response.status_code in (200, 202), response.text
    validate(response.json(), "Job")
