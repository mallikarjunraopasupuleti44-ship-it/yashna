"""Local AI model interfaces and hardware discovery for YASHNA."""

from .hardware import (
    DiscoveredModel,
    HardwareProfile,
    OllamaDiscoveryReport,
    discover_ollama,
    evaluate_model_suitability,
    inspect_hardware,
)
from .provider import (
    AutoDiscoveryLocalModelProvider,
    DisabledLocalModelProvider,
    LocalModelProvider,
    ModelIntentProposal,
    ModelPlanProposal,
    ModelPlanStepProposal,
    ModelSummaryProposal,
    OllamaLocalModelProvider,
)

__all__ = [
    "AutoDiscoveryLocalModelProvider",
    "DisabledLocalModelProvider",
    "DiscoveredModel",
    "HardwareProfile",
    "LocalModelProvider",
    "ModelIntentProposal",
    "ModelPlanProposal",
    "ModelPlanStepProposal",
    "ModelSummaryProposal",
    "OllamaDiscoveryReport",
    "OllamaLocalModelProvider",
    "discover_ollama",
    "evaluate_model_suitability",
    "inspect_hardware",
]
