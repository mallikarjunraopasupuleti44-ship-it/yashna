"""Local AI model interfaces for YASHNA."""

from .provider import (
    DisabledLocalModelProvider,
    LocalModelProvider,
    ModelIntentProposal,
    OllamaLocalModelProvider,
)

__all__ = [
    "DisabledLocalModelProvider",
    "LocalModelProvider",
    "ModelIntentProposal",
    "OllamaLocalModelProvider",
]
