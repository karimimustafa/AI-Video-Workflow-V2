"""Speech to text with Whisper, behind one interface and two backends.

mlx     Apple Silicon: `mlx-whisper`, OpenAI's Whisper weights converted for Apple's MLX framework (GPU).
openai  Elsewhere: OpenAI's own `openai-whisper` package on PyTorch (CUDA when present, else CPU).

Both return {"words": [(start, end, text)], "language", "backend", "model", "device", "seconds"}.
Language is detected on a short excerpt (detect_wav) and restricted to the house languages.
"""
from __future__ import annotations

import platform
import sys
import time
from typing import Protocol

from ..settings import Settings

DECODE = dict(word_timestamps=True, condition_on_previous_text=False, temperature=(0.0, 0.2, 0.4))


class Transcriber(Protocol):
    name: str

    def transcribe(self, wav: str, language: str | None, prompt: str | None, detect_wav: str | None,
                   allowed: tuple[str, ...]) -> dict: ...


def _words(result: dict) -> list[tuple[float, float, str]]:
    return [(float(w["start"]), float(w["end"]), w["word"])
            for seg in result.get("segments", []) for w in seg.get("words", []) or [] if w["word"].strip()]


def _pick(probs, allowed: tuple[str, ...]) -> str:
    if isinstance(probs, list):
        probs = probs[0]
    among = {k: v for k, v in probs.items() if k in allowed} or dict(probs)
    return max(among, key=among.get)


class MlxWhisper:
    name = "mlx"

    def __init__(self, repo: str):
        self.repo = repo

    def detect(self, wav: str, allowed: tuple[str, ...]) -> str:
        import mlx.core as mx
        import mlx_whisper
        from mlx_whisper.audio import N_FRAMES, load_audio, log_mel_spectrogram, pad_or_trim
        from mlx_whisper.load_models import load_model
        try:
            model = load_model(self.repo)
            mel = log_mel_spectrogram(load_audio(wav), n_mels=model.dims.n_mels)
            mel = pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16)
            _, probs = model.detect_language(mel)
            return _pick(probs, allowed)
        except Exception:  # internals differ between mlx-whisper versions: fall back to the public API
            return mlx_whisper.transcribe(wav, path_or_hf_repo=self.repo, verbose=None)["language"]

    def transcribe(self, wav, language, prompt, detect_wav, allowed):
        import mlx_whisper
        t0 = time.time()
        if language is None and detect_wav:
            language = self.detect(detect_wav, allowed)
        result = mlx_whisper.transcribe(wav, path_or_hf_repo=self.repo, language=language, initial_prompt=prompt,
                                        verbose=None, **DECODE)
        return {"words": _words(result), "language": result.get("language") or language, "backend": self.name,
                "model": self.repo, "device": "apple-gpu", "seconds": round(time.time() - t0, 1)}


class OpenAIWhisper:
    name = "openai"

    def __init__(self, model: str):
        self.model_name = model

    def transcribe(self, wav, language, prompt, detect_wav, allowed):
        import torch
        import whisper
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        t0 = time.time()
        model = whisper.load_model(self.model_name, device=dev)
        if language is None and detect_wav:
            audio = whisper.pad_or_trim(whisper.load_audio(detect_wav))
            mel = whisper.log_mel_spectrogram(audio, model.dims.n_mels).to(model.device)
            _, probs = model.detect_language(mel)
            language = _pick(probs, allowed)
        result = model.transcribe(wav, language=language, initial_prompt=prompt, fp16=(dev == "cuda"), **DECODE)
        del model
        if dev == "cuda":
            torch.cuda.empty_cache()
        return {"words": _words(result), "language": result.get("language") or language, "backend": self.name,
                "model": self.model_name, "device": dev, "seconds": round(time.time() - t0, 1)}


def apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def from_settings(s: Settings) -> Transcriber:
    backend = str(s.get("speech", "backend")).lower()
    if backend == "auto":
        backend = "mlx" if apple_silicon() else "openai"
    if backend == "mlx":
        return MlxWhisper(s.get("speech", "mlx_model"))
    if backend == "openai":
        return OpenAIWhisper(s.get("speech", "openai_model"))
    raise ValueError(f"settings: [speech] backend must be auto, mlx or openai, not '{backend}'")
