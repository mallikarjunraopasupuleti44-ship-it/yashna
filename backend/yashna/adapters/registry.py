"""Registry resolving the most specific versioned WebsiteAdapter for an authorized origin."""

from __future__ import annotations

from typing import Any

from .base import WebsiteAdapter
from .generic import GenericWebAdapter
from .stubs import (
    CollegePortalAdapter,
    GmailWebAdapter,
    LocalAcceptancePortalAdapter,
)
from .whatsapp import WhatsAppWebAdapter


class AdapterRegistry:
    """Ordered registry matching specific origin adapters before falling back to GenericWebAdapter."""

    def __init__(
        self,
        adapters: list[WebsiteAdapter] | None = None,
        *,
        whatsapp_enabled: bool = False,
        allow_whatsapp_fixture: bool = True,
    ) -> None:
        self._whatsapp_adapter = WhatsAppWebAdapter(
            enabled=whatsapp_enabled, allow_local_fixture=allow_whatsapp_fixture
        )
        self._adapters: list[WebsiteAdapter] = (
            list(adapters)
            if adapters is not None
            else [
                self._whatsapp_adapter,
                GmailWebAdapter(),
                CollegePortalAdapter(),
                LocalAcceptancePortalAdapter(),
                GenericWebAdapter(),
            ]
        )

    @property
    def whatsapp(self) -> WhatsAppWebAdapter:
        for adapter in self._adapters:
            if isinstance(adapter, WhatsAppWebAdapter):
                return adapter
        return self._whatsapp_adapter

    def resolve(self, origin: str, title: str = "") -> WebsiteAdapter:
        for adapter in self._adapters:
            if adapter.matches_origin(origin, title):
                return adapter
        return GenericWebAdapter()

    def list_adapters(self) -> list[dict[str, Any]]:
        return [adapter.metadata() for adapter in self._adapters]
