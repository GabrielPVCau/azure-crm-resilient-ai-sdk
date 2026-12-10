[🇺🇸 English](README.md) · [🇧🇷 Português](README.pt-BR.md)

# Azure CRM Resilient AI SDK

[![CI](https://github.com/GabrielPVCau/azure-crm-resilient-ai-sdk/actions/workflows/ci.yml/badge.svg)](https://github.com/GabrielPVCau/azure-crm-resilient-ai-sdk/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![httpx](https://img.shields.io/badge/httpx-0.27%2B-informational.svg)](https://www.python-httpx.org/)
[![Tenacity](https://img.shields.io/badge/tenacity-retry%20%2F%20backoff-orange.svg)](https://tenacity.readthedocs.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A production-grade Python & FastAPI SDK for building resilient, enterprise-safe AI assistants over CRM REST APIs and Azure OpenAI.

It combines **exponential backoff retries** (`429`, `502`, `503`), **structured JSON telemetry**, **pre-filtering RBAC** (enforced *before* building LLM context), and **strict Pydantic output contracts** with a deterministic `MOCK_AZURE=true` mode for zero-cost CI.

---

## Architecture & Request Flow

```mermaid
sequenceDiagram
    autonumber
    participant Client as Caller / UI
    participant API as FastAPI (/assistant/crm)
    participant RBAC as RBAC Pre-Filter
    participant HTTP as ResilientHttpClient (httpx + tenacity)
    participant CRM as CRM REST API
    participant AI as Azure OpenAI (or MOCK_AZURE)

    Client->>API: POST /assistant/crm (user_id, role, allowed_regions, query)
    API->>RBAC: validate_region_access(principal, requested_region)
    alt Unauthorized Region
        RBAC-->>API: RBACAccessDeniedError
        API-->>Client: 403 Forbidden
    end
    API->>HTTP: fetch_snapshot(region, request_id)
    HTTP->>CRM: GET /api/v1/leads, /accounts, /commissions
    CRM-->>HTTP: 429 Too Many Requests (Retry-After)
    Note over HTTP: Exponential backoff + JSON log
    HTTP->>CRM: Retry GET
    CRM-->>HTTP: 200 OK (CRM records)
    HTTP-->>API: CRMSnapshot
    API->>RBAC: filter_records(principal, raw_snapshot)
    Note over RBAC: Strip unauthorized regions BEFORE LLM prompt
    API->>AI: analyze_crm_context(query, filtered_snapshot)
    AI-->>API: Validated CRMInsightResponse (Pydantic)
    API-->>Client: 200 OK (request_id, filtered_regions, insight)
```

---

## Key Features

- **Resilient HTTP Transport (`ResilientHttpClient`)**: Built on `httpx` + `tenacity` with configurable timeouts, `Retry-After` header support, and exponential backoff for `429`, `502`, `503`, and transient network errors.
- **Structured JSON Observability**: Every HTTP attempt emits single-line JSON logs containing `request_id`, `endpoint`, `status_code`, `latency_ms`, `attempt`, and `event`.
- **Pre-Filtering RBAC (`RBACPolicy`)**: Validates explicit region requests (`403 Forbidden` on cross-region attempts) and filters CRM records by `allowed_regions` *before* any data enters the LLM context.
- **Azure OpenAI + Pydantic Contracts (`AzureCRMClient`)**: Enforces `CRMInsightResponse` schema validation on every response and provides `MOCK_AZURE=true` for deterministic, zero-cost local development and CI.
- **Chaos-Ready Mock Upstream (`mock_crm_api.py`)**: Simulates multi-region CRM data (`NA`, `LATAM`, `EMEA`) and configurable `429` rate-limit bursts.

---

## Quickstart

### 1. Install Dependencies

```bash
git clone https://github.com/GabrielPVCau/azure-crm-resilient-ai-sdk.git
cd azure-crm-resilient-ai-sdk
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

### 2. Run Linter & Tests (Zero-Cost CI Mode)

```bash
ruff check .
python -m pytest -v
```

### 3. Run the Mock CRM API & Assistant Service Locally

Terminal 1 (Mock CRM with `429` burst every 3rd request):

```bash
uvicorn azure_crm_sdk.mock_crm_api:mock_crm_app --port 8001 --reload
```

Terminal 2 (Assistant API in `MOCK_AZURE=true` mode):

```bash
export MOCK_AZURE=true
export CRM_BASE_URL=http://localhost:8001
uvicorn azure_crm_sdk.app:app --port 8000 --reload
```

Test the endpoints:

```bash
curl http://localhost:8000/health

curl -X POST http://localhost:8000/assistant/crm \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "mgr-latam",
    "role": "regional_manager",
    "allowed_regions": ["LATAM"],
    "query": "Summarize pipeline and account risk"
  }'
```

---

## Project Structure

```text
azure-crm-resilient-ai-sdk/
├── .github/
│   ├── workflows/ci.yml        # Ruff + Pytest matrix (Python 3.11 & 3.12)
│   └── dependabot.yml          # Automated pip & GitHub Actions updates
├── src/azure_crm_sdk/
│   ├── __init__.py             # Public SDK exports
│   ├── app.py                  # FastAPI service (/health, /assistant/crm)
│   ├── azure_ai_client.py      # AzureOpenAI wrapper + MOCK_AZURE + Pydantic contract
│   ├── crm_connector.py        # Clean REST adapter (leads, accounts, commissions)
│   ├── http_client.py          # ResilientHttpClient (httpx + tenacity + JSON logs)
│   ├── mock_crm_api.py         # Chaos-capable mock CRM upstream (429 bursts)
│   └── rbac.py                 # Pre-filtering RBAC policy
├── tests/
│   └── test_resilient_sdk.py   # MockTransport & TestClient test suite
├── .env.example
├── CONTRIBUTING.md
├── LICENSE
├── pyproject.toml
├── README.md
├── README.pt-BR.md
└── SECURITY.md
```

---

## Chaos Test Scenarios

| Scenario | Mechanism | Expected Behavior |
| --- | --- | --- |
| **Upstream `429` Burst** | `mock_crm_api.py` or `httpx.MockTransport` returns `429` with `Retry-After` | `ResilientHttpClient` backs off, retries up to `max_attempts`, and recovers with `200 OK` |
| **Gateway `502` / `503`** | Upstream returns `502` then `503` | Exponential backoff retries transparently and succeeds on recovery |
| **Cross-Region Leak Attempt** | `LATAM` manager queries `EMEA` or upstream returns multi-region records | Explicit request returns `403 Forbidden`; unfiltered upstream payloads are stripped before LLM prompt |
| **Invalid LLM Output** | Malformed or negative-value payload | `CRMInsightResponse` raises `pydantic.ValidationError` |

---

## Sample Structured JSON Logs

```json
{"timestamp": "2026-12-10T01:30:00.120411+00:00", "level": "WARNING", "logger": "azure_crm_sdk.http", "message": "Retryable HTTP status received", "request_id": "req-429-test", "method": "GET", "endpoint": "/api/v1/leads", "status_code": 429, "latency_ms": 1.42, "attempt": 1, "event": "http_retryable_status"}
{"timestamp": "2026-12-10T01:30:00.132890+00:00", "level": "INFO", "logger": "azure_crm_sdk.http", "message": "HTTP request completed", "request_id": "req-429-test", "method": "GET", "endpoint": "/api/v1/leads", "status_code": 200, "latency_ms": 0.98, "attempt": 2, "event": "http_response"}
```

---

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `MOCK_AZURE` | `true` | Enables deterministic zero-cost Azure OpenAI fallback |
| `AZURE_OPENAI_ENDPOINT` | `""` | Azure OpenAI resource endpoint URL |
| `AZURE_OPENAI_API_KEY` | `""` | Azure OpenAI API key (required when `MOCK_AZURE=false`) |
| `AZURE_OPENAI_DEPLOYMENT` | `gpt-4o-mini` | Azure OpenAI deployment name |
| `CRM_BASE_URL` | `http://localhost:8001` | Upstream CRM REST API base URL |
| `CRM_TIMEOUT_SECONDS` | `10.0` | HTTP request timeout in seconds |
| `CRM_MAX_RETRIES` | `4` | Maximum retry attempts for `429` / `502` / `503` |
