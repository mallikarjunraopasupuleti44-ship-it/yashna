"""Local offline English STT, wake-word detection, continuous VAD, and Piper TTS."""

from .audio import (
    AudioValidationError,
    ValidatedAudio,
    decode_streaming_chunk,
    encode_pcm_s16le_base64,
    prepare_audio,
)
from .engine import (
    DisabledSpeechTranscriber,
    FasterWhisperTranscriber,
    SpeechTranscriber,
    TranscriptSegmentStats,
    TranscriptValidationOutcome,
    inspect_stt_model_cache,
    validate_transcript,
)
from .models import (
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
    sanitize_transcript_text,
)
from .spoken import format_spoken_command_response
from .tts import (
    DisabledSpeechSynthesizer,
    PiperSpeechSynthesizer,
    SpeechSynthesizer,
    inspect_piper_voices,
    inspect_winrt_voices,
)
from .vad import ContinuousVadStateMachine, StreamingSileroVad, StreamingVad
from .wake import (
    ContinuousWakeManager,
    SherpaOnnxWakeDetector,
    WakeManagerProtocol,
    WakeWordDetector,
    inspect_kws_model_cache,
)

__all__ = [
    "AudioValidationError",
    "ContinuousVadStateMachine",
    "ContinuousWakeManager",
    "DisabledSpeechSynthesizer",
    "DisabledSpeechTranscriber",
    "FasterWhisperTranscriber",
    "PiperSpeechSynthesizer",
    "SherpaOnnxWakeDetector",
    "SpeechSynthesizer",
    "SpeechTranscriber",
    "StreamingSileroVad",
    "StreamingVad",
    "TranscriptSegmentStats",
    "TranscriptValidationOutcome",
    "TtsPlaybackReport",
    "TtsSynthesizeResult",
    "TtsSynthesizeSubmission",
    "ValidatedAudio",
    "VoiceAudioSubmission",
    "VoiceCancelSubmission",
    "VoiceSettingsUpdate",
    "VoiceStatus",
    "VoiceTranscriptionResult",
    "WakeChunkResult",
    "WakeChunkSubmission",
    "WakeManagerProtocol",
    "WakeWordDetector",
    "decode_streaming_chunk",
    "encode_pcm_s16le_base64",
    "format_spoken_command_response",
    "inspect_kws_model_cache",
    "inspect_piper_voices",
    "inspect_stt_model_cache",
    "inspect_winrt_voices",
    "prepare_audio",
    "sanitize_transcript_text",
    "validate_transcript",
]
