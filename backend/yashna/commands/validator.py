"""Command envelope, multi-step execution-plan, and single-use approval validation."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError

from .models import (
    ActionProposal,
    CommandEnvelope,
    CommandSubmission,
    EffectClass,
    ExecutionPlan,
    MessageProposal,
)
from .registry import CapabilityNotAllowedError, ToolDefinition, ToolRegistry


class CommandValidationError(Exception):
    """Structured validation or policy rejection error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def compute_proposal_digest(
    *,
    proposal_id: str,
    command_id: str,
    step_id: str,
    capability: str,
    target_tab_id: str,
    destination_tab_id: str | None,
    destination: str,
    parameters: dict[str, Any],
    document_revision: int,
    page_url: str,
    session_id: str,
    expires_at: str,
    approved_steps: list[dict[str, Any]] | None = None,
) -> str:
    """Compute canonical SHA-256 binding digest for a single-use action proposal."""
    data: dict[str, Any] = {
        "proposal_id": proposal_id,
        "command_id": command_id,
        "step_id": step_id,
        "capability": capability,
        "target_tab_id": target_tab_id,
        "destination_tab_id": destination_tab_id,
        "destination": destination,
        "parameters": parameters,
        "document_revision": document_revision,
        "page_url": page_url,
        "session_id": session_id,
        "expires_at": expires_at,
    }
    if approved_steps:
        data["approved_steps"] = approved_steps
    payload = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_proposal_digest(proposal: ActionProposal) -> bool:
    steps_payload = (
        [s.model_dump() for s in proposal.approved_steps]
        if proposal.approved_steps
        else None
    )
    expected = compute_proposal_digest(
        proposal_id=proposal.proposal_id,
        command_id=proposal.command_id,
        step_id=proposal.step_id,
        capability=proposal.capability,
        target_tab_id=proposal.target_tab_id,
        destination_tab_id=proposal.destination_tab_id,
        destination=proposal.destination,
        parameters=proposal.parameters,
        document_revision=proposal.document_revision,
        page_url=proposal.page_url,
        session_id=proposal.session_id,
        expires_at=proposal.expires_at,
        approved_steps=steps_payload,
    )
    return hmac.compare_digest(expected, proposal.binding_digest)


def compute_message_proposal_digest(
    *,
    proposal_id: str,
    command_id: str,
    session_id: str,
    authorized_tab_id: str,
    origin: str,
    environment_mode: str,
    verified_recipient_name: str,
    verified_chat_id: str,
    recipient_kind: str,
    exact_message_text: str,
    replace_draft: bool,
    document_revision: int,
    conversation_revision: str,
    emergency_generation: int,
    expires_at: str,
) -> str:
    """Compute canonical SHA-256 single-use authorization digest for external WhatsApp send."""
    data: dict[str, Any] = {
        "proposal_id": proposal_id,
        "command_id": command_id,
        "session_id": session_id,
        "authorized_tab_id": authorized_tab_id,
        "origin": origin,
        "environment_mode": environment_mode,
        "verified_recipient_name": verified_recipient_name,
        "verified_chat_id": verified_chat_id,
        "recipient_kind": recipient_kind,
        "exact_message_text": exact_message_text,
        "replace_draft": replace_draft,
        "document_revision": document_revision,
        "conversation_revision": conversation_revision,
        "emergency_generation": emergency_generation,
        "expires_at": expires_at,
    }
    payload = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_message_proposal_digest(proposal: MessageProposal) -> bool:
    expected = compute_message_proposal_digest(
        proposal_id=proposal.proposal_id,
        command_id=proposal.command_id,
        session_id=proposal.session_id,
        authorized_tab_id=proposal.authorized_tab_id,
        origin=proposal.origin,
        environment_mode=proposal.environment_mode,
        verified_recipient_name=proposal.verified_recipient_name,
        verified_chat_id=proposal.verified_chat_id,
        recipient_kind=proposal.recipient_kind,
        exact_message_text=proposal.exact_message_text,
        replace_draft=proposal.replace_draft,
        document_revision=proposal.document_revision,
        conversation_revision=proposal.conversation_revision,
        emergency_generation=proposal.emergency_generation,
        expires_at=proposal.expires_at,
    )
    return hmac.compare_digest(expected, proposal.binding_digest)


