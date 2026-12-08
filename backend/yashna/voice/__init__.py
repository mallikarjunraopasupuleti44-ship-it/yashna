"""Local offline English speech recognition and audio processing modules."""

from .audio import AudioValidationError, ValidatedAudio, prepare_audio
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
    VoiceAudioSubmission,
    VoiceCancelSubmission,
    VoiceStatus,
    VoiceTranscriptionResult,
    sanitize_transcript_text,
)

__all__ = [
    "AudioValidationError",
    "DisabledSpeechTranscriber",
    "FasterWhisperTranscriber",
    "SpeechTranscriber",
    "TranscriptSegmentStats",
    "TranscriptValidationOutcome",
    "ValidatedAudio",
    "VoiceAudioSubmission",
    "VoiceCancelSubmission",
    "VoiceStatus",
    "VoiceTranscriptionResult",
    "inspect_stt_model_cache",
    "prepare_audio",
    "sanitize_transcript_text",
    "validate_transcript",
]
