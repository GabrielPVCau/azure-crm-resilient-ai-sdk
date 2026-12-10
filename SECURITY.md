# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 0.1.x   | Yes       |

## Security Design Principles

- **RBAC Pre-Filtering**: Region and role checks are enforced *before* CRM records are serialized into LLM prompts, preventing cross-tenant or cross-region data leakage.
- **No Hardcoded Secrets**: Azure OpenAI credentials and CRM tokens are loaded exclusively via environment variables.
- **Zero-Cost CI Mode**: `MOCK_AZURE=true` allows full pipeline verification without live API keys.

## Reporting a Vulnerability

If you discover a security vulnerability, please open a private security advisory on GitHub or contact the maintainer directly rather than filing a public issue.
