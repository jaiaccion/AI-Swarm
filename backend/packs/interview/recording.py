"""Recording pipeline: ffmpeg -> 16 kHz mono mp3 chunks -> speech MCP (Whisper) -> stitched segments -> LLM speaker labels.

Runs as a background asyncio task per interview; progress lives in iv_interviews.recording (polled by the UI).
"""
import asyncio
import base64
import json
import logging
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, select

from app.config import settings
from app.core import audit
from app.core.mcp import manager
from app.core.runtime import agent_runner
from app.core.runtime.executor import _latest_snapshot
from app.db.base import SessionLocal, new_id, utcnow
from app.models import Agent, AgentVersion
from packs.interview.mcp_servers._common import plan_chunks, stamp
from packs.interview.models import Interview, Job, Candidate, TranscriptSegment

log = logging.getLogger("interview.recording")

ALLOWED_EXT = (".mp3", ".wav", ".m4a", ".webm", ".mp4", ".mov", ".ogg", ".flac", ".aac")
CHUNK_SEC = 600  # 10 minutes: ~3.6 MB of 48 kbps mp3, far below Groq Whisper's 25 MB limit
LABEL_BATCH = 40
ACTIVE = ("uploaded", "converting", "transcribing", "labeling")
_jobs: dict[str, asyncio.Task] = {}


# ---------------------------------------------------------------- helpers
def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("ffmpeg not found: install ffmpeg or `pip install imageio-ffmpeg`") from exc


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=900)


def probe_duration(path: Path) -> float:
    r = _run([ffmpeg_exe(), "-hide_banner", "-i", str(path)])
    import re
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
    if not m:
        raise RuntimeError("Could not read the media file (is it a valid audio/video file?)")
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def make_chunk(src: Path, dst: Path, start: float, length: float) -> None:
    r = _run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.2f}", "-t", f"{length:.2f}",
              "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k", str(dst)])
    if r.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        raise RuntimeError("ffmpeg could not extract audio: " + (r.stderr or "")[-200:].strip())


def heuristic_speaker(text: str, prev: str | None) -> str:
    t = text.strip()
    if t.endswith("?"):
        return "interviewer"
    return "candidate" if prev in (None, "interviewer", "candidate") else "candidate"


async def set_state(iid: str, **fields) -> dict:
    async with SessionLocal() as s, s.begin():
        i = await s.get(Interview, iid)
        rec = {**(i.recording or {}), **fields, "updated_at": utcnow().isoformat()}
        i.recording = rec  # new dict object so the JSON column change is detected
    return rec


def is_running(iid: str) -> bool:
    t = _jobs.get(iid)
    return bool(t and not t.done())


async def effective_state(iid: str, rec: dict | None) -> dict | None:
    """A job marked active whose task is gone (server restarted) is reported as failed instead of spinning forever."""
    if rec and rec.get("status") in ACTIVE and not is_running(iid):
        return await set_state(iid, status="failed", error="Interrupted by a server restart. Upload the recording again.")
    return rec


async def run_pack_agent(key: str, input_: dict, extra: dict, provider: str, model: str | None, actor: str) -> dict:
    """Run one pack agent outside a swarm (token usage is still metered + audited by the LLM gateway)."""
    async with SessionLocal() as s:
        row = (await s.execute(select(Agent).where(Agent.key == key))).scalar()
        if not row:
            raise RuntimeError(f"Agent '{key}' is not installed")
        snap = await _latest_snapshot(s, AgentVersion, AgentVersion.agent_id, row.id, row)
    out, _tokens, _calls = await agent_runner.execute(
        snap, {"input": input_, "outputs": {}, "last": {}}, provider=provider, model=model, actor=actor, extra=extra)
    return out


# ---------------------------------------------------------------- transcription
async def _transcribe_chunk(path: Path) -> list[dict]:
    b64 = base64.b64encode(path.read_bytes()).decode()
    last = "unknown error"
    for attempt in range(3):
        try:
            res = await manager.call("speech.transcribe", {"audio_b64": b64, "mime": "audio/mpeg"})
        except Exception as exc:  # noqa: BLE001
            res = {"error": str(exc)[:200]}
        if isinstance(res, dict) and not res.get("error"):
            return res.get("segments") or []
        last = (res or {}).get("error", last) if isinstance(res, dict) else last
        await asyncio.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Transcription failed: {last}")


