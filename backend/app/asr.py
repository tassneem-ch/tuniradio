from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

from flask import current_app


class ASRError(Exception):
    pass


class ASRUnavailable(ASRError):
    pass


class AudioProcessingError(Exception):
    pass


@dataclass
class ASRSegment:
    start_ms: int
    end_ms: int
    text: str
    words: list | None = None
    confidence: float | None = None
    language_code: str | None = None


@dataclass
class ASRResult:
    full_text: str
    segments: list[ASRSegment] = field(default_factory=list)
    language_code: str | None = None
    duration_ms: int | None = None
    model_name: str = ""
    model_version: str = ""
    model_revision: str | None = None


@dataclass
class AudioProbe:
    duration_ms: int | None
    sample_rate: int | None
    channels: int | None
    format: str


def probe_wav(path: Path) -> AudioProbe | None:
    try:
        with wave.open(str(path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            channels = wf.getnchannels()
            if rate <= 0:
                return None
            return AudioProbe(
                duration_ms=int(round(frames * 1000 / rate)),
                sample_rate=rate,
                channels=channels,
                format="wav",
            )
    except (wave.Error, EOFError, OSError):
        return None


def ffprobe_available() -> bool:
    return shutil.which("ffprobe") is not None and shutil.which("ffmpeg") is not None


def probe_audio(path: Path, fallback_format: str = "unknown") -> AudioProbe:
    wav = probe_wav(path)
    if wav is not None:
        return wav
    if ffprobe_available():
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-show_entries",
                    "stream=sample_rate,channels,codec_type",
                    "-of",
                    "json",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
            data = json.loads(result.stdout or "{}")
            duration = float(data.get("format", {}).get("duration") or 0)
            audio_stream = next(
                (s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {}
            )
            return AudioProbe(
                duration_ms=int(round(duration * 1000)) if duration > 0 else None,
                sample_rate=int(audio_stream["sample_rate"]) if audio_stream.get("sample_rate") else None,
                channels=int(audio_stream["channels"]) if audio_stream.get("channels") else None,
                format=fallback_format,
            )
        except (subprocess.SubprocessError, ValueError, OSError, json.JSONDecodeError):
            pass
    return AudioProbe(duration_ms=None, sample_rate=None, channels=None, format=fallback_format)


def prepare_audio_for_asr(source: Path, target_dir: Path) -> Path:
    """Return a 16 kHz mono PCM WAV path. Uses the original WAV when already suitable."""
    wav = probe_wav(source)
    if wav is not None and wav.sample_rate == 16000 and wav.channels == 1:
        return source
    if not ffprobe_available():
        raise AudioProcessingError(
            "FFmpeg is required to normalise non-16kHz/non-mono or compressed audio, but it is not installed."
        )
    target = target_dir / "normalised.wav"
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(source),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(target),
            ],
            capture_output=True,
            timeout=300,
            check=True,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise AudioProcessingError("FFmpeg could not decode/normalise the audio.") from exc
    if not target.is_file() or target.stat().st_size == 0:
        raise AudioProcessingError("FFmpeg produced an empty file.")
    return target


class ASRAdapter:
    provider = "base"

    def transcribe(self, audio_path: Path, *, duration_ms: int | None, language: str | None, options: dict) -> ASRResult:
        raise NotImplementedError


class UnavailableAdapter(ASRAdapter):
    provider = "unavailable"

    def transcribe(self, audio_path: Path, *, duration_ms: int | None, language: str | None, options: dict) -> ASRResult:
        raise ASRUnavailable(
            "No ASR provider is configured. Set ASR_PROVIDER=fake for pipeline tests or ASR_PROVIDER=faster_whisper in the worker."
        )


class FakeAdapter(ASRAdapter):
    provider = "fake"

    def transcribe(self, audio_path: Path, *, duration_ms: int | None, language: str | None, options: dict) -> ASRResult:
        duration = int(duration_ms or 1000)
        text = options.get("fake_text") or "Fake transcript for pipeline testing. This text is not a real transcription."
        return ASRResult(
            full_text=text,
            segments=[ASRSegment(start_ms=0, end_ms=duration, text=text)],
            language_code=language or "ar",
            duration_ms=duration,
            model_name="fake-asr",
            model_version="1",
            model_revision="fake",
        )


class FasterWhisperAdapter(ASRAdapter):
    provider = "faster_whisper"

    def __init__(self, config):
        self.model_name = config.get("ASR_MODEL")
        self.model_version = config.get("ASR_MODEL_VERSION", "ct2-int8")
        self.device = config.get("ASR_DEVICE", "cpu")
        self.compute_type = config.get("ASR_COMPUTE_TYPE", "int8")
        self.cpu_threads = int(config.get("ASR_CPU_THREADS", "4"))
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise ASRUnavailable(
                    "faster-whisper is not installed in the worker environment."
                ) from exc
            self._model = WhisperModel(
                self.model_name,
                device=self.device,
                compute_type=self.compute_type,
                cpu_threads=self.cpu_threads,
                num_workers=1,
            )
        return self._model

    def transcribe(self, audio_path: Path, *, duration_ms: int | None, language: str | None, options: dict) -> ASRResult:
        model = self._load()
        lang = language or options.get("language_hint") or current_app.config.get("ASR_LANGUAGE") or "ar"
        if lang == "auto":
            lang = None
        try:
            raw_segments, info = model.transcribe(
                str(audio_path),
                language=lang,
                task="transcribe",
                beam_size=int(options.get("beam_size", 3)),
                vad_filter=bool(options.get("vad_filter", True)),
                condition_on_previous_text=False,
            )
            segments = []
            for seg in raw_segments:
                segments.append(
                    ASRSegment(
                        start_ms=max(0, int(round(seg.start * 1000))),
                        end_ms=max(0, int(round(seg.end * 1000))),
                        text=(seg.text or "").strip(),
                        words=None,
                    )
                )
        except Exception as exc:
            raise ASRError(f"faster-whisper transcription failed: {exc}") from exc
        segments.sort(key=lambda s: (s.start_ms, s.end_ms))
        full_text = " ".join(s.text for s in segments if s.text).strip()
        return ASRResult(
            full_text=full_text,
            segments=segments,
            language_code=getattr(info, "language", None) or language,
            duration_ms=int(round(getattr(info, "duration", 0) * 1000)) if getattr(info, "duration", None) else duration_ms,
            model_name=self.model_name,
            model_version=self.model_version,
            model_revision=options.get("model_revision"),
        )


def build_asr_adapter(config) -> ASRAdapter:
    provider = (config.get("ASR_PROVIDER") or "unavailable").lower()
    if provider == "fake":
        return FakeAdapter()
    if provider == "faster_whisper":
        return FasterWhisperAdapter(config)
    return UnavailableAdapter()


def get_asr_adapter() -> ASRAdapter:
    adapter = current_app.extensions.get("tuniradio_asr")
    if adapter is None:
        adapter = build_asr_adapter(current_app.config)
        current_app.extensions["tuniradio_asr"] = adapter
    return adapter
