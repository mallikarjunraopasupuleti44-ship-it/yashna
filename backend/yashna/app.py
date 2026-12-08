import json
import logging
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .ai.provider import (
    AutoDiscoveryLocalModelProvider,
    DisabledLocalModelProvider,
    LocalModelProvider,
    OllamaLocalModelProvider,
    describe_provider_status,
)
from .auth import (
    ChannelForbiddenError,
    ChannelUnauthorizedError,
    ChannelUnavailableError,
    DesktopChannelAuth,
)
from .commands import (
    ActionNotFoundError,
    ApprovalDecisionSubmission,
    BrokerActionResult,
    CommandCoordinator,
    CommandNotFoundError,
    CommandResult,
    CommandSubmission,
    CommandValidationError,
    HttpBrokerDispatcher,
    IntentRecognizer,
    ToolRegistry,
)
from .config import HOST, LocalAISettings, VoiceSettings
from .voice import (
    DisabledSpeechTranscriber,
    FasterWhisperTranscriber,
    SpeechTranscriber,
    VoiceAudioSubmission,
    VoiceCancelSubmission,
    VoiceStatus,
    VoiceTranscriptionResult,
)

logger = logging.getLogger("yashna")


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class ChannelStatus(BaseModel):
    authenticated: Literal[True] = True
    session_id: str
    capabilities: list[str]
    local_model_provider: str
    local_model_enabled: bool
    local_model_name: str | None = None


def _build_local_model() -> LocalModelProvider:
    try:
        ai_cfg = LocalAISettings.from_env()
    except ValueError:
        return DisabledLocalModelProvider()
    if ai_cfg.mode == "disabled":
        return DisabledLocalModelProvider()
    if ai_cfg.mode == "enabled":
        return OllamaLocalModelProvider(
            model=ai_cfg.model,
            base_url=ai_cfg.base_url,
            enabled=True,
            default_timeout_ms=ai_cfg.timeout_ms,
        )
    return AutoDiscoveryLocalModelProvider(
        model=ai_cfg.model,
        base_url=ai_cfg.base_url,
        default_timeout_ms=ai_cfg.timeout_ms,
    )


def _build_voice_transcriber() -> SpeechTranscriber:
    try:
        voice_cfg = VoiceSettings.from_env()
    except ValueError as exc:
        return DisabledSpeechTranscriber(str(exc))
    if voice_cfg.mode == "disabled":
        return DisabledSpeechTranscriber("Voice recognition disabled by configuration.")
    return FasterWhisperTranscriber(voice_cfg)


