"""Mock CRM REST API simulating multi-region records and 429 rate-limit bursts."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Query, Response

SAMPLE_LEADS = [
    {
        "id": "lead-na-1",
        "company": "Northwind Logistics",
        "region": "NA",
        "stage": "Negotiation",
        "estimated_value": 125000.0,
        "owner_id": "rep-na-1",
    },
    {
        "id": "lead-latam-1",
        "company": "Andes Cloud Corp",
        "region": "LATAM",
        "stage": "Proposal",
        "estimated_value": 85000.0,
        "owner_id": "rep-latam-1",
    },
    {
        "id": "lead-emea-1",
        "company": "EuroFin Systems",
        "region": "EMEA",
        "stage": "Discovery",
        "estimated_value": 210000.0,
        "owner_id": "rep-emea-1",
    },
]

SAMPLE_ACCOUNTS = [
    {
        "id": "acc-na-1",
        "name": "Contoso Retail",
        "region": "NA",
        "tier": "Enterprise",
        "annual_recurring_revenue": 420000.0,
        "health_score": 88,
    },
    {
        "id": "acc-latam-1",
        "name": "Mercado Sul",
        "region": "LATAM",
        "tier": "Growth",
        "annual_recurring_revenue": 160000.0,
        "health_score": 52,
    },
    {
        "id": "acc-emea-1",
        "name": "Nordic Telecom",
        "region": "EMEA",
        "tier": "Enterprise",
        "annual_recurring_revenue": 540000.0,
        "health_score": 91,
    },
]

SAMPLE_COMMISSIONS = [
    {
        "id": "comm-na-1",
        "rep_id": "rep-na-1",
        "region": "NA",
        "deal_id": "deal-101",
        "amount": 12500.0,
        "status": "approved",
    },
    {
        "id": "comm-latam-1",
        "rep_id": "rep-latam-1",
        "region": "LATAM",
        "deal_id": "deal-202",
        "amount": 8500.0,
        "status": "pending",
    },
    {
        "id": "comm-emea-1",
        "rep_id": "rep-emea-1",
        "region": "EMEA",
        "deal_id": "deal-303",
        "amount": 21000.0,
        "status": "pending",
    },
]


class RateLimitSimulator:
    """Simulates transient 429 rate-limit bursts for chaos testing."""

    def __init__(self, burst_every_n: int = 0) -> None:
        self.burst_every_n = burst_every_n
        self._counter = 0

    def check(self, response: Response) -> None:
        self._counter += 1
        if self.burst_every_n > 0 and self._counter % self.burst_every_n == 0:
            response.headers["Retry-After"] = "0.05"
            raise HTTPException(
                status_code=429,
                detail="Simulated CRM upstream rate limit burst",
                headers={"Retry-After": "0.05"},
            )


def create_mock_crm_app(burst_every_n: int = 3) -> FastAPI:
    """Create a FastAPI mock CRM server with configurable 429 burst simulation."""
    app = FastAPI(title="Mock CRM Upstream API", version="0.1.0")
    simulator = RateLimitSimulator(burst_every_n=burst_every_n)

    def _filter(items: list[dict], region: str | None) -> list[dict]:
        if not region:
            return items
        target = region.strip().upper()
        return [item for item in items if item["region"].upper() == target]

    @app.get("/api/v1/leads")
    def list_leads(response: Response, region: str | None = Query(default=None)) -> list[dict]:
        simulator.check(response)
        return _filter(SAMPLE_LEADS, region)

    @app.get("/api/v1/accounts")
    def list_accounts(response: Response, region: str | None = Query(default=None)) -> list[dict]:
        simulator.check(response)
        return _filter(SAMPLE_ACCOUNTS, region)

    @app.get("/api/v1/commissions")
    def list_commissions(
        response: Response,
        region: str | None = Query(default=None),
    ) -> list[dict]:
        simulator.check(response)
        return _filter(SAMPLE_COMMISSIONS, region)

    return app


mock_crm_app = create_mock_crm_app()
