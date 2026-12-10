"""Resilient HTTP client with exponential backoff and structured JSON logging."""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 502, 503})


class RetryableHttpError(Exception):
    """Raised when an upstream HTTP response triggers a retryable status code."""

    def __init__(
        self,
        status_code: int,
        endpoint: str,
        retry_after: float | None = None,
        message: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.endpoint = endpoint
        self.retry_after = retry_after
        super().__init__(message or f"Retryable HTTP {status_code} from {endpoint}")


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line structured JSON objects."""

    _EXTRA_FIELDS = (
        "request_id",
        "method",
        "endpoint",
        "status_code",
        "latency_ms",
        "attempt",
        "event",
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in self._EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        return json.dumps(payload, default=str)


def get_structured_logger(name: str = "azure_crm_sdk.http") -> logging.Logger:
    """Return a logger configured with structured JSON output."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        parsed = float(header_value.strip())
        return parsed if parsed >= 0 else None
    except ValueError:
        return None


class _RetryAfterOrExponentialWait:
    """Wait strategy honoring Retry-After header when present, else exponential backoff."""

    def __init__(self, backoff_min: float, backoff_max: float) -> None:
        self._exp = wait_exponential(multiplier=backoff_min, min=backoff_min, max=backoff_max)
        self._backoff_max = backoff_max

    def __call__(self, retry_state: RetryCallState) -> float:
        outcome = retry_state.outcome
        if outcome is not None and outcome.failed:
            exc = outcome.exception()
            if isinstance(exc, RetryableHttpError) and exc.retry_after is not None:
                return min(exc.retry_after, self._backoff_max)
        return self._exp(retry_state)


class ResilientHttpClient:
    """HTTP client wrapping httpx with tenacity retry/backoff and structured JSON logs."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 10.0,
        max_attempts: int = 4,
        backoff_min: float = 0.2,
        backoff_max: float = 4.0,
        headers: dict[str, str] | None = None,
        transport: httpx.BaseTransport | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.backoff_min = backoff_min
        self.backoff_max = backoff_max
        self.logger = logger or get_structured_logger()
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers=headers,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ResilientHttpClient:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def request(
        self,
        method: str,
        endpoint: str,
        *,
        request_id: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Execute an HTTP request with retry/backoff for 429, 502, 503, and network timeouts."""
        req_id = request_id or str(uuid.uuid4())
        merged_headers = {"X-Request-ID": req_id}
        if headers:
            merged_headers.update(headers)

        retrying = Retrying(
            retry=retry_if_exception_type(
                (RetryableHttpError, httpx.TimeoutException, httpx.ConnectError)
            ),
            stop=stop_after_attempt(self.max_attempts),
            wait=_RetryAfterOrExponentialWait(self.backoff_min, self.backoff_max),
            reraise=True,
        )

        for attempt in retrying:
            with attempt:
                attempt_num = attempt.retry_state.attempt_number
                start = time.perf_counter()
                try:
                    response = self._client.request(
                        method=method.upper(),
                        url=endpoint,
                        params=params,
                        json=json_body,
                        headers=merged_headers,
                    )
                except (httpx.TimeoutException, httpx.ConnectError) as exc:
                    latency_ms = round((time.perf_counter() - start) * 1000, 2)
                    self.logger.warning(
                        "HTTP transport error",
                        extra={
                            "request_id": req_id,
                            "method": method.upper(),
                            "endpoint": endpoint,
                            "status_code": 0,
                            "latency_ms": latency_ms,
                            "attempt": attempt_num,
                            "event": "http_transport_error",
                        },
                    )
                    raise exc

                latency_ms = round((time.perf_counter() - start) * 1000, 2)

                if response.status_code in RETRYABLE_STATUS_CODES:
                    retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                    self.logger.warning(
                        "Retryable HTTP status received",
                        extra={
                            "request_id": req_id,
                            "method": method.upper(),
                            "endpoint": endpoint,
                            "status_code": response.status_code,
                            "latency_ms": latency_ms,
                            "attempt": attempt_num,
                            "event": "http_retryable_status",
                        },
                    )
                    raise RetryableHttpError(
                        status_code=response.status_code,
                        endpoint=endpoint,
                        retry_after=retry_after,
                    )

                self.logger.info(
                    "HTTP request completed",
                    extra={
                        "request_id": req_id,
                        "method": method.upper(),
                        "endpoint": endpoint,
                        "status_code": response.status_code,
                        "latency_ms": latency_ms,
                        "attempt": attempt_num,
                        "event": "http_response",
                    },
                )
                response.raise_for_status()
                return response

        raise RuntimeError("Unreachable retry loop exit")  # pragma: no cover

    def get(
        self,
        endpoint: str,
        *,
        request_id: str | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        return self.request(
            "GET",
            endpoint,
            request_id=request_id,
            params=params,
            headers=headers,
        )

    def post(
        self,
        endpoint: str,
        *,
        request_id: str | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        return self.request(
            "POST",
            endpoint,
            request_id=request_id,
            json_body=json_body,
            headers=headers,
        )
