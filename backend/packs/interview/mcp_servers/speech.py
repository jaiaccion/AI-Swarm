"""MCP server: speech-to-text. Engine from settings table (SPEECH_ENGINE): local faster-whisper or Groq whisper-large-v3."""
import asyncio
import base64

import httpx
from mcp.server.fastmcp import FastMCP

from app.config import settings
from app.db.base import SessionLocal
from app.models import SettingKV

mcp = FastMCP("speech")
GROQ_STT = "https://api.groq.com/openai/v1/audio/transcriptions"


async def _engine() -> str:
    async with SessionLocal() as s:
        row = await s.get(SettingKV, "speech_engine")
    return (row.value.get("value") if row else None) or settings.speech_engine


@mcp.tool()
async def transcribe(audio_b64: str, mime: str = "audio/webm") -> dict:
    """Transcribe one audio chunk (base64, webm/opus or wav). Returns {engine, text, segments:[{start,text}]}."""
    data = base64.b64decode(audio_b64)
    engine = await _engine()
    if engine == "groq":
        if not settings.groq_configured:
            return {"error": "Groq is not configured; set GROQ_API_KEY or switch speech engine to local"}
        ext = ("wav" if "wav" in mime else "ogg" if "ogg" in mime else "mp4" if "mp4" in mime
               else "mp3" if "mpeg" in mime or "mp3" in mime else "webm")
        async with httpx.AsyncClient(timeout=180) as c:
            r = await c.post(GROQ_STT, headers={"Authorization": f"Bearer {settings.groq_api_key}"},
                             data={"model": "whisper-large-v3", "response_format": "verbose_json",
                                   **({"language": settings.whisper_language} if settings.whisper_language else {})},
                             files={"file": (f"chunk.{ext}", data, mime)})
        if r.status_code >= 400:
            return {"error": f"Groq transcription failed ({r.status_code}): {r.text[:160]}"}
        j = r.json()
        segs = [{"start": s.get("start", 0), "text": s["text"].strip()} for s in j.get("segments", []) if s["text"].strip()]
        return {"engine": "groq", "text": (j.get("text") or "").strip(), "segments": segs}
    try:
        from packs.interview.mcp_servers.stt import transcribe_local
        segs = await asyncio.to_thread(transcribe_local, data, settings.whisper_model, settings.whisper_language or None)
    except ImportError:
        return {"error": "Local speech engine not installed (pip install -r requirements-ml.txt) - use Groq in Settings"}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"Transcription failed: {str(exc)[:200]}"}
    return {"engine": "local", "text": " ".join(s["text"] for s in segs), "segments": segs}


if __name__ == "__main__":
    mcp.run()