async def _label(iid: str, provider: str, model: str | None, actor: str, warnings: list[str]) -> None:
    async with SessionLocal() as s:
        i = await s.get(Interview, iid)
        job, cand = await s.get(Job, i.job_id), await s.get(Candidate, i.candidate_id)
        segs = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.interview_id == iid, TranscriptSegment.source == "recording")
                                .order_by(TranscriptSegment.ts, TranscriptSegment.idx))).scalars().all()
    batches = [segs[k:k + LABEL_BATCH] for k in range(0, len(segs), LABEL_BATCH)]
    prev: list[dict] = []
    ctx = {"job_title": job.title, "candidate_name": cand.name}
    for n, batch in enumerate(batches):
        try:
            out = await run_pack_agent("speaker_labeling", ctx, {
                "segments": [{"i": k, "text": x.text[:400]} for k, x in enumerate(batch)], "previous": prev[-4:]},
                provider, model, actor)
            labels = {int(x["i"]): x["speaker"] for x in out.get("labels", []) if isinstance(x, dict)
                      and x.get("speaker") in ("interviewer", "candidate") and str(x.get("i", "")).lstrip("-").isdigit()}
        except Exception as exc:  # noqa: BLE001
            labels = {}
            warnings.append(f"Speaker labelling batch {n + 1} failed ({str(exc)[:80]}); heuristic labels kept")
        async with SessionLocal() as s, s.begin():
            for k, x in enumerate(batch):
                row = await s.get(TranscriptSegment, x.id)
                if row and k in labels:
                    row.speaker = labels[k]
                    x.speaker = labels[k]
        prev = [{"speaker": x.speaker, "text": x.text[:200]} for x in batch]
        await set_state(iid, stage=f"Labelling speakers ({n + 1}/{len(batches)})",
                        percent=int(72 + 26 * (n + 1) / len(batches)), warnings=warnings)


async def process_recording(iid: str, path: Path, filename: str, provider: str, model: str | None, actor: str) -> None:
    work = path.parent / f"chunks-{new_id()[:8]}"
    warnings: list[str] = []
    try:
        work.mkdir(parents=True, exist_ok=True)
        await set_state(iid, status="converting", stage="Reading media", percent=4)
        duration = await asyncio.to_thread(probe_duration, path)
        if duration > settings.max_recording_minutes * 60:
            raise RuntimeError(f"Recording is {duration / 60:.0f} min; the limit is {settings.max_recording_minutes} min")
        chunks = plan_chunks(duration, CHUNK_SEC)
        if not chunks:
            raise RuntimeError("The recording is empty")
        await set_state(iid, duration_sec=round(duration, 1), chunks=len(chunks), percent=8)
        segments: list[dict] = []
        for n, (start, length) in enumerate(chunks):
            await set_state(iid, status="transcribing", stage=f"Transcribing part {n + 1}/{len(chunks)}",
                            percent=int(8 + 62 * n / len(chunks)))
            part = work / f"part-{n:03d}.mp3"
            await asyncio.to_thread(make_chunk, path, part, start, length)
            for sg in await _transcribe_chunk(part):
                text = (sg.get("text") or "").strip()
                if text:
                    segments.append({"start": round(start + float(sg.get("start") or 0), 2), "text": text})
            part.unlink(missing_ok=True)
        if not segments:
            raise RuntimeError("No speech was detected in the recording")
        segments.sort(key=lambda x: x["start"])
        base = utcnow()
        prev = None
        async with SessionLocal() as s, s.begin():
            await s.execute(delete(TranscriptSegment).where(TranscriptSegment.interview_id == iid,
                                                            TranscriptSegment.source == "recording"))
            for k, sg in enumerate(segments):
                prev = heuristic_speaker(sg["text"], prev)
                s.add(TranscriptSegment(interview_id=iid, speaker=prev, text=sg["text"], source="recording",
                                        start_sec=sg["start"], idx=k, ts=base + timedelta(seconds=sg["start"])))
            i = await s.get(Interview, iid)
            if i.status in ("scheduled", "screened", "live"):
                i.status = "transcribed"
        await set_state(iid, status="labeling", stage="Labelling speakers", percent=72, segments=len(segments))
        await _label(iid, provider, model, actor, warnings)
        await set_state(iid, status="done", stage="Done", percent=100, warnings=warnings, error=None,
                        segments=len(segments))
        await audit.record(actor, "recording.processed", "interview", iid,
                           {"file": filename, "duration_sec": round(duration), "segments": len(segments)})
    except asyncio.CancelledError:
        await set_state(iid, status="failed", error="Cancelled")
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("recording %s failed: %s", iid, exc)
        await set_state(iid, status="failed", error=str(exc)[:400], warnings=warnings)
        await audit.record(actor, "recording.failed", "interview", iid, {"error": str(exc)[:200]})
    finally:
        shutil.rmtree(work, ignore_errors=True)
        path.unlink(missing_ok=True)


async def relabel(iid: str, provider: str, model: str | None, actor: str) -> None:
    warnings: list[str] = []
    try:
        await set_state(iid, status="labeling", stage="Labelling speakers", percent=72, error=None)
        await _label(iid, provider, model, actor, warnings)
        await set_state(iid, status="done", stage="Done", percent=100, warnings=warnings)
        await audit.record(actor, "recording.relabeled", "interview", iid, {})
    except Exception as exc:  # noqa: BLE001
        await set_state(iid, status="failed", error=str(exc)[:400])


def launch(iid: str, coro) -> None:
    t = asyncio.create_task(coro)
    _jobs[iid] = t
    t.add_done_callback(lambda _t, k=iid: _jobs.pop(k, None) if _jobs.get(k) is _t else None)


def rec_dir(iid: str) -> Path:
    d = Path(settings.data_dir) / "recordings" / iid
    d.mkdir(parents=True, exist_ok=True)
    return d


def seg_time(seg: TranscriptSegment, t0) -> str:
    return stamp(seg.ts, t0)
