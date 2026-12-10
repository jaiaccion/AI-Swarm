"""Interview pack: REST API, audio WebSocket, run hooks and output post-processors."""
import asyncio
import base64
import json
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import current_user, http_error, ws_user
from app.api.runs import extract_text
from app.core import audit
from app.core.graph import graph
from app.core.llm import gateway
from app.core.mcp import manager
from app.core.runtime import executor
from app.db.base import SessionLocal, new_id, utcnow
from packs.interview.mcp_servers._common import grounded, norm
from packs.interview.models import Candidate, Interview, Job, Report, Suggestion, TranscriptSegment

log = logging.getLogger("interview")
router = APIRouter(prefix="/interview", tags=["interview"], dependencies=[Depends(current_user)])
ws_router = APIRouter()


# ---------------------------------------------------------------- serializers
def _job(j): return {"id": j.id, "title": j.title, "description": j.description, "skills": j.skills or [],
                     "created_at": j.created_at.isoformat()}
def _cand(c): return {"id": c.id, "name": c.name, "email": c.email, "resume_text": c.resume_text,
                      "created_at": c.created_at.isoformat()}


async def _interview(s, i: Interview, detail=False) -> dict:
    rep = (await s.execute(select(Report).where(Report.interview_id == i.id).order_by(Report.created_at.desc()).limit(1))).scalar()
    d = {"id": i.id, "job_id": i.job_id, "candidate_id": i.candidate_id, "status": i.status,
         "screening": i.screening, "evaluation": i.evaluation, "report": rep.content if rep else None,
         "run_ids": i.run_ids or [], "created_at": i.created_at.isoformat()}
    j, c = await s.get(Job, i.job_id), await s.get(Candidate, i.candidate_id)
    d["job"], d["candidate"] = (_job(j) if j else None), (_cand(c) if c else None)
    if detail:
        segs = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.interview_id == i.id)
                                .order_by(TranscriptSegment.ts))).scalars()
        sug = (await s.execute(select(Suggestion).where(Suggestion.interview_id == i.id).order_by(Suggestion.ts))).scalars()
        d["segments"] = [{"id": x.id, "speaker": x.speaker, "text": x.text, "ts": x.ts.isoformat()} for x in segs]
        d["suggestions"] = [{"id": x.id, "text": x.text, "ts": x.ts.isoformat()} for x in sug]
    return d


# ---------------------------------------------------------------- jobs / candidates
class JobIn(BaseModel):
    title: str
    description: str = ""
    skills: list[str] = []


@router.get("/jobs")
async def list_jobs():
    async with SessionLocal() as s:
        return [_job(j) for j in (await s.execute(select(Job).order_by(Job.created_at.desc()))).scalars()]


