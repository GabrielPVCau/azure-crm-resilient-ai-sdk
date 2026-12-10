"""Unit and integration tests for azure-crm-resilient-ai-sdk."""

from __future__ import annotations

import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from azure_crm_sdk.app import create_app, get_azure_client, get_crm_connector
from azure_crm_sdk.azure_ai_client import AzureCRMClient, AzureOpenAIConfig, CRMInsightResponse
from azure_crm_sdk.crm_connector import CRMConnector, CRMSnapshot, Lead
from azure_crm_sdk.http_client import (
    ResilientHttpClient,
    RetryableHttpError,
    StructuredJsonFormatter,
)
from azure_crm_sdk.mock_crm_api import SAMPLE_ACCOUNTS, SAMPLE_COMMISSIONS, SAMPLE_LEADS
from azure_crm_sdk.rbac import RBACAccessDeniedError, RBACPolicy, Role, UserPrincipal


def test_http_client_recovers_from_429_burst(caplog: pytest.LogCaptureFixture) -> None:
    """Verify ResilientHttpClient retries 429 responses and logs structured JSON fields."""
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts <= 2:
            return httpx.Response(
                status_code=429,
                headers={"Retry-After": "0.01"},
                json={"detail": "rate limited"},
            )
        return httpx.Response(status_code=200, json={"ok": True, "attempts": attempts})

    logger = logging.getLogger("test.resilient.http")
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = True

    transport = httpx.MockTransport(handler)
    with (
        ResilientHttpClient(
            base_url="https://crm.example.test",
            max_attempts=4,
            backoff_min=0.01,
            backoff_max=0.05,
            transport=transport,
            logger=logger,
        ) as client,
        caplog.at_level(logging.INFO, logger="test.resilient.http"),
    ):
        resp = client.get("/api/v1/leads", request_id="req-429-test")

    assert resp.status_code == 200
    assert resp.json()["attempts"] == 3
    assert attempts == 3

    formatter = StructuredJsonFormatter()
    parsed_logs = [json.loads(formatter.format(rec)) for rec in caplog.records]
    assert len(parsed_logs) == 3
    assert [entry["status_code"] for entry in parsed_logs] == [429, 429, 200]
    for entry in parsed_logs:
        assert entry["request_id"] == "req-429-test"
        assert entry["endpoint"] == "/api/v1/leads"
        assert isinstance(entry["latency_ms"], float)


