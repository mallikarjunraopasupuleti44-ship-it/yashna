"""Typed, versioned reusable workflow definitions and strict input validation."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from yashna.commands.intent import (
    PendingPageActionSpec,
    PendingPagePlanLookup,
    PlanResolution,
)
from yashna.commands.models import (
    ExecutionPlan,
    PlanStep,
    sanitize_http_url,
    sanitize_untrusted_title,
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,95}$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
_BLOCKED_INPUT_RE = re.compile(
    r"(?:password|passwd|otp|pin|cvv|secret|bearer|cookie|session_key|<script|javascript:)",
    re.IGNORECASE,
)


def _parse_semver(ver: str) -> tuple[int, int, int]:
    parts = ver.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"Invalid semantic version: {ver}")
    return int(parts[0]), int(parts[1]), int(parts[2])


def origin_matches_patterns(origin: str, patterns: list[str]) -> bool:
    """Verify HTTP(S) origin against explicit workflow origin allowlist patterns."""
    if not patterns:
        return False
    if not origin:
        return False
    norm = origin.rstrip("/").lower()
    for pat in patterns:
        clean_pat = pat.rstrip("/").lower()
        if clean_pat.endswith(":*"):
            prefix = clean_pat[:-2]
            if norm == prefix or norm.startswith(prefix + ":"):
                return True
        elif norm == clean_pat or norm.startswith(clean_pat + ":"):
            return True
    return False


class WorkflowInputParam(BaseModel):
    """Typed parameter constraint for a reusable workflow definition."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=48)
    param_type: Literal["string", "int", "bool"] = "string"
    required: bool = False
    default: str | int | bool | None = None
    max_len: int = Field(default=120, ge=1, le=500)
    description: str = Field(default="", max_length=160)


class WorkflowStepTemplate(BaseModel):
    """Ordered workflow step specification compiled against verified page state at runtime."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_id: str = Field(min_length=1, max_length=32)
    capability: str = Field(min_length=3, max_length=64)
    depends_on: list[str] = Field(default_factory=list, max_length=4)
    target_query: str = Field(default="", max_length=120)
    preferred_roles: tuple[str, ...] = ()
    value_param: str | None = Field(default=None, max_length=48)
    literal_value: str = Field(default="", max_length=200)
    optional_if_param_empty: str | None = Field(default=None, max_length=48)
    requires_approval: bool = False
    preconditions: list[str] = Field(default_factory=list, max_length=8)
    expected_postconditions: list[str] = Field(default_factory=list, max_length=8)
    verification_method: str = Field(default="dom_postcondition_recheck", max_length=64)
    wait_timeout_ms: int = Field(default=5000, ge=200, le=20000)


class WorkflowDefinition(BaseModel):
    """Versioned workflow template separate from concrete runtime execution instances."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workflow_id: str = Field(min_length=3, max_length=96)
    version: str = Field(default="1.0.0", max_length=24)
    compatible_min_version: str = Field(default="1.0.0", max_length=24)
    name: str = Field(min_length=2, max_length=96)
    description: str = Field(min_length=4, max_length=320)
    allowed_origins: list[str] = Field(min_length=1, max_length=12)
    read_only: bool = True
    requires_opt_in: bool = True
    execution_scope: Literal["normal"] = "normal"
    required_capabilities: list[str] = Field(min_length=1, max_length=16)
    default_deadline_ms: int = Field(default=45000, ge=1000, le=120000)
    input_schema: list[WorkflowInputParam] = Field(default_factory=list, max_length=8)
    steps: list[WorkflowStepTemplate] = Field(min_length=1, max_length=6)

    @field_validator("workflow_id")
    @classmethod
    def _v_id(cls, value: str) -> str:
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid workflow_id")
        return value

    @field_validator("version", "compatible_min_version")
    @classmethod
    def _v_ver(cls, value: str) -> str:
        if not _SEMVER_RE.fullmatch(value):
            raise ValueError("Version must follow major.minor.patch semver")
        return value


