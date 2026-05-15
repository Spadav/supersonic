import io
import json
import logging
import subprocess
import asyncio
import re
import time
from pathlib import Path
from typing import Generator

import numpy as np
import soundfile as sf
from supertonic import TTS

from voice_map import OPENAI_TO_SUPERTONIC, NATIVE_VOICES, resolve_voice
from text_normalizer import normalize_text

log = logging.getLogger(__name__)

SUPPORTED_LANGS = [
    "en", "ko", "ja", "ar", "bg", "cs", "da", "de", "el", "es", "et", "fi",
    "fr", "hi", "hr", "hu", "id", "it", "lt", "lv", "nl", "pl", "pt",
    "ro", "ru", "sk", "sl", "sv", "tr", "uk", "vi",
]

CONTENT_TYPES = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "opus": "audio/opus",
    "flac": "audio/flac",
    "pcm": "audio/pcm",
}


class TTSEngine:
    def __init__(self, model: str = "supertonic-3", auto_download: bool = True):
        self._model = None
        self._model_name = model
        self._auto_download = auto_download
        self._voice_cache = {}
        self._ffmpeg_available = self._check_ffmpeg()

    @property
    def model(self) -> TTS:
        if self._model is None:
            self._load()
        return self._model

    @property
    def sample_rate(self) -> int:
        return self.model.sample_rate

    @property
    def voice_names(self) -> list:
        return self.model.voice_style_names

    def _load(self):
        log.info("Loading Supertonic model: %s ...", self._model_name)
        self._model = TTS(model=self._model_name, auto_download=self._auto_download)
        log.info("Model loaded. Sample rate: %d, Voices: %s",
                 self.sample_rate, self.voice_names)
        for v in self.voice_names:
            self._voice_cache[v] = self.model.get_voice_style(v)
        log.info("Cached %d voice styles.", len(self._voice_cache))

    def _check_ffmpeg(self) -> bool:
        try:
            subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=5)
            return True
        except (subprocess.TimeoutExpired, FileNotFoundError):
            log.warning("ffmpeg not found — MP3/Opus/Flac output will fall back to WAV")
            return False

    def _get_voice_style(self, voice: str):
        """Get voice style — handles both built-in and custom path-based voices."""
        sv = self._voice_cache.get(voice)
        if sv is None:
            if voice.endswith(".json") or "/" in voice:
                log.info("Loading custom voice from: %s", voice)
                sv = self.model.get_voice_style_from_path(voice)
                self._voice_cache[voice] = sv
            else:
                sv = self.model.get_voice_style(voice)
                self._voice_cache[voice] = sv
        return sv

    def _split_text(self, text: str, max_length: int) -> list:
        """Split text into chunks at sentence boundaries, respecting max_length."""
        if len(text) <= max_length:
            return [text]

        # Split on sentence boundaries, then merge small chunks
        sentences = re.split(r'([.!?]+\s+)', text)
        chunks = []
        current = ""

        for part in sentences:
            if len(current) + len(part) <= max_length:
                current += part
            else:
                if current:
                    chunks.append(current.strip())
                current = part

        if current:
            # If current is still too long, hard split
            while len(current) > max_length:
                # Find last space within limit
                split_at = current.rfind(" ", 0, max_length)
                if split_at == -1:
                    split_at = max_length
                chunks.append(current[:split_at].strip())
                current = current[split_at:].strip()
            if current:
                chunks.append(current.strip())

        return chunks

    def stream_chunks(self, text: str, voice: str, lang: str,
                      speed: float, steps: int,
                      max_chunk_length: int = 300) -> Generator[str, None, None]:
        """Stream synthesis results as SSE events.

        Supertonic returns a full waveform for each text chunk. To make streaming
        usable in clients, each synthesized chunk is sliced into small PCM frames.
        """
        chunks = self._split_text(text, max_chunk_length)
        sv = self._get_voice_style(voice)
        frame_duration = 0.2
        bytes_per_sample = 2
        frame_bytes = int(self.sample_rate * frame_duration) * bytes_per_sample

        # Send metadata
        yield json.dumps({
            "type": "metadata",
            "total_chunks": len(chunks),
            "sample_rate": self.sample_rate,
            "frame_duration": frame_duration,
        })

        frame_index = 0
        for idx, chunk in enumerate(chunks):
            if not chunk.strip():
                continue

            # Normalize each chunk individually (preserves context)
            normalized = normalize_text(chunk, lang)

            waveform, duration = self.model.synthesize(
                normalized, voice_style=sv, total_steps=steps,
                speed=speed, lang=lang,
                max_chunk_length=max_chunk_length,
                silence_duration=0.3,
            )
            dur = float(duration[0]) if hasattr(duration, '__getitem__') else float(duration)

            # Convert to PCM bytes
            pcm = np.clip(waveform.flatten(), -1, 1)
            pcm_bytes = (pcm * 32767).astype(np.int16).tobytes()

            # Send as base64-encoded SSE event
            import base64
            for offset in range(0, len(pcm_bytes), frame_bytes):
                frame = pcm_bytes[offset:offset + frame_bytes]
                if not frame:
                    continue
                sample_count = len(frame) // bytes_per_sample
                b64 = base64.b64encode(frame).decode('ascii')
                yield json.dumps({
                    "type": "chunk",
                    "index": frame_index,
                    "text_chunk": idx,
                    "duration": sample_count / self.sample_rate,
                    "pcm_base64": b64,
                })
                frame_index += 1

        # Send completion event
        yield json.dumps({
            "type": "done",
        })

    def synthesize_chunked(self, text: str, voice: str, lang: str,
                           speed: float, steps: int,
                           max_chunk_length: int = 300) -> tuple:
        """Split text into chunks, synthesize each, concatenate and return."""
        chunks = self._split_text(text, max_chunk_length)
        all_waveforms = []
        total_duration = 0.0
        t0 = time.perf_counter()

        sv = self._get_voice_style(voice)
        text = normalize_text(text, lang)

        for chunk in chunks:
            if not chunk.strip():
                continue
            wf, dur = self.model.synthesize(
                chunk, voice_style=sv, total_steps=steps,
                speed=speed, lang=lang, max_chunk_length=max_chunk_length,
                silence_duration=0.3
            )
            all_waveforms.append(wf)
            dur = float(dur[0]) if hasattr(dur, '__getitem__') else float(dur)
            total_duration += dur

        if not all_waveforms:
            return np.array([]), 0.0, 0.0

        waveform = np.concatenate(all_waveforms)
        gen_time = time.perf_counter() - t0
        log.info("Chunked synthesis: %d chunks, %.1f chars in %.2fs (dur=%.2fs)",
                 len(all_waveforms), sum(len(c) for c in chunks), gen_time, total_duration)
        return waveform, total_duration, gen_time

    def synthesize(
        self,
        text: str,
        voice: str = "M1",
        lang: str = "en",
        speed: float = 1.055555,
        steps: int = 5,
        response_format: str = "wav",
    ) -> tuple:
        """Synthesize speech. Returns (audio_bytes, duration_sec, gen_time_sec)."""
        t0 = time.perf_counter()

        sv = self._get_voice_style(voice)
        text = normalize_text(text, lang)
        waveform, duration = self.model.synthesize(
            text, voice_style=sv, total_steps=steps, speed=speed, lang=lang
        )

        duration = float(duration[0]) if hasattr(duration, '__getitem__') else float(duration)
        gen_time = time.perf_counter() - t0
        log.info("Synthesized %.1f chars in %.2fs (dur=%.2fs)", len(text), gen_time, duration)

        audio_bytes = self._encode(waveform, response_format, duration)
        return audio_bytes, duration, gen_time

    def _encode(self, waveform: np.ndarray, fmt: str, duration: float) -> bytes:
        if fmt == "wav":
            buf = io.BytesIO()
            sf.write(buf, waveform.flatten(), self.sample_rate, format="WAV", subtype="PCM_16")
            return buf.getvalue()

        if fmt == "pcm":
            pcm = np.clip(waveform.flatten(), -1, 1)
            return (pcm * 32767).astype(np.int16).tobytes()

        if fmt in ("mp3", "opus", "flac") and self._ffmpeg_available:
            return self._ffmpeg_convert(waveform, fmt)

        log.warning("Format '%s' not available, falling back to WAV", fmt)
        buf = io.BytesIO()
        sf.write(buf, waveform.flatten(), self.sample_rate, format="WAV", subtype="PCM_16")
        return buf.getvalue()

    def _ffmpeg_convert(self, waveform: np.ndarray, fmt: str) -> bytes:
        buf = io.BytesIO()
        sf.write(buf, waveform.flatten(), self.sample_rate, format="WAV", subtype="PCM_16")
        buf.seek(0)

        proc = subprocess.run(
            ["ffmpeg", "-i", "pipe:0", "-f", fmt, "pipe:1"],
            input=buf.getvalue(), capture_output=True, timeout=60
        )
        if proc.returncode != 0:
            log.error("ffmpeg failed: %s", proc.stderr.decode(errors='replace'))
            raise RuntimeError(f"ffmpeg conversion failed for {fmt}")
        return proc.stdout


# Singleton instance
engine = TTSEngine()
