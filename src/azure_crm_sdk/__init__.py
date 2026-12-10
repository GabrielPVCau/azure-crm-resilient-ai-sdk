"""Public exports for azure_crm_sdk."""

from azure_crm_sdk.app import app, create_app
from azure_crm_sdk.azure_ai_client import AzureCRMClient, AzureOpenAIConfig, CRMInsightResponse
from azure_crm_sdk.crm_connector import Account, Commission, CRMConnector, CRMSnapshot, Lead
from azure_crm_sdk.http_client import ResilientHttpClient, RetryableHttpError
from azure_crm_sdk.rbac import RBACAccessDeniedError, RBACPolicy, Role, UserPrincipal

__all__ = [
    "Account",
    "AzureCRMClient",
    "AzureOpenAIConfig",
    "CRMConnector",
    "CRMInsightResponse",
    "CRMSnapshot",
    "Commission",
    "Lead",
    "RBACAccessDeniedError",
    "RBACPolicy",
    "ResilientHttpClient",
    "RetryableHttpError",
    "Role",
    "UserPrincipal",
    "app",
    "create_app",
]
