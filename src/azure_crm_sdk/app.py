"""FastAPI service exposing /health and /assistant/crm endpoints."""

from __future__ import annotations

import os
import uuid

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from azure_crm_sdk.azure_ai_client import AzureCRMClient, CRMInsightResponse
from azure_crm_sdk.crm_connector import CRMConnector, CRMSnapshot
from azure_crm_sdk.http_client import ResilientHttpClient
from azure_crm_sdk.rbac import RBACAccessDeniedError, RBACPolicy, Role, UserPrincipal


class CRMAssistantRequest(BaseModel):
    """Request payload for /assistant/crm."""

    user_id: str = Field(..., min_length=1)
    role: Role
    allowed_regions: list[str] = Field(default_factory=list)
    requested_region: str | None = None
    query: str = Field(..., min_length=1)


class CRMAssistantResponse(BaseModel):
    """Response payload returned by /assistant/crm."""

    request_id: str
    user_id: str
    filtered_regions: list[str]
    insight: CRMInsightResponse


def get_crm_connector() -> CRMConnector:
    base_url = os.getenv("CRM_BASE_URL", "http://localhost:8001")
    timeout = float(os.getenv("CRM_TIMEOUT_SECONDS", "10.0"))
    max_attempts = int(os.getenv("CRM_MAX_RETRIES", "4"))
    http_client = ResilientHttpClient(
        base_url=base_url,
        timeout=timeout,
        max_attempts=max_attempts,
    )
    return CRMConnector(http_client=http_client)


def get_azure_client() -> AzureCRMClient:
    return AzureCRMClient()


def create_app() -> FastAPI:
    """Application factory for the Resilient CRM AI Assistant API."""
    application = FastAPI(
        title="Azure CRM Resilient AI SDK",
        version="0.1.0",
        description=(
            "Resilient Azure OpenAI & CRM REST SDK with 429/5xx exponential backoff, "
            "structured JSON logging, and pre-filtering RBAC."
        ),
    )

    @application.get("/health")
    def health() -> dict[str, object]:
        client = get_azure_client()
        return {
            "status": "ok",
            "service": "azure-crm-resilient-ai-sdk",
            "mock_azure": client.config.mock_azure,
        }

    @application.post("/assistant/crm", response_model=CRMAssistantResponse)
    def assistant_crm(
        payload: CRMAssistantRequest,
        connector: CRMConnector = Depends(get_crm_connector),
        ai_client: AzureCRMClient = Depends(get_azure_client),
    ) -> CRMAssistantResponse:
        request_id = str(uuid.uuid4())
        principal = UserPrincipal(
            user_id=payload.user_id,
            role=payload.role,
            allowed_regions=payload.allowed_regions,
        )

        try:
            RBACPolicy.validate_region_access(principal, payload.requested_region)
        except RBACAccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        raw_snapshot = connector.fetch_snapshot(
            region=payload.requested_region,
            request_id=request_id,
        )

        # Pre-filter CRM records BEFORE building the LLM prompt context.
        filtered_snapshot = CRMSnapshot(
            leads=RBACPolicy.filter_records(principal, raw_snapshot.leads),
            accounts=RBACPolicy.filter_records(principal, raw_snapshot.accounts),
            commissions=RBACPolicy.filter_records(principal, raw_snapshot.commissions),
        )

        insight = ai_client.analyze_crm_context(
            query=payload.query,
            snapshot=filtered_snapshot,
        )

        return CRMAssistantResponse(
            request_id=request_id,
            user_id=principal.user_id,
            filtered_regions=insight.regions_included,
            insight=insight,
        )

    return application


app = create_app()
