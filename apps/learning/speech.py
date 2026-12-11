"""
Server speech recognition (STT) with Whisper (faster-whisper, runs locally on the CPU).

* The model is downloaded once (about 145 MB for `base.en`) and cached by Hugging Face.
* Audio arrives as 16 kHz mono WAV (the frontend converts every recording), so no ffmpeg is needed.
* Recordings are not stored: they are transcribed in memory and discarded.

If faster-whisper is not installed or the model cannot load, `available()` is False and the app falls back
to the browser's speech recognition.
"""
from __future__ import annotations

import io
import logging
import os
import threading
import wave

from django.conf import settings

log = logging.getLogger(__name__)
_lock = threading.Lock()
_model = None
_failed = False

MAX_SECONDS = 180


class SpeechError(Exception):
    pass


def installed() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except Exception:  # noqa: BLE001 - any import problem means "not available"
        return False
    return True


def enabled() -> bool:
    return bool(settings.SPEAKUP.get('STT_ENABLED', True)) and installed() and not _failed


def available() -> bool:
    """True when the model is loaded or can be loaded."""
    return enabled()


def model():
    global _model, _failed
    if _model is not None:
        return _model
    with _lock:
        if _model is None:
            try:
                from faster_whisper import WhisperModel

                name = settings.SPEAKUP.get('STT_MODEL', 'base.en')
                log.info('Loading speech model %s (first time it is downloaded)…', name)
                _model = WhisperModel(name, device='cpu', compute_type='int8', cpu_threads=_threads())
            except Exception as exc:  # noqa: BLE001
                _failed = True
                log.warning('Speech model could not load: %s', exc)
                raise SpeechError('stt_unavailable') from exc
    return _model


def _threads() -> int:
    """STT_THREADS, or half the CPU cores: the same computer often runs a live call in the browser."""
    configured = int(settings.SPEAKUP.get('STT_THREADS', 0) or 0)
    return configured or max(1, (os.cpu_count() or 2) // 2)


def preload_in_background() -> None:
    """Starts downloading/loading the model so the first learner does not wait."""
    if enabled():
        threading.Thread(target=lambda: _safe_load(), name='stt-preload', daemon=True).start()


def _safe_load():
    try:
        model()
    except SpeechError:
        pass


def read_wav(data: bytes):
    """PCM WAV → float32 mono 16 kHz numpy array."""
    import numpy as np

    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise SpeechError('bad_audio') from exc
    if width != 2:
        raise SpeechError('bad_audio')
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if rate != 16000 and len(audio):
        target = int(len(audio) * 16000 / rate)
        audio = np.interp(np.linspace(0, len(audio) - 1, target), np.arange(len(audio)), audio).astype(np.float32)
    if len(audio) > MAX_SECONDS * 16000:
        raise SpeechError('audio_too_long')
    return audio


def transcribe(data: bytes, *, hint: str | None = None) -> dict:
    """Returns {text, words[{word, probability, start, end}], duration_sec, speech_sec, wpm, long_pauses}."""
    import numpy as np

    audio = read_wav(data)
    duration = len(audio) / 16000
    if duration < 0.3 or float(np.abs(audio).max(initial=0)) < 0.003:
        return _result('', [], duration)
    segments, _info = model().transcribe(
        audio, language='en', beam_size=5, word_timestamps=True, vad_filter=True,
        vad_parameters={'min_silence_duration_ms': 500}, condition_on_previous_text=False,
        initial_prompt=hint,
    )
    words = []
    for seg in segments:
        if seg.no_speech_prob > 0.8 and seg.avg_logprob < -1:
            continue  # hallucination on silence
        for w in seg.words or []:
            words.append({'word': w.word.strip(), 'probability': round(float(w.probability), 3), 'start': round(float(w.start), 2), 'end': round(float(w.end), 2)})
    return _result(' '.join(w['word'] for w in words).strip(), words, duration)


def _result(text: str, words: list[dict], duration: float) -> dict:
    speech = (words[-1]['end'] - words[0]['start']) if words else 0.0
    pauses = sum(1 for a, b in zip(words, words[1:]) if b['start'] - a['end'] > 1.2)
    return {
        'text': text,
        'words': words,
        'duration_sec': round(duration, 1),
        'speech_sec': round(speech, 1),
        'wpm': round(len(words) / speech * 60) if speech > 1 else 0,
        'long_pauses': pauses,
        'source': 'whisper',
    }
