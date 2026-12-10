"""Modular website adapter registry and interfaces for YASHNA Phase 5+."""

from .base import (
    AdapterElementMatch,
    AdapterLoginState,
    AdapterPageIdentification,
    AdapterVerificationResult,
    WebsiteAdapter,
)
from .generic import GENERIC_INTERACTION_CAPABILITIES, GenericWebAdapter
from .registry import AdapterRegistry
from .stubs import (
    CollegePortalAdapter,
    GmailWebAdapter,
    LocalAcceptancePortalAdapter,
)
from .whatsapp import (
    WHATSAPP_READ_CAPABILITIES,
    WHATSAPP_SEND_CAPABILITIES,
    WhatsAppWebAdapter,
)

__all__ = [
    "GENERIC_INTERACTION_CAPABILITIES",
    "WHATSAPP_READ_CAPABILITIES",
    "WHATSAPP_SEND_CAPABILITIES",
    "AdapterElementMatch",
    "AdapterLoginState",
    "AdapterPageIdentification",
    "AdapterRegistry",
    "AdapterVerificationResult",
    "CollegePortalAdapter",
    "GenericWebAdapter",
    "GmailWebAdapter",
    "LocalAcceptancePortalAdapter",
    "WebsiteAdapter",
    "WhatsAppWebAdapter",
]