def test_http_client_recovers_from_502_and_503() -> None:
    """Verify 502 and 503 transient errors are retried with exponential backoff."""
    statuses = iter([502, 503, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        code = next(statuses)
        if code != 200:
            return httpx.Response(status_code=code, json={"error": "upstream unavailable"})
        return httpx.Response(status_code=200, json={"status": "recovered"})

    with ResilientHttpClient(
        base_url="https://crm.example.test",
        max_attempts=4,
        backoff_min=0.01,
        backoff_max=0.05,
        transport=httpx.MockTransport(handler),
    ) as client:
        resp = client.get("/api/v1/accounts")

    assert resp.status_code == 200
    assert resp.json()["status"] == "recovered"


def test_http_client_exhausts_retries_and_raises() -> None:
    """Verify RetryableHttpError is raised when all retry attempts are exhausted."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=429, headers={"Retry-After": "0.01"})

    with (
        ResilientHttpClient(
            base_url="https://crm.example.test",
            max_attempts=2,
            backoff_min=0.01,
            backoff_max=0.02,
            transport=httpx.MockTransport(handler),
        ) as client,
        pytest.raises(RetryableHttpError) as exc_info,
    ):
        client.get("/api/v1/commissions")

    assert exc_info.value.status_code == 429


def test_rbac_blocks_cross_region_leak() -> None:
    """Verify RBAC pre-filtering strips unauthorized regions before LLM context creation."""
    principal = UserPrincipal(
        user_id="user-latam-01",
        role=Role.REGIONAL_MANAGER,
        allowed_regions=["LATAM"],
    )
    leads = [Lead.model_validate(item) for item in SAMPLE_LEADS]

    filtered = RBACPolicy.filter_records(principal, leads)

    assert len(filtered) == 1
    assert filtered[0].region == "LATAM"
    assert all(lead.region == "LATAM" for lead in filtered)

    with pytest.raises(RBACAccessDeniedError):
        RBACPolicy.validate_region_access(principal, "EMEA")


def test_rbac_admin_wildcard_access() -> None:
    """Verify ADMIN role with wildcard access retains all regional records."""
    admin = UserPrincipal(user_id="admin-01", role=Role.ADMIN, allowed_regions=["*"])
    leads = [Lead.model_validate(item) for item in SAMPLE_LEADS]

    RBACPolicy.validate_region_access(admin, "EMEA")
    filtered = RBACPolicy.filter_records(admin, leads)
    assert len(filtered) == len(SAMPLE_LEADS)


def test_pydantic_contract_validation() -> None:
    """Verify AzureCRMClient deterministic mock output and strict Pydantic validation."""
    client = AzureCRMClient(AzureOpenAIConfig(mock_azure=True, deployment="gpt-4o-mini"))
    snapshot = CRMSnapshot(leads=[Lead.model_validate(SAMPLE_LEADS[1])])

    result = client.analyze_crm_context("Summarize LATAM pipeline", snapshot)
    assert isinstance(result, CRMInsightResponse)
    assert result.mock_mode is True
    assert result.regions_included == ["LATAM"]
    assert result.total_pipeline_value == 85000.0

    with pytest.raises(ValidationError):
        CRMInsightResponse.model_validate(
            {
                "summary": "Invalid risk level",
                "recommended_actions": [],
                "risk_level": "critical",
                "total_pipeline_value": -10.0,
                "records_analyzed": 1,
                "regions_included": ["NA"],
                "model_used": "gpt-4o-mini",
                "mock_mode": True,
            }
        )


def test_fastapi_assistant_end_to_end_with_429_burst_and_rbac() -> None:
    """Verify FastAPI /health and /assistant/crm with 429 burst recovery and RBAC filtering."""
    call_count = 0

    def mock_crm_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        # Simulate transient 429 burst on the first request
        if call_count == 1:
            return httpx.Response(status_code=429, headers={"Retry-After": "0.01"})

        path = request.url.path
        if path == "/api/v1/leads":
            return httpx.Response(status_code=200, json=SAMPLE_LEADS)
        if path == "/api/v1/accounts":
            return httpx.Response(status_code=200, json=SAMPLE_ACCOUNTS)
        if path == "/api/v1/commissions":
            return httpx.Response(status_code=200, json=SAMPLE_COMMISSIONS)
        return httpx.Response(status_code=404, json={"detail": "Not found"})

    app = create_app()
    http_client = ResilientHttpClient(
        base_url="https://crm.example.test",
        max_attempts=4,
        backoff_min=0.01,
        backoff_max=0.05,
        transport=httpx.MockTransport(mock_crm_handler),
    )
    app.dependency_overrides[get_crm_connector] = lambda: CRMConnector(http_client=http_client)
    app.dependency_overrides[get_azure_client] = lambda: AzureCRMClient(
        AzureOpenAIConfig(mock_azure=True)
    )

    test_client = TestClient(app)

    health_resp = test_client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"

    # Authorized LATAM user: receives only LATAM records even though upstream returned all regions
    ok_resp = test_client.post(
        "/assistant/crm",
        json={
            "user_id": "mgr-latam",
            "role": "regional_manager",
            "allowed_regions": ["LATAM"],
            "query": "What is my regional pipeline and risk status?",
        },
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["filtered_regions"] == ["LATAM"]
    assert body["insight"]["regions_included"] == ["LATAM"]
    assert body["insight"]["records_analyzed"] == 3
    assert body["insight"]["total_pipeline_value"] == 85000.0
    assert body["insight"]["risk_level"] == "medium"

    # Cross-region explicit request must be blocked with 403 Forbidden
    forbidden_resp = test_client.post(
        "/assistant/crm",
        json={
            "user_id": "mgr-latam",
            "role": "regional_manager",
            "allowed_regions": ["LATAM"],
            "requested_region": "EMEA",
            "query": "Show EMEA pipeline",
        },
    )
    assert forbidden_resp.status_code == 403
