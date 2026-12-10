[🇺🇸 English](README.md) · [🇧🇷 Português](README.pt-BR.md)

# Azure CRM Resilient AI SDK

[![CI](https://github.com/GabrielPVCau/azure-crm-resilient-ai-sdk/actions/workflows/ci.yml/badge.svg)](https://github.com/GabrielPVCau/azure-crm-resilient-ai-sdk/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![httpx](https://img.shields.io/badge/httpx-0.27%2B-informational.svg)](https://www.python-httpx.org/)
[![Tenacity](https://img.shields.io/badge/tenacity-retry%20%2F%20backoff-orange.svg)](https://tenacity.readthedocs.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Um SDK em Python & FastAPI de nível de produção para construir assistentes de IA resilientes e seguros sobre APIs REST de CRM e Azure OpenAI.

Ele combina **retentativas com backoff exponencial** (`429`, `502`, `503`), **telemetria em JSON estruturado**, **RBAC com pré-filtragem** (aplicado *antes* de montar o contexto do LLM) e **contratos estritos com Pydantic** com modo determinístico `MOCK_AZURE=true` para CI sem custo.

---

## Arquitetura e Fluxo de Requisição

```mermaid
sequenceDiagram
    autonumber
    participant Client as Cliente / UI
    participant API as FastAPI (/assistant/crm)
    participant RBAC as Pré-Filtro RBAC
    participant HTTP as ResilientHttpClient (httpx + tenacity)
    participant CRM as API REST do CRM
    participant AI as Azure OpenAI (ou MOCK_AZURE)

    Client->>API: POST /assistant/crm (user_id, role, allowed_regions, query)
    API->>RBAC: validate_region_access(principal, requested_region)
    alt Região Não Autorizada
        RBAC-->>API: RBACAccessDeniedError
        API-->>Client: 403 Forbidden
    end
    API->>HTTP: fetch_snapshot(region, request_id)
    HTTP->>CRM: GET /api/v1/leads, /accounts, /commissions
    CRM-->>HTTP: 429 Too Many Requests (Retry-After)
    Note over HTTP: Backoff exponencial + log JSON
    HTTP->>CRM: Retentativa GET
    CRM-->>HTTP: 200 OK (registros do CRM)
    HTTP-->>API: CRMSnapshot
    API->>RBAC: filter_records(principal, raw_snapshot)
    Note over RBAC: Remove regiões não autorizadas ANTES do prompt do LLM
    API->>AI: analyze_crm_context(query, filtered_snapshot)
    AI-->>API: CRMInsightResponse validado (Pydantic)
    API-->>Client: 200 OK (request_id, filtered_regions, insight)
```

---

## Principais Recursos

- **Transporte HTTP Resiliente (`ResilientHttpClient`)**: Baseado em `httpx` + `tenacity` com timeouts configuráveis, suporte ao cabeçalho `Retry-After` e backoff exponencial para `429`, `502`, `503` e erros transitórios de rede.
- **Observabilidade em JSON Estruturado**: Cada tentativa HTTP emite logs JSON em linha única com `request_id`, `endpoint`, `status_code`, `latency_ms`, `attempt` e `event`.
- **RBAC com Pré-Filtragem (`RBACPolicy`)**: Valida solicitações explícitas de região (`403 Forbidden` em acessos entre regiões) e filtra registros por `allowed_regions` *antes* que qualquer dado entre no contexto do LLM.
- **Azure OpenAI + Contratos Pydantic (`AzureCRMClient`)**: Garante a validação do schema `CRMInsightResponse` em toda resposta e oferece `MOCK_AZURE=true` para desenvolvimento local e CI determinísticos e gratuitos.
- **Upstream Simulado para Testes de Caos (`mock_crm_api.py`)**: Simula dados multi-região (`NA`, `LATAM`, `EMEA`) e rajadas configuráveis de rate-limit `429`.

---

## Início Rápido

### 1. Instalar Dependências

```bash
git clone https://github.com/GabrielPVCau/azure-crm-resilient-ai-sdk.git
cd azure-crm-resilient-ai-sdk
python -m venv .venv
source .venv/bin/activate  # No Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

### 2. Rodar Linter e Testes (Modo CI Sem Custo)

```bash
ruff check .
python -m pytest -v
```

### 3. Executar o CRM Simulado e o Assistente Localmente

Terminal 1 (CRM Simulado com rajada `429` a cada 3 requisições):

```bash
uvicorn azure_crm_sdk.mock_crm_api:mock_crm_app --port 8001 --reload
```

Terminal 2 (API do Assistente com `MOCK_AZURE=true`):

```bash
export MOCK_AZURE=true
export CRM_BASE_URL=http://localhost:8001
uvicorn azure_crm_sdk.app:app --port 8000 --reload
```

Testar os endpoints:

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

## Estrutura do Projeto

```text
azure-crm-resilient-ai-sdk/
├── .github/
│   ├── workflows/ci.yml        # Matriz Ruff + Pytest (Python 3.11 & 3.12)
│   └── dependabot.yml          # Atualizações automáticas de pip e GitHub Actions
├── src/azure_crm_sdk/
│   ├── __init__.py             # Exports públicos do SDK
│   ├── app.py                  # Serviço FastAPI (/health, /assistant/crm)
│   ├── azure_ai_client.py      # Wrapper AzureOpenAI + MOCK_AZURE + contrato Pydantic
│   ├── crm_connector.py        # Adaptador REST limpo (leads, accounts, commissions)
│   ├── http_client.py          # ResilientHttpClient (httpx + tenacity + logs JSON)
│   ├── mock_crm_api.py         # CRM simulado para testes de caos (rajadas 429)
│   └── rbac.py                 # Política RBAC de pré-filtragem
├── tests/
│   └── test_resilient_sdk.py   # Suíte de testes com MockTransport e TestClient
├── .env.example
├── CONTRIBUTING.md
├── LICENSE
├── pyproject.toml
├── README.md
├── README.pt-BR.md
└── SECURITY.md
```

---

## Cenários de Teste de Caos

| Cenário | Mecanismo | Comportamento Esperado |
| --- | --- | --- |
| **Rajada `429` no Upstream** | `mock_crm_api.py` ou `httpx.MockTransport` retorna `429` com `Retry-After` | `ResilientHttpClient` aplica backoff, tenta novamente até `max_attempts` e recupera com `200 OK` |
| **Erros `502` / `503`** | Upstream retorna `502` seguido de `503` | Backoff exponencial repete de forma transparente e conclui com sucesso |
| **Tentativa de Vazamento Entre Regiões** | Gerente `LATAM` consulta `EMEA` ou upstream retorna múltiplas regiões | Requisição explícita retorna `403 Forbidden`; payloads não filtrados são removidos antes do prompt |
| **Saída Inválida do LLM** | Payload malformado ou com valor negativo | `CRMInsightResponse` dispara `pydantic.ValidationError` |

---

## Exemplo de Logs JSON Estruturados

```json
{"timestamp": "2026-12-10T01:30:00.120411+00:00", "level": "WARNING", "logger": "azure_crm_sdk.http", "message": "Retryable HTTP status received", "request_id": "req-429-test", "method": "GET", "endpoint": "/api/v1/leads", "status_code": 429, "latency_ms": 1.42, "attempt": 1, "event": "http_retryable_status"}
{"timestamp": "2026-12-10T01:30:00.132890+00:00", "level": "INFO", "logger": "azure_crm_sdk.http", "message": "HTTP request completed", "request_id": "req-429-test", "method": "GET", "endpoint": "/api/v1/leads", "status_code": 200, "latency_ms": 0.98, "attempt": 2, "event": "http_response"}
```

---

## Configuração

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `MOCK_AZURE` | `true` | Ativa o fallback determinístico sem custo do Azure OpenAI |
| `AZURE_OPENAI_ENDPOINT` | `""` | URL do endpoint do recurso Azure OpenAI |
| `AZURE_OPENAI_API_KEY` | `""` | Chave da API do Azure OpenAI (obrigatória se `MOCK_AZURE=false`) |
| `AZURE_OPENAI_DEPLOYMENT` | `gpt-4o-mini` | Nome do deployment no Azure OpenAI |
| `CRM_BASE_URL` | `http://localhost:8001` | URL base da API REST do CRM |
| `CRM_TIMEOUT_SECONDS` | `10.0` | Timeout de requisição HTTP em segundos |
| `CRM_MAX_RETRIES` | `4` | Máximo de tentativas para `429` / `502` / `503` |
