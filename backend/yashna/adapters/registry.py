"""Registry resolving the most specific versioned WebsiteAdapter for an authorized origin."""

from __future__ import annotations

from typing import Any

from .base import WebsiteAdapter
from .generic import GenericWebAdapter
from .stubs import (
    CollegePortalAdapter,
    GmailWebAdapter,
    LocalAcceptancePortalAdapter,
    WhatsAppWebAdapter,
)


class AdapterRegistry:
    """Ordered registry matching specific origin adapters before falling back to GenericWebAdapter."""

    def __init__(self, adapters: list[WebsiteAdapter] | None = None) -> None:
        self._adapters: list[WebsiteAdapter] = (
            list(adapters)
            if adapters is not None
            else [
                WhatsAppWebAdapter(),
                GmailWebAdapter(),
                CollegePortalAdapter(),
                LocalAcceptancePortalAdapter(),
                GenericWebAdapter(),
            ]
        )

    def resolve(self, origin: str, title: str = "") -> WebsiteAdapter:
        for adapter in self._adapters:
            if adapter.matches_origin(origin, title):
                return adapter
        return GenericWebAdapter()

    def list_adapters(self) -> list[dict[str, Any]]:
        return [adapter.metadata() for adapter in self._adapters]
