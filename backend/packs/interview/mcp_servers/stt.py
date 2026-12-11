"""Audio decoding + local faster-whisper (ported from reference audio.py / speech.py)."""
import io
import threading

SAMPLE_RATE = 16_000
_model = None
_lock = threading.Lock()


def decode_audio(data: bytes):
    import av
    import numpy as np
    if not data:
        raise RuntimeError("The audio chunk is empty.")
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    pieces = []

    def collect(frames):
        if frames is None:
            return
        for f in (frames if isinstance(frames, (list, tuple)) else [frames]):
            pieces.append(f.to_ndarray().reshape(-1))

    with av.open(io.BytesIO(data), mode="r") as c:
        stream = next((s for s in c.streams if s.type == "audio"), None)
        if stream is None:
            raise RuntimeError("The recording has no audio track.")
        for frame in c.decode(stream):
            collect(resampler.resample(frame))
    try:
        collect(resampler.resample(None))
    except Exception:  # noqa: BLE001
        pass
    return np.concatenate(pieces).astype(np.float32) / 32768.0 if pieces else np.zeros(0, dtype=np.float32)


def transcribe_local(data: bytes, model_name: str, language: str | None = "en") -> list[dict]:
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            _model = WhisperModel(model_name, compute_type="int8")
    audio = decode_audio(data)
    if audio.size < 0.3 * SAMPLE_RATE:
        return []
    segs, _ = _model.transcribe(audio, vad_filter=True, condition_on_previous_text=False,
                                language=language or None)
    return [{"start": s.start, "text": s.text.strip()} for s in segs if s.text.strip()]
