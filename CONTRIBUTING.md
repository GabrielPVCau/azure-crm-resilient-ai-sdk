# Contributing to azure-crm-resilient-ai-sdk

Thank you for your interest in contributing!

## Development Setup

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Quality Checks

Before opening a pull request, ensure both linting and the test suite pass:

```bash
ruff check .
python -m pytest -v
```

## Pull Request Guidelines

1. Keep PRs focused and well-scoped.
2. Add or update unit tests for any behavioral changes (use `httpx.MockTransport` and `MOCK_AZURE=true` so CI remains deterministic and zero-cost).
3. Never commit secrets, API keys, or `.env` files.
4. Follow existing typing and Pydantic validation conventions.