class CommandValidator:
    """Validates single-command envelopes, multi-step plans, and user approvals."""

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

        if tool.effect_class == EffectClass.WRITE:
            raise CommandValidationError(
                "CAPABILITY_NOT_ALLOWED",
                "Sensitive write or external capabilities are disabled in this milestone.",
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
        """Validate all steps, capabilities, targets, approval rules, and dependencies."""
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

        known_normal_tabs = (
            {t.tab_id for t in submission.browser_context.open_tabs}
            if submission.browser_context and submission.browser_context.open_tabs
            else None
        )

        seen_ids: set[str] = set()
        step_by_id = {}
        tools: list[ToolDefinition] = []
        bound_origins: set[str] = set()
        nav_action_count = 0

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

            if tool.effect_class == EffectClass.WRITE:
                raise CommandValidationError(
                    "CAPABILITY_NOT_ALLOWED",
                    "Sensitive write capabilities are disabled in this milestone.",
                )
            if "normal" not in tool.allowed_scopes:
                raise CommandValidationError(
                    "SCOPE_DENIED",
                    "Capability is not allowed in normal scope.",
                )
            if tool.effect_class in {
                EffectClass.EXTERNAL_MESSAGE,
                EffectClass.MEMORY_WRITE,
            }:
                if not step.requires_approval or not plan.requires_approval:
                    raise CommandValidationError(
                        "APPROVAL_REQUIRED",
                        "External messaging and personal memory changes require explicit user confirmation.",
                    )
                if len(plan.steps) > 1:
                    raise CommandValidationError(
                        "INVALID_PLAN",
                        "Personal memory writes and external messages must be authorized individually.",
                    )
            if tool.requires_approval:
                if not step.requires_approval or not plan.requires_approval:
                    raise CommandValidationError(
                        "APPROVAL_REQUIRED",
                        f"Capability '{step.capability}' requires explicit user approval.",
                    )
                if not step.capability.startswith("page."):
                    nav_action_count += 1
                    if nav_action_count > 1:
                        raise CommandValidationError(
                            "INVALID_PLAN",
                            "At most one tab-navigation action step is allowed per plan.",
                        )
                if not step.verification_method.strip():
                    raise CommandValidationError(
                        "INVALID_PLAN",
                        f"Action step '{step.step_id}' must declare a verification method.",
                    )

            if step.expected_output != tool.output_model.__name__:
                raise CommandValidationError(
                    "INVALID_PLAN",
                    f"Unexpected output contract '{step.expected_output}' for '{step.capability}'.",
                )
            try:
                validated_args = tool.input_model.model_validate(step.arguments)
            except ValidationError as exc:
                msg = str(exc)
                if "Sensitive" in msg or "Submit" in msg.title():
                    raise CommandValidationError(
                        "CAPABILITY_NOT_ALLOWED",
                        "Sensitive credential, OTP, payment, or form-submission interaction is blocked.",
                    ) from None
                raise CommandValidationError(
                    "INVALID_ARGUMENTS",
                    f"Invalid arguments for capability '{step.capability}'.",
                ) from None

            args_dump = validated_args.model_dump()
            if (
                step.target_element_id is not None
                and "element_id" in args_dump
                and step.target_element_id != args_dump["element_id"]
            ):
                raise CommandValidationError(
                    "INVALID_PLAN",
                    "Step target_element_id does not match step arguments.",
                )
            if step.target_origin:
                bound_origins.add(step.target_origin)
            arg_origin = args_dump.get("target_origin")
            if isinstance(arg_origin, str) and arg_origin:
                if step.target_origin and arg_origin != step.target_origin:
                    raise CommandValidationError(
                        "ORIGIN_MISMATCH",
                        "Action step origin does not match bound page origin.",
                    )
                bound_origins.add(arg_origin)
            if len(bound_origins) > 1:
                raise CommandValidationError(
                    "ORIGIN_MISMATCH",
                    "Multi-step webpage interaction plan cannot span multiple origins without separate authorization.",
                )

            if step.capability == "tab.switch" and known_normal_tabs is not None:
                target_id = args_dump.get("target_tab_id")
                if target_id not in known_normal_tabs:
                    raise CommandValidationError(
                        "UNAUTHORIZED_TAB",
                        "Target switch tab is not an authorized normal tab.",
                    )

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
