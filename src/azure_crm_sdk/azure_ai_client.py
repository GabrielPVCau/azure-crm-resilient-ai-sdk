"""Reusable Azure OpenAI wrapper with Pydantic output validation and MOCK_AZURE fallback."""

from __future__ import annotations

import json
import os
from typing import Literal

from openai import AzureOpenAI
from pydantic import BaseModel, Field

from azure_crm_sdk.crm_connector import CRMSnapshot


class CRMInsightResponse(BaseModel):
    """Structured Pydantic output contract for CRM AI analysis."""

    summary: str = Field(..., min_length=1)
    recommended_actions: list[str] = Field(default_factory=list)
    risk_level: Literal["low", "medium", "high"]
    total_pipeline_value: float = Field(..., ge=0.0)
    records_analyzed: int = Field(..., ge=0)
    regions_included: list[str] = Field(default_factory=list)
    model_used: str = Field(..., min_length=1)
    mock_mode: bool


class AzureOpenAIConfig(BaseModel):
    """Configuration for Azure OpenAI client."""

    endpoint: str = ""
    api_key: str = ""
    deployment: str = "gpt-4o-mini"
    api_version: str = "2024-08-01-preview"
    mock_azure: bool = True

    @classmethod
    def from_env(cls) -> AzureOpenAIConfig:
        mock_flag = os.getenv("MOCK_AZURE", "true").strip().lower() in {"1", "true", "yes"}
        return cls(
            endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", ""),
            api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
            deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini"),
            api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-08-01-preview"),
            mock_azure=mock_flag,
        )


class AzureCRMClient:
    """Reusable Azure OpenAI wrapper with deterministic MOCK_AZURE fallback for CI."""

    def __init__(self, config: AzureOpenAIConfig | None = None) -> None:
        self.config = config or AzureOpenAIConfig.from_env()
        self._client: AzureOpenAI | None = None
        if not self.config.mock_azure:
            if not self.config.endpoint or not self.config.api_key:
                raise ValueError(
                    "AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY must be set "
                    "when MOCK_AZURE is disabled."
                )
            self._client = AzureOpenAI(
                azure_endpoint=self.config.endpoint,
                api_key=self.config.api_key,
                api_version=self.config.api_version,
            )

    def analyze_crm_context(self, query: str, snapshot: CRMSnapshot) -> CRMInsightResponse:
        """Analyze pre-filtered CRM records and return a validated CRMInsightResponse."""
        if self.config.mock_azure or self._client is None:
            return self._deterministic_mock_analysis(query, snapshot)

        system_prompt = (
            "You are an enterprise CRM revenue operations analyst. "
            "Respond strictly with valid JSON matching the CRMInsightResponse schema: "
            "{summary, recommended_actions, risk_level ('low'|'medium'|'high'), "
            "total_pipeline_value, records_analyzed, regions_included, model_used, mock_mode}."
        )
        user_payload = {
            "query": query,
            "crm_context": snapshot.model_dump(),
        }

        completion = self._client.chat.completions.create(
            model=self.config.deployment,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload)},
            ],
        )
        raw_content = completion.choices[0].message.content or "{}"
        parsed = json.loads(raw_content)
        parsed.setdefault("model_used", self.config.deployment)
        parsed["mock_mode"] = False
        return CRMInsightResponse.model_validate(parsed)

    def _deterministic_mock_analysis(
        self,
        query: str,
        snapshot: CRMSnapshot,
    ) -> CRMInsightResponse:
        total_pipeline = round(sum(lead.estimated_value for lead in snapshot.leads), 2)
        records_count = (
            len(snapshot.leads) + len(snapshot.accounts) + len(snapshot.commissions)
        )
        regions = sorted(
            {
                *(lead.region for lead in snapshot.leads),
                *(acc.region for acc in snapshot.accounts),
                *(comm.region for comm in snapshot.commissions),
            }
        )

        low_health_accounts = [acc for acc in snapshot.accounts if acc.health_score < 60]
        if len(low_health_accounts) >= 2 or records_count == 0:
            risk_level: Literal["low", "medium", "high"] = "high"
        elif low_health_accounts:
            risk_level = "medium"
        else:
            risk_level = "low"

        actions: list[str] = []
        if snapshot.leads:
            top_lead = max(snapshot.leads, key=lambda item: item.estimated_value)
            actions.append(
                f"Prioritize {top_lead.company} ({top_lead.region}) "
                f"estimated at ${top_lead.estimated_value:,.2f}."
            )
        if low_health_accounts:
            names = ", ".join(acc.name for acc in low_health_accounts)
            actions.append(f"Schedule executive check-in for at-risk accounts: {names}.")
        pending_comms = [c for c in snapshot.commissions if c.status.lower() == "pending"]
        if pending_comms:
            actions.append(
                f"Review {len(pending_comms)} pending commission payout(s) for reconciliation."
            )
        if not actions:
            actions.append("No authorized CRM records found for the requested scope.")

        region_label = ", ".join(regions) if regions else "none"
        summary = (
            f"Analyzed {records_count} authorized CRM record(s) across region(s) "
            f"[{region_label}] for query '{query}'. "
            f"Total qualified pipeline value is ${total_pipeline:,.2f}."
        )

        return CRMInsightResponse.model_validate(
            {
                "summary": summary,
                "recommended_actions": actions,
                "risk_level": risk_level,
                "total_pipeline_value": total_pipeline,
                "records_analyzed": records_count,
                "regions_included": regions,
                "model_used": f"{self.config.deployment}-mock",
                "mock_mode": True,
            }
        )