class WorkflowRunSubmission(BaseModel):
    """Validated explicit user invocation of a versioned workflow."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workflow_id: str = Field(min_length=3, max_length=96)
    version: str | None = Field(default=None, max_length=24)
    authorized_tab_id: str = Field(default="", max_length=128)
    execution_scope: str = Field(min_length=1, max_length=32)
    execution_mode: Literal["foreground", "background"] = "background"
    priority: int = Field(default=5, ge=1, le=10)
    deadline_ms: int = Field(default=45000, ge=1000, le=120000)
    inputs: dict[str, Any] = Field(default_factory=dict)
    task_owned_tab: bool = False
    task_owned_tab_id: str | None = Field(default=None, max_length=128)
    release_task_tab_on_finish: bool = True
    target_url: str | None = Field(default=None, max_length=512)
    opt_in_confirmed: bool = True

    @field_validator("target_url", mode="before")
    @classmethod
    def _v_target_url(cls, value: Any) -> str | None:
        if value is None or value == "":
            return None
        return sanitize_http_url(str(value), allow_blank=False)


class WorkflowError(Exception):
    """Structured rejection from workflow validation or resolution."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class WorkflowRegistry:
    """Registry of validated reusable workflows with built-in controlled acceptance flows."""

    def __init__(self, allowed_capabilities: set[str] | frozenset[str]) -> None:
        self._allowed_capabilities = frozenset(allowed_capabilities)
        self._workflows: dict[str, WorkflowDefinition] = {}
        self._register_builtins()

    def _register_builtins(self) -> None:
        self.register(
            WorkflowDefinition(
                workflow_id="local_portal_catalog_read_v1",
                version="1.0.0",
                compatible_min_version="1.0.0",
                name="Local Portal Read & Summarize",
                description=(
                    "Read title, sanitized URL, visible text, and summary from an authorized local acceptance portal tab."
                ),
                allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
                read_only=True,
                requires_opt_in=True,
                required_capabilities=[
                    "tab.read_title",
                    "tab.read_url",
                    "tab.read_text",
                    "tab.summarize",
                ],
                default_deadline_ms=25000,
                steps=[
                    WorkflowStepTemplate(
                        step_id="s1",
                        capability="tab.read_title",
                        preconditions=["normal_scope", "local_portal_origin"],
                        expected_postconditions=["title_loaded"],
                        verification_method="schema_and_metadata_recheck",
                    ),
                    WorkflowStepTemplate(
                        step_id="s2",
                        capability="tab.read_text",
                        depends_on=["s1"],
                        preconditions=["normal_scope"],
                        expected_postconditions=["visible_text_bounded"],
                        verification_method="schema_and_metadata_recheck",
                    ),
                    WorkflowStepTemplate(
                        step_id="s3",
                        capability="tab.summarize",
                        depends_on=["s2"],
                        preconditions=["visible_text_available"],
                        expected_postconditions=["summary_bounded"],
                        verification_method="extractive_grounded_summary",
                    ),
                ],
            )
        )

        self.register(
            WorkflowDefinition(
                workflow_id="local_portal_catalog_search_v1",
                version="1.0.0",
                compatible_min_version="1.0.0",
                name="Local Portal Catalog Search & Filter",
                description=(
                    "Inspect the local catalog portal, enter a search query, optionally select a category filter, "
                    "apply search, wait for verified results, and read the outcome."
                ),
                allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
                read_only=False,
                requires_opt_in=True,
                required_capabilities=[
                    "page.inspect",
                    "page.type",
                    "page.select_option",
                    "page.click",
                    "page.wait_for",
                ],
                default_deadline_ms=45000,
                input_schema=[
                    WorkflowInputParam(
                        name="query",
                        param_type="string",
                        required=True,
                        max_len=100,
                        description="Catalog search keyword",
                    ),
                    WorkflowInputParam(
                        name="category",
                        param_type="string",
                        required=False,
                        default="",
                        max_len=64,
                        description="Optional category dropdown option",
                    ),
                    WorkflowInputParam(
                        name="wait_text",
                        param_type="string",
                        required=False,
                        default="Showing results for:",
                        max_len=80,
                        description="Expected dynamic verification banner",
                    ),
                ],
                steps=[
                    WorkflowStepTemplate(
                        step_id="w1",
                        capability="page.type",
                        target_query="Search catalog",
                        preferred_roles=("searchbox", "textbox"),
                        value_param="query",
                        requires_approval=True,
                        preconditions=["normal_scope", "local_portal_origin"],
                        expected_postconditions=["value_matches_query"],
                        verification_method="input_value_recheck",
                    ),
                    WorkflowStepTemplate(
                        step_id="w2",
                        capability="page.select_option",
                        depends_on=["w1"],
                        target_query="Category",
                        preferred_roles=("combobox",),
                        value_param="category",
                        optional_if_param_empty="category",
                        requires_approval=True,
                        preconditions=["dropdown_visible"],
                        expected_postconditions=["selected_option_matches"],
                        verification_method="combobox_value_recheck",
                    ),
                    WorkflowStepTemplate(
                        step_id="w3",
                        capability="page.click",
                        depends_on=["w1"],
                        target_query="Apply Filter",
                        preferred_roles=("button",),
                        requires_approval=True,
                        preconditions=["search_button_enabled"],
                        expected_postconditions=["results_triggered"],
                        verification_method="dom_postcondition_recheck",
                    ),
                    WorkflowStepTemplate(
                        step_id="w4",
                        capability="page.wait_for",
                        depends_on=["w3"],
                        target_query="{wait_text}",
                        value_param="wait_text",
                        requires_approval=False,
                        wait_timeout_ms=6000,
                        preconditions=["search_dispatched"],
                        expected_postconditions=["verified_results_visible"],
                        verification_method="element_visibility_poll",
                    ),
                ],
            )
        )

        self.register(
            WorkflowDefinition(
                workflow_id="whatsapp_session_check_v1",
                version="1.0.1",
                compatible_min_version="1.0.0",
                name="WhatsApp Web Session Check (Read-Only)",
                description=(
                    "Read-only WhatsApp Web session and QR login verification. "
                    "Sending messages remains disabled by default unless opted in and explicitly confirmed."
                ),
                allowed_origins=["https://web.whatsapp.com"],
                read_only=True,
                requires_opt_in=True,
                required_capabilities=["whatsapp.session_status"],
                default_deadline_ms=25000,
                steps=[
                    WorkflowStepTemplate(
                        step_id="w1",
                        capability="whatsapp.session_status",
                        preconditions=[
                            "normal_scope",
                            "origin:https://web.whatsapp.com",
                        ],
                        expected_postconditions=["login_state_identified"],
                        verification_method="whatsapp_session_state",
                    )
                ],
            )
        )

        self.register(
            WorkflowDefinition(
                workflow_id="local_whatsapp_session_check_v1",
                version="1.0.0",
                compatible_min_version="1.0.0",
                name="Local WhatsApp Acceptance Fixture Session Check",
                description=(
                    "Read-only session check for the controlled local WhatsApp acceptance test fixture."
                ),
                allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
                read_only=True,
                requires_opt_in=True,
                required_capabilities=["whatsapp.session_status"],
                default_deadline_ms=20000,
                steps=[
                    WorkflowStepTemplate(
                        step_id="w1",
                        capability="whatsapp.session_status",
                        preconditions=["normal_scope", "local_acceptance_fixture"],
                        expected_postconditions=["login_state_identified"],
                        verification_method="whatsapp_session_state",
                    )
                ],
            )
        )

    def register(self, definition: WorkflowDefinition) -> WorkflowDefinition:
        for cap in definition.required_capabilities:
            if cap not in self._allowed_capabilities:
                raise WorkflowError(
                    "WORKFLOW_CAPABILITY_DENIED",
                    f"Capability '{cap}' is not allowed in workflows.",
                )
        for step in definition.steps:
            if step.capability not in self._allowed_capabilities:
                raise WorkflowError(
                    "WORKFLOW_CAPABILITY_DENIED",
                    f"Step capability '{step.capability}' is not allowed.",
                )
            if definition.read_only and step.requires_approval:
                raise WorkflowError(
                    "WORKFLOW_INVALID",
                    "Read-only workflow cannot contain approval-gated write steps.",
                )
        if _parse_semver(definition.version) < _parse_semver(
            definition.compatible_min_version
        ):
            raise WorkflowError(
                "WORKFLOW_VERSION_INCOMPATIBLE",
                "Workflow version is older than its compatible_min_version.",
            )
        self._workflows[definition.workflow_id] = definition
        return definition

    def get(
        self, workflow_id: str, requested_version: str | None = None
    ) -> WorkflowDefinition:
        defn = self._workflows.get(workflow_id)
        if defn is None:
            raise WorkflowError(
                "WORKFLOW_NOT_FOUND", f"Unknown workflow '{workflow_id}'."
            )
        if requested_version is not None:
            try:
                req_ver = _parse_semver(requested_version)
                cur_ver = _parse_semver(defn.version)
                min_ver = _parse_semver(defn.compatible_min_version)
            except ValueError as exc:
                raise WorkflowError("WORKFLOW_VERSION_INCOMPATIBLE", str(exc)) from None
            if req_ver < min_ver or req_ver > cur_ver:
                raise WorkflowError(
                    "WORKFLOW_VERSION_INCOMPATIBLE",
                    f"Requested workflow version {requested_version} is incompatible with {defn.version} (>= {defn.compatible_min_version}).",
                )
        return defn

    def list_workflows(self) -> list[dict[str, Any]]:
        return [defn.model_dump() for defn in self._workflows.values()]

    def validate_inputs(
        self, defn: WorkflowDefinition, raw_inputs: dict[str, Any]
    ) -> dict[str, str | int | bool]:
        schema_map = {p.name: p for p in defn.input_schema}
        for k in raw_inputs:
            if k not in schema_map:
                raise WorkflowError(
                    "WORKFLOW_INPUT_INVALID",
                    f"Unexpected workflow parameter '{k}'.",
                )
        cleaned: dict[str, str | int | bool] = {}
        for param in defn.input_schema:
            if param.name in raw_inputs:
                val = raw_inputs[param.name]
            elif param.default is not None:
                val = param.default
            elif param.required:
                raise WorkflowError(
                    "WORKFLOW_INPUT_MISSING",
                    f"Missing required workflow input '{param.name}'.",
                )
            else:
                continue

            if param.param_type == "bool":
                cleaned[param.name] = bool(val)
            elif param.param_type == "int":
                try:
                    cleaned[param.name] = int(val)
                except (TypeError, ValueError):
                    raise WorkflowError(
                        "WORKFLOW_INPUT_INVALID",
                        f"Workflow parameter '{param.name}' must be an integer.",
                    ) from None
            else:
                text = sanitize_untrusted_title(str(val), param.max_len)
                if _BLOCKED_INPUT_RE.search(text):
                    raise WorkflowError(
                        "WORKFLOW_INPUT_BLOCKED",
                        f"Sensitive content is rejected in workflow parameter '{param.name}'.",
                    )
                if param.required and not text:
                    raise WorkflowError(
                        "WORKFLOW_INPUT_MISSING",
                        f"Workflow parameter '{param.name}' must not be blank.",
                    )
                cleaned[param.name] = text
        return cleaned

    def compile_resolution(
        self,
        *,
        defn: WorkflowDefinition,
        validated_inputs: dict[str, str | int | bool],
        command_id: str,
        authorized_tab_id: str,
    ) -> PlanResolution:
        """Compile a validated workflow into a PlanResolution executed by CommandCoordinator."""
        # If workflow contains pure read-only tab/summarize steps without interactive DOM element lookups,
        # emit a direct ExecutionPlan so it runs deterministically with zero extra LLM calls.
        dom_caps = {
            "page.inspect",
            "page.click",
            "page.focus",
            "page.type",
            "page.clear",
            "page.select_option",
            "page.toggle_checkbox",
            "page.scroll",
            "page.wait_for",
        }
        uses_dom = any(s.capability in dom_caps for s in defn.steps)
        if not uses_dom:
            out_names = {
                "tab.read_title": "TabTitleOutput",
                "tab.read_url": "TabUrlOutput",
                "tab.read_text": "TabTextOutput",
                "tab.read_headings_links": "TabHeadingsLinksOutput",
                "tab.read_metadata": "TabMetadataOutput",
                "tab.summarize": "TabSummaryOutput",
                "whatsapp.session_status": "WhatsAppSessionOutput",
            }
            steps = [
                PlanStep(
                    step_id=s.step_id,
                    capability=s.capability,
                    depends_on=list(s.depends_on),
                    authorized_tab_id=authorized_tab_id,
                    execution_scope="normal",
                    expected_output=out_names.get(s.capability, "TabTextOutput"),
                    requires_approval=False,
                    preconditions=list(s.preconditions),
                    expected_postconditions=list(s.expected_postconditions),
                    verification_method=s.verification_method,
                    deadline_ms=min(s.wait_timeout_ms + 5000, 15000),
                )
                for s in defn.steps
            ]
            return PlanResolution(
                status="matched",
                plan=ExecutionPlan(
                    command_id=command_id,
                    authorized_tab_id=authorized_tab_id,
                    execution_scope="normal",
                    interpretation=f"Workflow '{defn.name}' v{defn.version}",
                    source="deterministic",
                    requires_approval=False,
                    steps=steps,
                ),
                source="explicit",
            )

        specs: list[PendingPageActionSpec] = []
        for s in defn.steps:
            if s.optional_if_param_empty:
                opt_val = str(
                    validated_inputs.get(s.optional_if_param_empty, "")
                ).strip()
                if not opt_val:
                    continue
            val = (
                str(validated_inputs.get(s.value_param, ""))
                if s.value_param
                else s.literal_value
            )
            query = s.target_query
            if s.value_param and "{wait_text}" in query:
                query = val or "Results updated"
            specs.append(
                PendingPageActionSpec(
                    capability=s.capability,
                    target_query=query,
                    target_roles=s.preferred_roles,
                    text_value=val if s.capability == "page.type" else "",
                    option_query=val if s.capability == "page.select_option" else "",
                    wait_timeout_ms=s.wait_timeout_ms,
                    display_label=f"{s.capability} ({query})"
                    if query
                    else s.capability,
                )
            )
        return PlanResolution(
            status="needs_page_inspection",
            page_lookup=PendingPagePlanLookup(
                actions=specs,
                interpretation=f"Workflow '{defn.name}' v{defn.version}",
            ),
            source="explicit",
        )
