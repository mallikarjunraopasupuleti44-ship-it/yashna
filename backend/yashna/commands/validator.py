"""Command envelope and multi-step execution-plan validation (enforced outside models)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from .models import (
    CommandEnvelope,
    CommandSubmission,
    EffectClass,
    ExecutionPlan,
)
from .registry import CapabilityNotAllowedError, ToolDefinition, ToolRegistry


class CommandValidationError(Exception):
    """Structured validation or policy rejection error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class CommandValidator:
    """Validates single-command envelopes and complete multi-step execution plans."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def validate_session_and_scope(
        self,
        submission: CommandSubmission,
        session_id: str,
        expected_session_id: str,
    ) -> None:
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

    def validate(
        self,
        submission: CommandSubmission,
        resolved_capability: str,
        session_id: str,
        expected_session_id: str,
    ) -> tuple[CommandEnvelope, ToolDefinition]:
        self.validate_session_and_scope(submission, session_id, expected_session_id)

        if (
            submission.requested_capability is not None
            and submission.requested_capability != resolved_capability
        ):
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

    def validate_plan(
        self,
        submission: CommandSubmission,
        plan: ExecutionPlan,
        session_id: str,
        expected_session_id: str,
    ) -> list[ToolDefinition]:
        """Validate all steps, capabilities, targets, and dependencies before execution."""
        self.validate_session_and_scope(submission, session_id, expected_session_id)

        if plan.execution_scope != "normal":
            raise CommandValidationError(
                "SCOPE_DENIED",
                "Execution plans may only run in the normal browser scope.",
            )
        if plan.authorized_tab_id != submission.authorized_tab_id:
            raise CommandValidationError(
                "UNAUTHORIZED_TAB",
                "Execution plan tab target does not match the authorized tab.",
            )
        if not plan.steps or len(plan.steps) > 6:
            raise CommandValidationError(
                "INVALID_PLAN",
                "Execution plan must contain between 1 and 6 steps.",
            )

        if submission.requested_capability is not None:
            try:
                self._registry.get(submission.requested_capability)
            except CapabilityNotAllowedError as exc:
                raise CommandValidationError(
                    "CAPABILITY_NOT_ALLOWED", str(exc)
                ) from None
            if not any(
                step.capability == submission.requested_capability
                for step in plan.steps
            ):
                raise CommandValidationError(
                    "CAPABILITY_MISMATCH",
                    "Requested capability is not present in the validated plan.",
                )

        seen_ids: set[str] = set()
        step_by_id = {}
        tools: list[ToolDefinition] = []

        for step in plan.steps:
            if step.step_id in seen_ids:
                raise CommandValidationError(
                    "INVALID_PLAN",
                    f"Duplicate plan step ID '{step.step_id}'.",
                )
            if step.authorized_tab_id != submission.authorized_tab_id:
                raise CommandValidationError(
                    "UNAUTHORIZED_TAB",
                    "Plan step attempts to access an unauthorized tab.",
                )
            if step.execution_scope != "normal":
                raise CommandValidationError(
                    "SCOPE_DENIED",
                    "Plan step execution scope must be normal.",
                )
            try:
                tool = self._registry.get(step.capability)
            except CapabilityNotAllowedError as exc:
                raise CommandValidationError(
                    "CAPABILITY_NOT_ALLOWED", str(exc)
                ) from None

            if tool.effect_class != EffectClass.READ_ONLY:
                raise CommandValidationError(
                    "CAPABILITY_NOT_ALLOWED",
                    "Write capabilities are disabled in this milestone.",
                )
            if "normal" not in tool.allowed_scopes:
                raise CommandValidationError(
                    "SCOPE_DENIED",
                    "Capability is not allowed in normal scope.",
                )
            if step.expected_output != tool.output_model.__name__:
                raise CommandValidationError(
                    "INVALID_PLAN",
                    f"Unexpected output contract '{step.expected_output}' for '{step.capability}'.",
                )
            try:
                tool.input_model.model_validate(step.arguments)
            except ValidationError:
                raise CommandValidationError(
                    "INVALID_ARGUMENTS",
                    f"Invalid arguments for capability '{step.capability}'.",
                ) from None

            # Enforce acyclic forward-only dependencies against already declared steps.
            for dep in step.depends_on:
                if dep == step.step_id or dep not in seen_ids:
                    raise CommandValidationError(
                        "INVALID_PLAN",
                        f"Invalid or cyclic dependency '{dep}' in step '{step.step_id}'.",
                    )

            if step.capability == "tab.summarize" and not any(
                step_by_id[dep].capability == "tab.read_text" for dep in step.depends_on
            ):
                raise CommandValidationError(
                    "INVALID_PLAN",
                    "tab.summarize requires a dependency on a prior tab.read_text step.",
                )

            seen_ids.add(step.step_id)
            step_by_id[step.step_id] = step
            tools.append(tool)

        return tools
