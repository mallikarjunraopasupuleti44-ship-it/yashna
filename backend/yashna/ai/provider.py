"""Local-only model provider interfaces with strict untrusted output parsing."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from yashna.config import DEFAULT_OLLAMA_URL, validate_loopback_ollama_url

_MAX_RESPONSE_BYTES = 65536


class ModelIntentProposal(BaseModel):
    """Untrusted intent suggestion returned by a local model provider."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    capability: str | None = Field(default=None, max_length=128)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    clarification: str | None = Field(default=None, max_length=256)
    untrusted: Literal[True] = True


class LocalModelProvider(Protocol):
    """Contract for interchangeable local-only language model adapters."""

    @property
    def provider_name(self) -> str: ...

    @property
    def is_local(self) -> bool: ...

    @property
    def enabled(self) -> bool: ...

    async def health_check(self) -> bool: ...

    async def classify_intent(
        self,
        instruction: str,
        allowed_capabilities: Sequence[str],
        deadline_ms: int,
    ) -> ModelIntentProposal: ...


class DisabledLocalModelProvider:
    """Default no-op local provider when no local Ollama model is enabled."""

    @property
    def provider_name(self) -> str:
        return "disabled"

    @property
    def is_local(self) -> bool:
        return True

    @property
    def enabled(self) -> bool:
        return False

    async def health_check(self) -> bool:
        return False

    async def classify_intent(
        self,
        instruction: str,
        allowed_capabilities: Sequence[str],
        deadline_ms: int,
    ) -> ModelIntentProposal:
        return ModelIntentProposal()


class OllamaLocalModelProvider:
    """Loopback-only Ollama adapter for future local intent classification."""

    def __init__(
        self,
        model: str,
        base_url: str = DEFAULT_OLLAMA_URL,
        enabled: bool = True,
        default_timeout_ms: int = 3000,
    ) -> None:
        if not isinstance(model, str) or not model.strip() or len(model.strip()) > 128:
            raise ValueError("Ollama model name must be a non-empty bounded string")
        self._model = model.strip()
        self._base_url = validate_loopback_ollama_url(base_url)
        self._enabled = bool(enabled)
        self._default_timeout_ms = max(200, min(int(default_timeout_ms), 15000))

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def is_local(self) -> bool:
        return True

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def model(self) -> str:
        return self._model

    def _timeout_seconds(self, deadline_ms: int) -> float:
        bounded = max(200, min(int(deadline_ms), self._default_timeout_ms, 15000))
        return bounded / 1000.0

    def _request_json(
        self,
        path: str,
        payload: dict[str, object] | None,
        timeout_s: float,
    ) -> dict[str, object]:
        url = f"{self._base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(
            url,
            data=data,
            headers=headers,
            method="POST" if data is not None else "GET",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read(_MAX_RESPONSE_BYTES + 1)
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise ValueError("Ollama response exceeded maximum size")
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise TypeError("Ollama returned a non-object response")
        return parsed

    async def health_check(self) -> bool:
        if not self._enabled:
            return False
        try:
            await asyncio.to_thread(
                self._request_json,
                "/api/tags",
                None,
                self._timeout_seconds(self._default_timeout_ms),
            )
            return True
        except (OSError, urllib.error.URLError, ValueError, TypeError, TimeoutError):
            return False

    async def classify_intent(
        self,
        instruction: str,
        allowed_capabilities: Sequence[str],
        deadline_ms: int,
    ) -> ModelIntentProposal:
        if not self._enabled or not allowed_capabilities:
            return ModelIntentProposal()

        allowed_list = [c for c in allowed_capabilities if isinstance(c, str)]
        system_prompt = (
            "You classify a user's browser command into one read-only capability.\n"
            f"Allowed capabilities: {json.dumps(allowed_list)}.\n"
            'Return strict JSON only: {"capability": string|null, '
            '"confidence": number, "clarification": string|null}. '
            "Return capability=null when unsure or when a write action is requested."
        )
        payload: dict[str, object] = {
            "model": self._model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": instruction},
            ],
        }
        try:
            response = await asyncio.to_thread(
                self._request_json,
                "/api/chat",
                payload,
                self._timeout_seconds(deadline_ms),
            )
            message = response.get("message")
            content = (
                message.get("content")
                if isinstance(message, dict)
                else response.get("response")
            )
            if not isinstance(content, str) or len(content) > _MAX_RESPONSE_BYTES:
                return ModelIntentProposal()
            raw_proposal = json.loads(content)
            if not isinstance(raw_proposal, dict):
                return ModelIntentProposal()
            # Model outputs are untrusted data; reject unknown fields and non-listed capabilities.
            proposal = ModelIntentProposal.model_validate(
                {
                    "capability": raw_proposal.get("capability"),
                    "confidence": raw_proposal.get("confidence", 0.0),
                    "clarification": raw_proposal.get("clarification"),
                }
            )
            if (
                proposal.capability is not None
                and proposal.capability not in allowed_list
            ):
                return ModelIntentProposal(
                    capability=None,
                    confidence=0.0,
                    clarification="Requested capability is not allowed.",
                )
            return proposal
        except (
            OSError,
            urllib.error.URLError,
            ValueError,
            TypeError,
            ValidationError,
            TimeoutError,
        ):
            return ModelIntentProposal()
