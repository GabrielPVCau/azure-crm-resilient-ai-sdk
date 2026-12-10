"""Clean REST adapter for CRM leads, accounts, and commissions."""

from __future__ import annotations

from pydantic import BaseModel, Field

from azure_crm_sdk.http_client import ResilientHttpClient


class Lead(BaseModel):
    """CRM sales lead record."""

    id: str
    company: str
    region: str
    stage: str
    estimated_value: float = Field(ge=0.0)
    owner_id: str


class Account(BaseModel):
    """CRM enterprise account record."""

    id: str
    name: str
    region: str
    tier: str
    annual_recurring_revenue: float = Field(ge=0.0)
    health_score: int = Field(ge=0, le=100)


class Commission(BaseModel):
    """CRM sales commission record."""

    id: str
    rep_id: str
    region: str
    deal_id: str
    amount: float = Field(ge=0.0)
    status: str


class CRMSnapshot(BaseModel):
    """Aggregated CRM records used as pre-filtered LLM context."""

    leads: list[Lead] = Field(default_factory=list)
    accounts: list[Account] = Field(default_factory=list)
    commissions: list[Commission] = Field(default_factory=list)


class CRMConnector:
    """REST adapter for CRM resources backed by ResilientHttpClient."""

    def __init__(self, http_client: ResilientHttpClient) -> None:
        self._http = http_client

    def get_leads(
        self,
        *,
        region: str | None = None,
        request_id: str | None = None,
    ) -> list[Lead]:
        params = {"region": region} if region else None
        resp = self._http.get("/api/v1/leads", request_id=request_id, params=params)
        return [Lead.model_validate(item) for item in resp.json()]

    def get_accounts(
        self,
        *,
        region: str | None = None,
        request_id: str | None = None,
    ) -> list[Account]:
        params = {"region": region} if region else None
        resp = self._http.get("/api/v1/accounts", request_id=request_id, params=params)
        return [Account.model_validate(item) for item in resp.json()]

    def get_commissions(
        self,
        *,
        region: str | None = None,
        request_id: str | None = None,
    ) -> list[Commission]:
        params = {"region": region} if region else None
        resp = self._http.get("/api/v1/commissions", request_id=request_id, params=params)
        return [Commission.model_validate(item) for item in resp.json()]

    def fetch_snapshot(
        self,
        *,
        region: str | None = None,
        request_id: str | None = None,
    ) -> CRMSnapshot:
        return CRMSnapshot(
            leads=self.get_leads(region=region, request_id=request_id),
            accounts=self.get_accounts(region=region, request_id=request_id),
            commissions=self.get_commissions(region=region, request_id=request_id),
        )
