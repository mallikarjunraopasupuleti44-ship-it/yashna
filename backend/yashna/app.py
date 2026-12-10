import json
import logging
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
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
from .automation import (
    ScheduleError,
    ScheduleManager,
    ScheduleSubmission,
    ScheduleUpdate,
    TaskScheduler,
    TaskSchedulerError,
    TaskSubmissionRequest,
    WorkflowDefinition,
    WorkflowError,
    WorkflowRegistry,
    WorkflowRunSubmission,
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
from .config import (
    HOST,
    LocalAISettings,
    MemorySettings,
    VoiceSettings,
    WhatsAppSettings,
)
from .memory import (
    MemoryCategory,
    MemoryConsent,
    MemoryConsentUpdate,
    MemoryRecord,
    MemoryService,
    MemorySource,
    MemoryStorageError,
)
from .voice import (
    ContinuousWakeManager,
    DisabledSpeechSynthesizer,
    DisabledSpeechTranscriber,
    FasterWhisperTranscriber,
    PiperSpeechSynthesizer,
    SpeechSynthesizer,
    SpeechTranscriber,
    TtsPlaybackReport,
    TtsSynthesizeResult,
    TtsSynthesizeSubmission,
    VoiceAudioSubmission,
    VoiceCancelSubmission,
    VoiceSettingsUpdate,
    VoiceStatus,
    VoiceTranscriptionResult,
    WakeChunkResult,
    WakeChunkSubmission,
    WakeManagerProtocol,
    format_spoken_command_response,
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
    whatsapp: dict[str, Any] = Field(default_factory=dict)
    memory: dict[str, Any] = Field(default_factory=dict)


class WhatsAppSettingsUpdate(BaseModel):
    enabled: bool
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


class MemorySyncRequest(BaseModel):
    consent: MemoryConsent
    records: list[MemoryRecord] = Field(default_factory=list)
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


class MemoryItemCreateRequest(BaseModel):
    summary: str = Field(..., min_length=1, max_length=512)
    value: str = Field(default="", max_length=512)
    category: MemoryCategory = MemoryCategory.PREFERENCE
    key: str = Field(default="", max_length=160)
    metadata: dict[str, Any] = Field(default_factory=dict)
    site_url: str = Field(default="", max_length=360)
    confirmed: bool = True
    source: MemorySource = MemorySource.UI_MEMORY_CENTER
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


class MemoryItemUpdateRequest(BaseModel):
    summary: str | None = Field(default=None, min_length=1, max_length=512)
    value: str | None = Field(default=None, min_length=1, max_length=512)
    category: MemoryCategory | None = None
    key: str | None = Field(default=None, max_length=160)
    metadata: dict[str, Any] | None = None
    expected_revision: int = Field(..., ge=1)
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


class MemoryClearRequest(BaseModel):
    confirm_clear_all: bool = False
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


class MemoryExportRequest(BaseModel):
    memory_ids: list[str] | None = None
    acknowledge_plaintext_export: bool = False
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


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


def _safe_voice_settings() -> VoiceSettings | None:
    try:
        return VoiceSettings.from_env()
    except ValueError:
        return None


def _build_voice_transcriber(voice_cfg: VoiceSettings | None) -> SpeechTranscriber:
    if voice_cfg is None:
        return DisabledSpeechTranscriber("Invalid voice configuration.")
    if voice_cfg.mode == "disabled":
        return DisabledSpeechTranscriber("Voice recognition disabled by configuration.")
    return FasterWhisperTranscriber(voice_cfg)


def _build_speech_synthesizer(voice_cfg: VoiceSettings | None) -> SpeechSynthesizer:
    if voice_cfg is None or voice_cfg.tts_mode == "disabled":
        return DisabledSpeechSynthesizer("Speech synthesis disabled by configuration.")
    return PiperSpeechSynthesizer(voice_cfg)


def create_app(
    *,
    desktop_auth: DesktopChannelAuth | None = None,
    coordinator: CommandCoordinator | None = None,
    local_model: LocalModelProvider | None = None,
    voice_transcriber: SpeechTranscriber | None = None,
    wake_manager: WakeManagerProtocol | None = None,
    speech_synthesizer: SpeechSynthesizer | None = None,
    memory_service: MemoryService | None = None,
) -> FastAPI:
    auth = desktop_auth or DesktopChannelAuth()
    model_provider = local_model or _build_local_model()
    voice_cfg = _safe_voice_settings()
    active_voice = voice_transcriber or _build_voice_transcriber(voice_cfg)
    active_wake = wake_manager or ContinuousWakeManager(voice_cfg)
    active_tts = speech_synthesizer or _build_speech_synthesizer(voice_cfg)
    voice_runtime: dict[str, Any] = {
        "rate": voice_cfg.tts_rate if voice_cfg else 1.0,
        "volume": voice_cfg.tts_volume if voice_cfg else 0.9,
        "muted": voice_cfg.tts_muted if voice_cfg else False,
    }
    registry = ToolRegistry()
    active_coordinator = coordinator or CommandCoordinator(
        registry=registry,
        recognizer=IntentRecognizer(registry=registry, local_model=model_provider),
        dispatcher=HttpBrokerDispatcher(),
        local_model=model_provider,
        whatsapp_settings=WhatsAppSettings.from_env(),
        memory_service=memory_service,
        memory_settings=MemorySettings.from_env(),
    )
    resources = active_coordinator.resource_manager
    workflows = WorkflowRegistry(registry.list_names())
    scheduler = TaskScheduler(active_coordinator, resources, workflows)
    active_coordinator.attach_scheduler(scheduler)
    schedules = ScheduleManager(scheduler, workflows)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler.ensure_started()
        schedules.ensure_started()
        logger.info("Backend started")
        try:
            yield
        finally:
            await schedules.shutdown()
            await scheduler.shutdown()
            await active_tts.shutdown()
            await active_wake.shutdown()
            await active_voice.shutdown()
            await active_coordinator.shutdown()
            logger.info("Backend stopped")

    app = FastAPI(title="YASHNA", openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    app.state.desktop_auth = auth
    app.state.coordinator = active_coordinator
    app.state.resources = resources
    app.state.workflows = workflows
    app.state.scheduler = scheduler
    app.state.schedules = schedules
    app.state.local_model = model_provider
    app.state.voice_transcriber = active_voice
    app.state.wake_manager = active_wake
    app.state.speech_synthesizer = active_tts

    def _build_voice_status() -> VoiceStatus:
        base = active_voice.status()
        voices = active_tts.available_voices()
        tts_enabled = (
            (voice_cfg.tts_enabled if voice_cfg else False)
            and active_tts.engine_name != "disabled"
            and bool(voices)
        )
        return base.model_copy(
            update={
                "wake_word_enabled": active_wake.enabled,
                "wake_word_engine": (
                    voice_cfg.wake_engine if voice_cfg else "disabled"
                ),
                "wake_word_phrase": (
                    voice_cfg.wake_phrase if voice_cfg else "Hey Yashna"
                ),
                "wake_word_cached": active_wake.is_cached(),
                "wake_word_active": active_wake.enabled and active_wake.is_cached(),
                "tts_enabled": tts_enabled,
                "tts_engine": active_tts.engine_name,
                "tts_voice": active_tts.current_voice,
                "tts_available_voices": voices,
                "tts_rate": float(voice_runtime["rate"]),
                "tts_volume": float(voice_runtime["volume"]),
                "tts_muted": bool(voice_runtime["muted"]),
                "speaking": active_wake.speaking,
            }
        )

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
            whatsapp=active_coordinator.get_whatsapp_settings(),
            memory=active_coordinator.get_memory_consent(),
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
        return _build_voice_status()

    @app.post("/v1/voice/settings", response_model=VoiceStatus)
    async def update_voice_settings(
        update: VoiceSettingsUpdate,
        _session_id: str = Depends(require_desktop_channel),
    ) -> VoiceStatus:
        if update.execution_scope != "normal":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Voice settings are disabled outside the normal window.",
            )
        if update.wake_word_enabled is not None:
            if update.wake_word_enabled and not active_wake.is_cached():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Local 'Hey Yashna' wake-word model is not cached offline.",
                )
            active_wake.set_enabled(update.wake_word_enabled)
        if update.tts_voice is not None:
            try:
                active_tts.configure(voice=update.tts_voice)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from None
        if update.tts_rate is not None:
            voice_runtime["rate"] = update.tts_rate
        if update.tts_volume is not None:
            voice_runtime["volume"] = update.tts_volume
        if update.tts_muted is not None:
            voice_runtime["muted"] = update.tts_muted
            if update.tts_muted:
                await active_tts.cancel(None)
                active_wake.set_speaking(False, tail_cooldown_ms=0)
        return _build_voice_status()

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
        resources.set_voice_stage("stt")
        try:
            return await active_voice.transcribe(submission)
        finally:
            resources.set_voice_stage("idle")

    @app.post("/v1/voice/cancel")
    async def voice_cancel(
        payload: VoiceCancelSubmission | None = None,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        request_id = payload.request_id if payload is not None else None
        await active_wake.reset_listening()
        await active_tts.cancel(request_id)
        return await active_voice.cancel(request_id)

    @app.post("/v1/voice/wake/chunk", response_model=WakeChunkResult)
    async def voice_wake_chunk(
        submission: WakeChunkSubmission,
        _session_id: str = Depends(require_desktop_channel),
    ) -> WakeChunkResult:
        if submission.execution_scope != "normal":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Wake-word capture is disabled outside the normal window.",
            )
        return await active_wake.process_chunk(submission)

    @app.post("/v1/voice/wake/reset")
    async def voice_wake_reset(
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, bool]:
        await active_wake.reset_listening()
        return {"reset": True}

    @app.post("/v1/voice/tts/synthesize", response_model=TtsSynthesizeResult)
    async def voice_tts_synthesize(
        submission: TtsSynthesizeSubmission,
        _session_id: str = Depends(require_desktop_channel),
    ) -> TtsSynthesizeResult:
        if submission.execution_scope != "normal":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Speech output is disabled outside the normal window.",
            )
        if voice_runtime["muted"]:
            return TtsSynthesizeResult(
                ok=False,
                request_id=submission.request_id or "muted",
                error_code="TTS_MUTED",
                error_message="Speech output is currently muted.",
            )
        normalized = submission.model_copy(
            update={
                "rate": submission.rate
                if submission.rate is not None
                else float(voice_runtime["rate"]),
                "volume": submission.volume
                if submission.volume is not None
                else float(voice_runtime["volume"]),
            }
        )
        resources.set_voice_stage("tts")
        try:
            return await active_tts.synthesize(normalized)
        finally:
            resources.set_voice_stage("idle")

    @app.post("/v1/voice/tts/cancel")
    async def voice_tts_cancel(
        payload: VoiceCancelSubmission | None = None,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        request_id = payload.request_id if payload is not None else None
        active_wake.set_speaking(False, tail_cooldown_ms=300)
        return await active_tts.cancel(request_id)

    @app.post("/v1/voice/tts/playback")
    async def voice_tts_playback(
        report: TtsPlaybackReport,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, bool]:
        if report.execution_scope != "normal":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Playback state updates are disabled outside the normal window.",
            )
        active_wake.set_speaking(
            report.speaking, tail_cooldown_ms=report.tail_cooldown_ms
        )
        return {"speaking": active_wake.speaking}

    @app.get("/v1/voice/spoken/{command_id}")
    async def voice_spoken_text(
        command_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, str]:
        try:
            snap = active_coordinator.get(command_id)
        except CommandNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Command not found",
            ) from None
        return {
            "command_id": command_id,
            "state": snap.state.value,
            "spoken_text": format_spoken_command_response(snap.model_dump()),
        }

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

    @app.post("/v1/emergency-stop")
    async def emergency_stop(
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        res = await scheduler.emergency_stop(session_id)
        await active_wake.reset_listening()
        await active_tts.cancel(None)
        return res

    @app.get("/v1/adapters")
    async def list_adapters(
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return {"adapters": active_coordinator.adapters.list_adapters()}

    @app.get("/v1/whatsapp/settings")
    async def get_whatsapp_settings(
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return active_coordinator.get_whatsapp_settings()

    @app.post("/v1/whatsapp/settings")
    async def update_whatsapp_settings(
        update: WhatsAppSettingsUpdate,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        if update.execution_scope != "normal":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="WhatsApp settings are disabled outside the normal window.",
            )
        return await active_coordinator.configure_whatsapp(enabled=update.enabled)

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

    @app.get("/v1/metrics/runtime")
    async def runtime_metrics(
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return {
            **resources.metrics(),
            "emergency_generation": active_coordinator.emergency_generation,
            "scheduled_count": len(schedules.list_schedules()),
        }

    @app.get("/v1/tasks")
    async def list_tasks(
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return {
            "tasks": scheduler.list_tasks(session_id=session_id),
            "metrics": resources.metrics(),
            "emergency_generation": active_coordinator.emergency_generation,
        }

    @app.get("/v1/tasks/stream")
    async def stream_tasks(
        _session_id: str = Depends(require_desktop_channel),
    ) -> StreamingResponse:
        async def task_stream():
            async for event in scheduler.stream_events():
                payload = json.dumps(event)
                yield f"event: task\ndata: {payload}\n\n"

        return StreamingResponse(task_stream(), media_type="text/event-stream")

    @app.get("/v1/tasks/checkpoints/export")
    async def export_checkpoints(
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return {"checkpoints": scheduler.export_checkpoints(session_id=session_id)}

    @app.post("/v1/tasks/checkpoints/restore")
    async def restore_checkpoints(
        payload: dict[str, Any],
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        raw_list = payload.get("checkpoints")
        if not isinstance(raw_list, list):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="checkpoints list required",
            )
        restored = scheduler.restore_checkpoints(raw_list, session_id=session_id)
        return {
            "restored": restored,
            "tasks": scheduler.list_tasks(session_id=session_id),
        }

    @app.post("/v1/tasks")
    async def submit_task(
        submission: TaskSubmissionRequest,
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        expected_session_id = auth.session_id or ""
        try:
            return scheduler.submit_task(
                submission,
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
        except TaskSchedulerError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.get("/v1/tasks/{task_id}")
    async def get_task(
        task_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        try:
            return scheduler.get_task(task_id)
        except (TaskSchedulerError, CommandNotFoundError) as exc:
            code = getattr(exc, "status_code", status.HTTP_404_NOT_FOUND)
            raise HTTPException(status_code=code, detail="Task not found") from None

    @app.post("/v1/tasks/{task_id}/attach-tab")
    async def attach_task_tab(
        task_id: str,
        payload: dict[str, Any],
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        tab_id = str(payload.get("tab_id") or "").strip()
        if not tab_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="tab_id is required"
            )
        try:
            return scheduler.attach_task_tab(
                task_id, tab_id=tab_id, session_id=session_id
            )
        except TaskSchedulerError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.post("/v1/tasks/{task_id}/pause")
    async def pause_task(
        task_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        try:
            return await scheduler.pause_task(task_id)
        except (TaskSchedulerError, CommandNotFoundError) as exc:
            code = getattr(exc, "status_code", status.HTTP_404_NOT_FOUND)
            raise HTTPException(status_code=code, detail=str(exc)) from None

    @app.post("/v1/tasks/{task_id}/resume")
    async def resume_task(
        task_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        try:
            return await scheduler.resume_task(task_id)
        except TaskSchedulerError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None
        except CommandValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": exc.code, "message": exc.message},
            ) from None
        except CommandNotFoundError:
            raise HTTPException(status_code=404, detail="Task not found") from None

    @app.post("/v1/tasks/{task_id}/recover")
    async def recover_interrupted_task(
        task_id: str,
        payload: dict[str, Any] | None = None,
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        expected_session_id = auth.session_id or ""
        tab_override = (
            str(payload.get("authorized_tab_id")).strip()
            if isinstance(payload, dict) and payload.get("authorized_tab_id")
            else None
        )
        try:
            return scheduler.resume_interrupted_task(
                task_id,
                session_id=session_id,
                expected_session_id=expected_session_id,
                authorized_tab_id=tab_override,
            )
        except TaskSchedulerError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.post("/v1/tasks/{task_id}/cancel")
    async def cancel_task(
        task_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        try:
            return await scheduler.cancel_task(task_id)
        except (TaskSchedulerError, CommandNotFoundError):
            raise HTTPException(status_code=404, detail="Task not found") from None

    @app.delete("/v1/tasks/{task_id}")
    async def delete_task(
        task_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, bool]:
        try:
            return scheduler.delete_task(task_id)
        except TaskSchedulerError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.get("/v1/workflows")
    async def list_workflows(
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return {"workflows": workflows.list_workflows()}

    @app.post("/v1/workflows")
    async def register_workflow(
        definition: WorkflowDefinition,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        try:
            saved = workflows.register(definition)
            return saved.model_dump()
        except WorkflowError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.post("/v1/workflows/run")
    async def run_workflow(
        submission: WorkflowRunSubmission,
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        if not submission.opt_in_confirmed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "OPT_IN_REQUIRED",
                    "message": "Explicit user opt-in is required to execute a workflow.",
                },
            )
        expected_session_id = auth.session_id or ""
        try:
            return scheduler.submit_task(
                TaskSubmissionRequest(
                    workflow_id=submission.workflow_id,
                    workflow_version=submission.version,
                    inputs=submission.inputs,
                    authorized_tab_id=submission.authorized_tab_id,
                    execution_scope=submission.execution_scope,
                    execution_mode=submission.execution_mode,
                    priority=submission.priority,
                    deadline_ms=submission.deadline_ms,
                    allocate_task_tab=submission.task_owned_tab,
                    task_owned_tab_id=submission.task_owned_tab_id,
                    release_task_tab_on_finish=submission.release_task_tab_on_finish,
                    target_url=submission.target_url,
                ),
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
        except TaskSchedulerError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.get("/v1/schedules")
    async def list_schedules(
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        return {"schedules": schedules.list_schedules()}

    @app.post("/v1/schedules")
    async def create_schedule(
        submission: ScheduleSubmission,
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        expected_session_id = auth.session_id or ""
        try:
            rec = schedules.create(
                submission,
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
            return rec.model_dump()
        except ScheduleError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.patch("/v1/schedules/{schedule_id}")
    async def update_schedule(
        schedule_id: str,
        patch: ScheduleUpdate,
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        expected_session_id = auth.session_id or ""
        try:
            rec = schedules.update(
                schedule_id,
                patch,
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
            return rec.model_dump()
        except ScheduleError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.delete("/v1/schedules/{schedule_id}")
    async def delete_schedule(
        schedule_id: str,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, bool]:
        try:
            return schedules.delete(schedule_id)
        except ScheduleError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.post("/v1/schedules/restore")
    async def restore_schedules(
        payload: dict[str, Any],
        session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        raw_list = payload.get("schedules")
        if not isinstance(raw_list, list):
            raise HTTPException(status_code=400, detail="schedules list required")
        restored = schedules.restore_schedules(raw_list, session_id=session_id)
        return {"restored": restored, "schedules": schedules.list_schedules()}

    def _require_normal_memory_scope(scope: str) -> None:
        if scope != "normal":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "PRIVATE_SCOPE_DENIED",
                    "message": "Personal memory cannot be inspected or modified in Private windows.",
                },
            )

    @app.post("/v1/memory/sync")
    async def sync_memory_state(
        req: MemorySyncRequest,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(req.execution_scope)
        consent = await active_coordinator.sync_memory_snapshot(
            consent=req.consent,
            records=req.records,
            execution_scope=req.execution_scope,
        )
        return {"ok": True, "consent": consent, "active_count": len(req.records)}

    @app.get("/v1/memory/consent")
    async def get_memory_consent(
        execution_scope: str = "normal",
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(execution_scope)
        return active_coordinator.get_memory_consent()

    @app.post("/v1/memory/consent")
    async def update_memory_consent(
        patch: MemoryConsentUpdate,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(patch.execution_scope)
        try:
            return await active_coordinator.configure_memory(
                execution_scope=patch.execution_scope,
                explicit_memory_enabled=patch.explicit_memory_enabled,
                paused=patch.paused,
                retention_days=patch.retention_days,
                behavioral_observation_enabled=patch.behavioral_observation_enabled,
                routine_learning_enabled=patch.routine_learning_enabled,
                proactive_suggestions_enabled=patch.proactive_suggestions_enabled,
            )
        except MemoryStorageError as exc:
            code_status = (
                status.HTTP_403_FORBIDDEN
                if exc.code in {"PRIVATE_SCOPE_DENIED", "CONSENT_SCOPE_UNAVAILABLE"}
                else status.HTTP_400_BAD_REQUEST
            )
            raise HTTPException(
                status_code=code_status,
                detail={"code": exc.code, "message": exc.message},
            ) from None

    @app.get("/v1/memory/items")
    async def list_or_search_memory_items(
        q: str = "",
        category: MemoryCategory | None = None,
        limit: int = 100,
        execution_scope: str = "normal",
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(execution_scope)
        bounded_limit = max(1, min(200, int(limit)))
        if q.strip():
            sres = active_coordinator.memory_service.search(
                q.strip(),
                execution_scope=execution_scope,
                category=category,
                limit=bounded_limit,
                confirmed_only=False,
            )
            return {
                "allowed": sres.allowed,
                "blocked_reason": "" if sres.allowed else sres.reason,
                "consent_generation": sres.consent_generation,
                "total_count": sres.total_matches,
                "items": [it.model_dump() for it in sres.items],
            }
        lres = active_coordinator.memory_service.list_records(
            execution_scope=execution_scope,
            category=category,
            limit=bounded_limit,
        )
        return {
            "allowed": lres.ok,
            "blocked_reason": lres.error_code or "",
            "consent_generation": lres.consent_generation,
            "total_count": lres.total_count,
            "items": [r.model_dump() for r in lres.records],
        }

    @app.post("/v1/memory/items")
    async def create_memory_item(
        req: MemoryItemCreateRequest,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(req.execution_scope)
        meta = dict(req.metadata)
        if req.site_url.strip():
            meta["site_url"] = req.site_url.strip()
        prop = active_coordinator.memory_service.propose(
            operation="create",
            summary=req.summary,
            value=req.value or req.summary,
            category=req.category,
            key=req.key,
            metadata=meta,
            source=req.source,
            execution_scope=req.execution_scope,
        )
        if not prop.ok or prop.candidate is None:
            sc = (
                status.HTTP_403_FORBIDDEN
                if prop.error_code
                in {"MEMORY_DISABLED", "MEMORY_PAUSED", "PRIVATE_SCOPE_DENIED"}
                else status.HTTP_400_BAD_REQUEST
            )
            raise HTTPException(
                status_code=sc,
                detail={
                    "code": prop.error_code or "SENSITIVE_MEMORY_REJECTED",
                    "message": prop.error_message or "Rejected memory entry.",
                },
            )
        cand = prop.candidate
        if cand.duplicate_of_id and prop.record is not None:
            return {
                "ok": True,
                "duplicate": True,
                "record": prop.record.model_dump(),
                "consent_generation": prop.consent_generation,
            }
        if cand.conflict_detected and cand.memory_id and cand.expected_revision:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "MEMORY_CONFLICT",
                    "message": cand.confirmation_reason,
                    "conflicting_memory_id": cand.memory_id,
                    "conflicting_summary": cand.conflicting_summary,
                },
            )
        created = active_coordinator.memory_service.create(
            key=cand.key,
            summary=cand.summary,
            value=cand.value,
            category=cand.category,
            metadata=cand.metadata,
            source=req.source,
            confirmed=req.confirmed,
            execution_scope=req.execution_scope,
        )
        if not created.ok or created.record is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": created.error_code or "MEMORY_CREATE_FAILED",
                    "message": created.error_message or "Failed to save memory.",
                },
            )
        return {
            "ok": True,
            "duplicate": False,
            "record": created.record.model_dump(),
            "consent_generation": created.consent_generation,
        }

    @app.patch("/v1/memory/items/{memory_id}")
    async def update_memory_item(
        memory_id: str,
        req: MemoryItemUpdateRequest,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(req.execution_scope)
        upd = active_coordinator.memory_service.update(
            memory_id,
            summary=req.summary,
            value=req.value,
            category=req.category,
            key=req.key,
            metadata=req.metadata,
            expected_revision=req.expected_revision,
            source=MemorySource.UI_MEMORY_CENTER,
            execution_scope=req.execution_scope,
        )
        if not upd.ok or upd.record is None:
            code = upd.error_code or "MEMORY_UPDATE_FAILED"
            sc = (
                status.HTTP_409_CONFLICT
                if code in {"REVISION_CONFLICT", "MEMORY_REVISION_CONFLICT"}
                else (
                    status.HTTP_404_NOT_FOUND
                    if code == "MEMORY_NOT_FOUND"
                    else status.HTTP_400_BAD_REQUEST
                )
            )
            raise HTTPException(
                status_code=sc,
                detail={"code": code, "message": upd.error_message or "Update failed."},
            )
        return {
            "ok": True,
            "record": upd.record.model_dump(),
            "consent_generation": upd.consent_generation,
        }

    @app.delete("/v1/memory/items/{memory_id}")
    async def delete_memory_item(
        memory_id: str,
        execution_scope: str = "normal",
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(execution_scope)
        res = active_coordinator.memory_service.delete(
            memory_id, execution_scope=execution_scope
        )
        if not res.ok:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": res.error_code or "MEMORY_NOT_FOUND",
                    "message": res.error_message or "Memory record not found.",
                },
            )
        return {
            "ok": True,
            "deleted": True,
            "memory_id": memory_id,
            "consent_generation": res.consent_generation,
        }

    @app.post("/v1/memory/clear")
    async def clear_memory_items(
        req: MemoryClearRequest,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(req.execution_scope)
        if not req.confirm_clear_all:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "CONFIRMATION_REQUIRED",
                    "message": "Explicit confirm_clear_all=True is required before erasing all memories.",
                },
            )
        res = active_coordinator.memory_service.clear_all(
            execution_scope=req.execution_scope
        )
        await active_coordinator._revoke_pending_memory_work()
        return {
            "ok": True,
            "cleared_count": res.affected_count,
            "consent_generation": res.consent_generation,
        }

    @app.post("/v1/memory/export")
    async def export_memory_items(
        req: MemoryExportRequest,
        _session_id: str = Depends(require_desktop_channel),
    ) -> dict[str, Any]:
        _require_normal_memory_scope(req.execution_scope)
        if not req.acknowledge_plaintext_export:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "DISCLOSURE_REQUIRED",
                    "message": "Explicit plaintext export acknowledgement is required.",
                },
            )
        return active_coordinator.memory_service.export_records(
            req.memory_ids, execution_scope=req.execution_scope
        )

    return app