@router.post("/jobs", status_code=201)
async def create_job(body: JobIn, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        j = Job(**body.model_dump())
        s.add(j)
    await audit.record(user["username"], "job.created", "job", j.id, {"title": j.title})
    await graph.upsert("Role", j.id, j.title, {}, [("REQUIRES", "Skill", sk) for sk in j.skills])
    return _job(j)


@router.get("/candidates")
async def list_candidates():
    async with SessionLocal() as s:
        return [_cand(c) for c in (await s.execute(select(Candidate).order_by(Candidate.created_at.desc()))).scalars()]


@router.post("/candidates", status_code=201)
async def create_candidate(request: Request, user=Depends(current_user)):
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/"):
        form = await request.form()
        name, email, text = str(form.get("name") or ""), str(form.get("email") or ""), str(form.get("resume_text") or "")
        up = form.get("resume") or form.get("file")
        if up is not None and hasattr(up, "read"):
            try:
                text = extract_text(up.filename or "resume.txt", await up.read())
            except Exception:  # noqa: BLE001
                raise HTTPException(400, "Could not read the resume file")
    else:
        body = await request.json()
        name, email, text = body.get("name", ""), body.get("email", ""), body.get("resume_text", "")
    if not name.strip():
        raise HTTPException(400, "name is required")
    async with SessionLocal() as s, s.begin():
        c = Candidate(name=name.strip(), email=email, resume_text=text)
        s.add(c)
    await audit.record(user["username"], "candidate.created", "candidate", c.id, {"name": c.name})
    await graph.upsert("Candidate", c.id, c.name, {"email": email})
    return _cand(c)


# ---------------------------------------------------------------- interviews
class InterviewIn(BaseModel):
    job_id: str
    candidate_id: str


class LLMIn(BaseModel):
    provider: str
    model: str | None = None


@router.get("/interviews")
async def list_interviews():
    async with SessionLocal() as s:
        rows = (await s.execute(select(Interview).order_by(Interview.created_at.desc()))).scalars().all()
        return [await _interview(s, i) for i in rows]


@router.post("/interviews", status_code=201)
async def create_interview(body: InterviewIn, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        if not await s.get(Job, body.job_id) or not await s.get(Candidate, body.candidate_id):
            raise HTTPException(404, "Job or candidate not found")
        i = Interview(job_id=body.job_id, candidate_id=body.candidate_id)
        s.add(i)
    await audit.record(user["username"], "interview.created", "interview", i.id, body.model_dump())
    await graph.upsert("Interview", i.id, f"Interview {i.id[:8]}", {"status": i.status},
                       [("FOR_ROLE", "Role", i.job_id), ("OF_CANDIDATE", "Candidate", i.candidate_id)])
    async with SessionLocal() as s:
        return await _interview(s, i, True)


async def _load(s, iid) -> Interview:
    i = await s.get(Interview, iid)
    if not i:
        raise HTTPException(404, "Interview not found")
    return i


@router.get("/interviews/{iid}")
async def get_interview(iid: str):
    async with SessionLocal() as s:
        return await _interview(s, await _load(s, iid), True)


async def _start(iid: str, swarm: str, body: LLMIn, user, status: str | None = None) -> dict:
    async with SessionLocal() as s:
        i = await _load(s, iid)
    try:
        run = await executor.start_run(swarm, {"interview_id": iid, "job_id": i.job_id, "candidate_id": i.candidate_id},
                                       body.provider, body.model, user["username"])
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)
    async with SessionLocal() as s, s.begin():
        i = await s.get(Interview, iid)
        i.run_ids = [*(i.run_ids or []), run["id"]]
        if status:
            i.status = status
    await graph.upsert("Run", run["id"], run["swarm_name"], {}, [("EVALUATES", "Interview", iid)])
    return run


@router.post("/interviews/{iid}/screen")
async def screen(iid: str, body: LLMIn, user=Depends(current_user)):
    return await _start(iid, "interview-screening", body, user)


class SegmentIn(BaseModel):
    speaker: str
    text: str


async def add_segment(iid: str, speaker: str, text: str) -> dict:
    async with SessionLocal() as s, s.begin():
        i = await _load(s, iid)
        seg = TranscriptSegment(interview_id=iid, speaker=speaker, text=text.strip(), ts=utcnow())
        s.add(seg)
        if i.status in ("scheduled", "screened"):
            i.status = "live"
    return {"id": seg.id, "speaker": speaker, "text": seg.text, "ts": seg.ts.isoformat()}


@router.post("/interviews/{iid}/segments", status_code=201)
async def post_segment(iid: str, body: SegmentIn, user=Depends(current_user)):
    if body.speaker not in ("interviewer", "candidate") or not body.text.strip():
        raise HTTPException(400, "speaker must be interviewer|candidate and text is required")
    seg = await add_segment(iid, body.speaker, body.text)
    await audit.record(user["username"], "transcript.segment_added", "interview", iid, {"speaker": body.speaker})
    return seg


async def generate_suggestions(iid: str, provider: str, model: str | None, actor: str) -> tuple[list[str], str]:
    run = await executor.start_run("interview-live", {"interview_id": iid}, provider, model, actor, wait=True)
    if run["status"] != "completed":
        raise HTTPException(502, f"Suggestion run {run['status']}: {run.get('error') or ''}")
    texts = (run.get("output") or {}).get("questions", {}).get("suggestions", [])
    async with SessionLocal() as s, s.begin():
        for t in texts:
            s.add(Suggestion(interview_id=iid, text=t))
        i = await s.get(Interview, iid)
        i.run_ids = [*(i.run_ids or []), run["id"]]
    return texts, run["id"]


@router.post("/interviews/{iid}/suggest")
async def suggest(iid: str, body: LLMIn, user=Depends(current_user)):
    async with SessionLocal() as s:
        await _load(s, iid)
    texts, run_id = await generate_suggestions(iid, body.provider, body.model, user["username"])
    return {"suggestions": texts, "run_id": run_id}


@router.post("/interviews/{iid}/evaluate")
async def evaluate(iid: str, body: LLMIn, user=Depends(current_user)):
    async with SessionLocal() as s:
        await _load(s, iid)
        n = (await s.execute(select(TranscriptSegment.id).where(TranscriptSegment.interview_id == iid).limit(1))).scalar()
    if not n:
        raise HTTPException(400, "No transcript yet: add transcript segments before evaluating")
    return await _start(iid, "interview-evaluation", body, user, status="completed")


# ---------------------------------------------------------------- audio websocket
def _default_provider() -> str:
    return "groq" if gateway.is_configured("groq") else "gemini" if gateway.is_configured("gemini") else "ollama"


@ws_router.websocket("/ws/interview/{iid}/audio")
async def ws_audio(ws: WebSocket, iid: str, token: str | None = None):
    if not ws_user(token):
        await ws.close(code=4401)
        return
    await ws.accept()
    cfg = {"speaker": None, "provider": _default_provider(), "model": None}
    busy = {"suggest": False}

    async def suggest_bg():
        try:
            texts, _ = await generate_suggestions(iid, cfg["provider"], cfg["model"], "live-copilot")
            await ws.send_json({"type": "suggestions", "data": texts})
        except Exception as exc:  # noqa: BLE001
            detail = getattr(exc, "detail", str(exc))
            await ws.send_json({"type": "error", "data": f"Suggestions failed: {detail}"})
        finally:
            busy["suggest"] = False

    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("text"):
                try:
                    cfg.update({k: v for k, v in json.loads(msg["text"]).items() if k in cfg})
                except ValueError:
                    pass
                continue
            data = msg.get("bytes")
            if not data:
                continue
            try:
                res = await manager.call("speech.transcribe", {"audio_b64": base64.b64encode(data).decode()})
            except Exception as exc:  # noqa: BLE001
                await ws.send_json({"type": "error", "data": str(exc)[:300]})
                continue
            if isinstance(res, dict) and res.get("error"):
                await ws.send_json({"type": "error", "data": res["error"]})
                continue
            got_candidate = False
            for seg in res.get("segments", []):
                text = seg["text"]
                speaker = cfg["speaker"] or ("interviewer" if text.rstrip().endswith("?") else "candidate")
                saved = await add_segment(iid, speaker, text)
                await ws.send_json({"type": "segment", "data": {"speaker": speaker, "text": text, "ts": saved["ts"]}})
                got_candidate = got_candidate or speaker == "candidate"
            if got_candidate and not busy["suggest"]:
                busy["suggest"] = True
                asyncio.create_task(suggest_bg())
    except (WebSocketDisconnect, RuntimeError):
        pass


# ---------------------------------------------------------------- run hooks
def _iid(run) -> str | None:
    return (run.get("input") or {}).get("interview_id")


async def on_screening(event, run, outputs, extra):
    iid = _iid(run)
    if event != "completed" or not iid:
        return
    scr = dict(outputs.get("screener") or {})
    scr["role_analysis"] = outputs.get("role_analysis")
    scr["retrieval"] = (outputs.get("retrieval") or {}).get("passages")
    async with SessionLocal() as s, s.begin():
        i = await s.get(Interview, iid)
        if i:
            i.screening = scr
            if i.status == "scheduled":
                i.status = "screened"


async def on_evaluation(event, run, outputs, extra):
    iid = _iid(run)
    if not iid:
        return
    async with SessionLocal() as s, s.begin():
        i = await s.get(Interview, iid)
        if not i:
            return
        if event == "waiting_approval":
            ev = dict(outputs.get("evaluator") or {})
            rep = outputs.get("reporter") or {}
            ev.setdefault("recommendation", rep.get("recommendation"))
            i.evaluation, i.status = ev, "evaluated"
            if rep and not (await s.execute(select(Report.id).where(Report.interview_id == iid).limit(1))).scalar():
                s.add(Report(interview_id=iid, content=rep))
        elif event == "completed":
            decided = [a for a in extra.get("approvals", []) if a["type"] == "final_verdict" and a["status"] != "pending"]
            if decided:
                i.status = "approved" if decided[-1]["status"] == "approved" else "rejected"
                i.evaluation = {**(i.evaluation or {}), "final_decision": decided[-1]["status"],
                                "decision_comment": decided[-1].get("comment")}
    if event == "completed":
        await graph.upsert("Interview", iid, f"Interview {iid[:8]}", {"status": i.status})


HOOKS = {"interview-screening": [on_screening], "interview-evaluation": [on_evaluation]}
HOOKS = {k: v[0] for k, v in HOOKS.items()}


# ---------------------------------------------------------------- post-processors
def ground_evidence(output: dict, ctx: dict) -> dict:
    """Keep only evidence quotes that really occur in the transcript; lower confidence when none survive."""
    source = ((ctx.get("tool") or {}).get("transcript") or {}).get("transcript", "")
    comps = []
    for c in output.get("competencies") or []:
        if not isinstance(c, dict):
            continue
        ev = [e if isinstance(e, str) else json.dumps(e) for e in (c.get("evidence") or [])]
        kept = [e for e in ev if grounded(e, source)]
        try:
            conf = max(0.0, min(1.0, float(c.get("confidence", 0.5))))
            score = max(0.0, min(10.0, float(c.get("score", 0))))
        except (TypeError, ValueError):
            conf, score = 0.3, 0.0
        if ev and not kept:
            conf = round(conf * 0.5, 2)
            c["note"] = "No evidence quote could be verified in the transcript"
        comps.append({**c, "name": c.get("name", "competency"), "score": score, "confidence": conf, "evidence": kept})
    output["competencies"] = comps
    return output


def dedupe_questions(output: dict, ctx: dict) -> dict:
    asked = {norm(q) for q in (((ctx.get("tool") or {}).get("transcript") or {}).get("asked") or [])}
    qs, texts = [], []
    for q in output.get("questions") or []:
        q = q if isinstance(q, dict) else {"text": str(q)}
        t = (q.get("text") or "").strip()
        if t and norm(t) not in asked and t not in texts:
            qs.append(q)
            texts.append(t)
    output["questions"], output["suggestions"] = qs, texts
    return output


POSTPROCESSORS = {"interview.ground_evidence": ground_evidence, "interview.dedupe_questions": dedupe_questions}