def create_app(
    *,
    desktop_auth: DesktopChannelAuth | None = None,
    coordinator: CommandCoordinator | None = None,
    local_model: LocalModelProvider | None = None,
    voice_transcriber: SpeechTranscriber | None = None,
) -> FastAPI:
    auth = desktop_auth or DesktopChannelAuth()
    model_provider = local_model or _build_local_model()
    active_voice = voice_transcriber or _build_voice_transcriber()
    registry = ToolRegistry()
    active_coordinator = coordinator or CommandCoordinator(
        registry=registry,
        recognizer=IntentRecognizer(registry=registry, local_model=model_provider),
        dispatcher=HttpBrokerDispatcher(),
        local_model=model_provider,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("Backend started")
        try:
            yield
        finally:
            await active_voice.shutdown()
            await active_coordinator.shutdown()
            logger.info("Backend stopped")

    app = FastAPI(title="YASHNA", openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    app.state.desktop_auth = auth
    app.state.coordinator = active_coordinator
    app.state.local_model = model_provider
    app.state.voice_transcriber = active_voice

    def require_desktop_channel(
        request: Request,
        authorization: str | None = Header(default=None),
        x_yashna_session: str | None = Header(default=None),
    ) -> str:
        try:
            return auth.verify(authorization, x_yashna_session)
        except ChannelUnavailableError:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Desktop channel unavailable",
            ) from None
        except ChannelUnauthorizedError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized",
            ) from None
        except ChannelForbiddenError:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Session identity mismatch",
            ) from None

    @app.get("/health", response_model=Health)
    async def health() -> Health:
        return Health()

    @app.get("/v1/channel/status", response_model=ChannelStatus)
    async def channel_status(
        session_id: str = Depends(require_desktop_channel),
    ) -> ChannelStatus:
        return ChannelStatus(
            session_id=session_id,
            capabilities=active_coordinator.registry.list_names(),
            local_model_provider=model_provider.provider_name,
            local_model_enabled=model_provider.enabled,
            local_model_name=model_provider.model_name,
        )

    @app.get("/v1/ai/status")
    async def ai_status(
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return describe_provider_status(model_provider)

    @app.get("/v1/voice/status", response_model=VoiceStatus)
    async def voice_status(
        _session_id: str = Depends(require_desktop_channel),
    ) -> VoiceStatus:
        return active_voice.status()

    @app.post("/v1/voice/transcribe", response_model=VoiceTranscriptionResult)
    async def voice_transcribe(
        submission: VoiceAudioSubmission,
        _session_id: str = Depends(require_desktop_channel),
    ) -> VoiceTranscriptionResult:
        if submission.execution_scope != "normal":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Voice commands are disabled outside the normal window.",
            )
        return await active_voice.transcribe(submission)

    @app.post("/v1/voice/cancel")
    async def voice_cancel(
        payload: VoiceCancelSubmission | None = None,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        request_id = payload.request_id if payload is not None else None
        return await active_voice.cancel(request_id)

    @app.get("/v1/conversation")
    async def get_conversation(
        conversation_id: str | None = None,
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return active_coordinator.get_conversation_summary(session_id, conversation_id)

    @app.post("/v1/conversation/reset")
    async def reset_conversation(
        conversation_id: str | None = None,
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return active_coordinator.reset_conversation(session_id, conversation_id)

    @app.post("/v1/commands", response_model=CommandResult)
    async def submit_command(
        submission: CommandSubmission,
        session_id: str = Depends(require_desktop_channel),
    ) -> CommandResult:
        expected_session_id = auth.session_id or ""
        try:
            return active_coordinator.submit(
                submission=submission,
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
        except CommandValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT
                if exc.code == "DUPLICATE_COMMAND_ID"
                else status.HTTP_400_BAD_REQUEST,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.get("/v1/commands/{command_id}", response_model=CommandResult)
    async def get_command(
        command_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> CommandResult:
        try:
            return active_coordinator.get(command_id)
        except CommandNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Command not found",
            ) from None

    @app.get("/v1/commands/{command_id}/events")
    async def stream_command_events(
        command_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> StreamingResponse:
        try:
            active_coordinator.get(command_id)
        except CommandNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Command not found",
            ) from None

        async def event_stream():
            async for snapshot in active_coordinator.subscribe(command_id):
                payload = json.dumps(snapshot.model_dump())
                yield f"event: state\ndata: {payload}\n\n"

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    @app.post("/v1/commands/{command_id}/approve", response_model=CommandResult)
    async def approve_command_proposal(
        command_id: str,
        decision: ApprovalDecisionSubmission,
        session_id: str = Depends(require_desktop_channel),
    ) -> CommandResult:
        expected_session_id = auth.session_id or ""
        try:
            return await active_coordinator.approve_proposal(
                command_id,
                decision.proposal_id,
                session_id=session_id,
                expected_session_id=expected_session_id,
                binding_digest=decision.binding_digest,
            )
        except CommandNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Command not found",
            ) from None
        except CommandValidationError as exc:
            status_code = (
                status.HTTP_409_CONFLICT
                if exc.code
                in {
                    "APPROVAL_REPLAYED",
                    "APPROVAL_EXPIRED",
                    "APPROVAL_INVALIDATED",
                    "APPROVAL_NOT_PENDING",
                }
                else status.HTTP_400_BAD_REQUEST
            )
            raise HTTPException(
                status_code=status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.post("/v1/commands/{command_id}/reject", response_model=CommandResult)
    async def reject_command_proposal(
        command_id: str,
        decision: ApprovalDecisionSubmission,
        session_id: str = Depends(require_desktop_channel),
    ) -> CommandResult:
        expected_session_id = auth.session_id or ""
        try:
            return await active_coordinator.reject_proposal(
                command_id,
                decision.proposal_id,
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
        except CommandNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Command not found",
            ) from None
        except CommandValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.post(
        "/v1/commands/{command_id}/actions/{action_id}/result",
        response_model=CommandResult,
    )
    async def submit_action_result(
        command_id: str,
        action_id: str,
        result: BrokerActionResult,
        _session_id: str = Depends(require_desktop_channel),
    ) -> CommandResult:
        if result.action_id != action_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Action ID mismatch",
            )
        try:
            return active_coordinator.submit_action_result(command_id, result)
        except CommandNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Command not found",
            ) from None
        except ActionNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Action is not pending",
            ) from None

    @app.post("/v1/commands/{command_id}/cancel", response_model=CommandResult)
    async def cancel_command(
        command_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> CommandResult:
        try:
            return await active_coordinator.cancel(command_id)
        except CommandNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Command not found",
            ) from None

    @app.get("/v1/capabilities")
    async def list_capabilities(
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return {
            "capabilities": [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "effect_class": tool.effect_class.value,
                    "allowed_scopes": sorted(tool.allowed_scopes),
                    "requires_broker": tool.requires_broker,
                    "requires_approval": tool.requires_approval,
                    "expected_output": tool.output_model.__name__,
                    "default_deadline_ms": tool.default_deadline_ms,
                    "max_deadline_ms": tool.max_deadline_ms,
                }
                for name in active_coordinator.registry.list_names()
                for tool in [active_coordinator.registry.get(name)]
            ]
        }

    return app
