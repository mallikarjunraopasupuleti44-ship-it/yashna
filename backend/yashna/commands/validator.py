"""Command envelope and policy validation layer (enforced outside models)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from .models import CommandEnvelope, CommandSubmission, EffectClass
from .registry import CapabilityNotAllowedError, ToolDefinition, ToolRegistry


class CommandValidationError(Exception):
    """Structured validation or policy rejection error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class CommandValidator:
    """Validates envelopes, session identity, execution scope, and tool contracts."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def validate(
        self,
        submission: CommandSubmission,
        resolved_capability: str,
        session_id: str,
        expected_session_id: str,
    ) -> tuple[CommandEnvelope, ToolDefinition]:
        if (
            not session_id
            or not expected_session_id
            or session_id != expected_session_id
        ):
            raise CommandValidationError(
                "UNAUTHORIZED_SESSION",
                "Browser session identity could not be verified.",
            )

        if submission.execution_scope == "private":
            raise CommandValidationError(
                "PRIVATE_TAB_DENIED",
                "Private tabs are isolated from AI commands.",
            )

        if submission.execution_scope != "normal":
            raise CommandValidationError(
                "SCOPE_DENIED",
                "Commands are only permitted in an authorized normal browser session.",
            )

        if (
            submission.requested_capability is not None
            and submission.requested_capability != resolved_capability
        ):
            # Reject capability tampering or mismatched capability override attempts.
            try:
                self._registry.get(submission.requested_capability)
            except CapabilityNotAllowedError as exc:
                raise CommandValidationError(
                    "CAPABILITY_NOT_ALLOWED", str(exc)
                ) from None
            raise CommandValidationError(
                "CAPABILITY_MISMATCH",
                "Requested capability does not match recognized intent.",
            )

        try:
            tool = self._registry.get(resolved_capability)
        except CapabilityNotAllowedError as exc:
            raise CommandValidationError("CAPABILITY_NOT_ALLOWED", str(exc)) from None

        if tool.effect_class != EffectClass.READ_ONLY:
            raise CommandValidationError(
                "CAPABILITY_NOT_ALLOWED",
                "Only read-only capabilities are allowed in this milestone.",
            )

        if submission.execution_scope not in tool.allowed_scopes:
            raise CommandValidationError(
                "SCOPE_DENIED",
                "Execution scope is not allowed for this capability.",
            )

        effective_deadline_ms = min(submission.deadline_ms, tool.max_deadline_ms)
        if effective_deadline_ms < 100:
            raise CommandValidationError(
                "INVALID_DEADLINE",
                "Command deadline is below minimum threshold.",
            )

        try:
            validated_args = tool.input_model.model_validate(submission.arguments)
        except ValidationError:
            raise CommandValidationError(
                "INVALID_ARGUMENTS",
                "Command arguments did not match capability schema.",
            ) from None

        deadline_at = (
            datetime.now(UTC) + timedelta(milliseconds=effective_deadline_ms)
        ).isoformat()

        envelope_kwargs = {
            "instruction": submission.instruction,
            "authorized_tab_id": submission.authorized_tab_id,
            "execution_scope": "normal",
            "deadline_ms": effective_deadline_ms,
            "deadline_at": deadline_at,
            "requested_capability": tool.name,
            "session_id": session_id,
            "arguments": validated_args.model_dump(),
        }
        if submission.command_id is not None:
            envelope_kwargs["command_id"] = submission.command_id

        try:
            envelope = CommandEnvelope(**envelope_kwargs)
        except ValidationError:
            raise CommandValidationError(
                "INVALID_ENVELOPE",
                "Command envelope failed schema validation.",
            ) from None

        return envelope, tool
