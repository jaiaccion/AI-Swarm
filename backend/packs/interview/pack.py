"""Interview pack: REST API, audio WebSocket, recording upload, run hooks and output post-processors."""
import asyncio
import base64
import hmac
import json
import logging
import time
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.deps import current_user, http_error, ws_user
from app.config import settings
from app.core import audit
from app.core.graph import graph
from app.core.llm import gateway
from app.core.mcp import manager
from app.core.runtime import executor
from app.db.base import SessionLocal, new_id, utcnow
from app.models import Run
from packs.interview import live
from packs.interview import recording as rec
from packs.interview import teams
from packs.interview.mcp_servers._common import (clean_rubric, compare_scores, compute_ats, default_rubric, extract_document_text,
                                                 extract_skills, finalize_report_output, rubric_fingerprint,
                                                 role_level_of, score_against_rubric, stamp)
from packs.interview.models import Candidate, Interview, Job, Report, Suggestion, TranscriptSegment

log = logging.getLogger("interview")
router = APIRouter(prefix="/interview", tags=["interview"], dependencies=[Depends(current_user)])
ws_router = APIRouter()

MAX_DOC_BYTES = 10_000_000


# ---------------------------------------------------------------- serializers
def _fp(j: Job) -> str:
    return rubric_fingerprint(j.title, j.description, j.skills or [], j.rubric)


def _job(j):
    return {"id": j.id, "title": j.title, "description": j.description, "skills": j.skills or [],
            "rubric": j.rubric, "rubric_effective": j.rubric or default_rubric(), "rubric_is_default": not j.rubric,
            "jd_filename": j.jd_filename or "", "fingerprint": _fp(j), "created_at": j.created_at.isoformat()}


def _cand(c): return {"id": c.id, "name": c.name, "email": c.email, "resume_text": c.resume_text,
                      "created_at": c.created_at.isoformat()}


def _comparison(i: Interview, j: Job | None):
    ev = i.evaluation or {}
    if not i.human_scores or not ev.get("competencies") or ev.get("scale") != "1-5":
        return None
    rubric = ev.get("rubric") or (j.rubric if j and j.rubric else default_rubric())
    return compare_scores(ev["competencies"], i.human_scores, rubric)


async def _interview(s, i: Interview, detail=False) -> dict:
    rep = (await s.execute(select(Report).where(Report.interview_id == i.id).order_by(Report.created_at.desc()).limit(1))).scalar()
    d = {"id": i.id, "job_id": i.job_id, "candidate_id": i.candidate_id, "status": i.status,
         "screening": i.screening, "evaluation": i.evaluation, "report": rep.content if rep else None,
         "run_ids": i.run_ids or [], "human_scores": i.human_scores, "recording": i.recording,
         "ats": i.ats, "created_at": i.created_at.isoformat()}
    j, c = await s.get(Job, i.job_id), await s.get(Candidate, i.candidate_id)
    d["job"], d["candidate"] = (_job(j) if j else None), (_cand(c) if c else None)
    fp = _fp(j) if j else None
    ev_fp = (i.evaluation or {}).get("job_fingerprint")
    d["evaluation_stale"] = bool(ev_fp and fp and ev_fp != fp)  # job/JD/rubric edited after this evaluation
    sc_fp = (i.screening or {}).get("job_fingerprint")
    d["screening_stale"] = bool(sc_fp and fp and sc_fp != fp)
    d["ats_stale"] = bool((i.ats or {}).get("job_fingerprint") and fp and i.ats["job_fingerprint"] != fp)
    d["comparison"] = _comparison(i, j)
    if detail:
        segs = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.interview_id == i.id)
                                .order_by(TranscriptSegment.ts, TranscriptSegment.idx))).scalars().all()
        sug = (await s.execute(select(Suggestion).where(Suggestion.interview_id == i.id).order_by(Suggestion.ts))).scalars()
        t0 = (segs[0].ts - timedelta(seconds=segs[0].start_sec or 0)) if segs else None
        d["segments"] = [{"id": x.id, "speaker": x.speaker, "text": x.text, "ts": x.ts.isoformat(),
                          "source": x.source or "live", "start_sec": x.start_sec, "time": stamp(x.ts, t0)} for x in segs]
        d["suggestions"] = [{"id": x.id, "text": x.text, "ts": x.ts.isoformat()} for x in sug]  # legacy plain-text suggestions
        d["copilot"] = i.copilot or {"sets": [], "asked": [], "summary": "", "level": None}
    return d


# ---------------------------------------------------------------- request parsing (multipart or JSON)
async def _read_upload(up, what: str) -> tuple[str, str]:
    data = await up.read()
    if len(data) > MAX_DOC_BYTES:
        raise HTTPException(413, f"{what} file too large (10 MB max)")
    try:
        return up.filename or "", extract_document_text(up.filename or "", data)
    except ValueError as exc:
        raise HTTPException(400, f"{what}: {exc}")
    except Exception:  # noqa: BLE001
        raise HTTPException(400, f"Could not read the {what.lower()} file")


def _skill_list(v) -> list[str] | None:
    if v is None:
        return None
    parts = v if isinstance(v, list) else str(v).split(",")
    out: list[str] = []
    for p in parts:
        p = str(p).strip()
        if p and p.lower() not in {x.lower() for x in out}:
            out.append(p[:60])
    return out


async def _parse_fields(request: Request) -> dict:
    """Fields: name, email, job_title, job_description, skills, resume_text (None = not sent). Files override pasted text."""
    f: dict = {"jd_filename": None}
    if request.headers.get("content-type", "").startswith("multipart/"):
        form = await request.form()
        for k in ("name", "email", "job_title", "job_description", "skills", "resume_text"):
            f[k] = str(form[k]) if k in form else None
        jd, rs = form.get("jd_file"), form.get("resume") or form.get("file")
        if jd is not None and hasattr(jd, "read") and (jd.filename or ""):
            f["jd_filename"], f["job_description"] = await _read_upload(jd, "Job description")
        if rs is not None and hasattr(rs, "read") and (rs.filename or ""):
            _, f["resume_text"] = await _read_upload(rs, "Resume")
    else:
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "Invalid JSON body")
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object expected")
        for k in ("name", "email", "job_title", "job_description", "skills", "resume_text"):
            f[k] = body.get(k)
    f["skills"] = _skill_list(f.get("skills"))
    return f


# ---------------------------------------------------------------- legacy jobs / candidates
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
    if not body.title.strip():
        raise HTTPException(400, "title is required")
    async with SessionLocal() as s, s.begin():
        j = Job(title=body.title.strip(), description=body.description, skills=body.skills)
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
    f = await _parse_fields(request)
    if not (f.get("name") or "").strip():
        raise HTTPException(400, "name is required")
    async with SessionLocal() as s, s.begin():
        c = Candidate(name=f["name"].strip(), email=f.get("email") or "", resume_text=f.get("resume_text") or "")
        s.add(c)
    await audit.record(user["username"], "candidate.created", "candidate", c.id, {"name": c.name})
    await graph.upsert("Candidate", c.id, c.name, {"email": c.email})
    return _cand(c)


# ---------------------------------------------------------------- interviews
class InterviewIn(BaseModel):
    job_id: str
    candidate_id: str


class LLMIn(BaseModel):
    provider: str | None = None   # optional: the global model (Settings) is used when omitted
    model: str | None = None


async def _resolve(provider: str | None, model: str | None) -> tuple[str, str]:
    """Explicit provider, else the global model. Unconfigured/unselected -> HTTP 400 with a clear message."""
    try:
        prov, mod = await gateway.resolve_model(provider or None, model or None)
    except gateway.ProviderNotConfigured as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)
    if not gateway.is_configured(prov):
        raise HTTPException(400, f"Provider '{prov}' is not configured")
    return prov, mod


@router.get("/interviews")
async def list_interviews():
    async with SessionLocal() as s:
        rows = (await s.execute(select(Interview).order_by(Interview.created_at.desc()))).scalars().all()
        return [await _interview(s, i) for i in rows]


async def _graph_interview(i: Interview, job: Job, cand: Candidate):
    await graph.upsert("Role", job.id, job.title, {}, [("REQUIRES", "Skill", sk) for sk in job.skills or []])
    await graph.upsert("Candidate", cand.id, cand.name, {"email": cand.email})
    await graph.upsert("Interview", i.id, f"Interview {i.id[:8]}", {"status": i.status},
                       [("FOR_ROLE", "Role", job.id), ("OF_CANDIDATE", "Candidate", cand.id)])


@router.post("/interviews", status_code=201)
async def create_interview(body: InterviewIn, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        if not await s.get(Job, body.job_id) or not await s.get(Candidate, body.candidate_id):
            raise HTTPException(404, "Job or candidate not found")
        i = Interview(job_id=body.job_id, candidate_id=body.candidate_id)
        s.add(i)
    await audit.record(user["username"], "interview.created", "interview", i.id, body.model_dump())
    async with SessionLocal() as s:
        return await _interview(s, i, True)


@router.post("/interviews/intake", status_code=201)
async def intake(request: Request, user=Depends(current_user)):
    """One call: candidate + job (reused when title and JD text match an existing job) + a scheduled interview."""
    f = await _parse_fields(request)
    name, title = (f.get("name") or "").strip(), (f.get("job_title") or "").strip()
    desc = (f.get("job_description") or "").strip()
    if not name:
        raise HTTPException(400, "Candidate name is required")
    if not title:
        raise HTTPException(400, "Job title is required")
    if not desc:
        raise HTTPException(400, "Job description is required: paste the text or upload a .pdf/.docx/.txt/.md file")
    skills = f["skills"] if f.get("skills") else extract_skills(desc)
    reused = False
    async with SessionLocal() as s, s.begin():
        job = None
        for j in (await s.execute(select(Job).where(func.lower(Job.title) == title.lower()))).scalars():
            if " ".join((j.description or "").split()) == " ".join(desc.split()):
                job, reused = j, True
                break
        if job is None:
            job = Job(title=title, description=desc, skills=skills, jd_filename=f.get("jd_filename") or "")
            s.add(job)
        cand = Candidate(name=name, email=(f.get("email") or "").strip(), resume_text=f.get("resume_text") or "")
        s.add(cand)
        await s.flush()
        i = Interview(job_id=job.id, candidate_id=cand.id, status="scheduled")
        s.add(i)
    actor = user["username"]
    await audit.record(actor, "candidate.created", "candidate", cand.id, {"name": cand.name})
    if not reused:
        await audit.record(actor, "job.created", "job", job.id, {"title": job.title})
    await audit.record(actor, "interview.created", "interview", i.id,
                       {"job_id": job.id, "candidate_id": cand.id, "job_reused": reused})
    await _graph_interview(i, job, cand)
    async with SessionLocal() as s:
        d = await _interview(s, i, True)
    d["job_reused"] = reused
    return d


async def _load(s, iid) -> Interview:
    i = await s.get(Interview, iid)
    if not i:
        raise HTTPException(404, "Interview not found")
    return i


async def _writable_job(s, i: Interview) -> tuple[Job, bool]:
    """The job to edit for this interview. A job shared with other interviews is forked (copied) so their results
    and rubrics stay untouched."""
    job = await s.get(Job, i.job_id)
    others = (await s.execute(select(func.count()).select_from(Interview).where(Interview.job_id == job.id, Interview.id != i.id))).scalar()
    if not others:
        return job, False
    fork = Job(title=job.title, description=job.description, skills=list(job.skills or []), rubric=job.rubric,
               jd_filename=job.jd_filename)
    s.add(fork)
    await s.flush()
    i.job_id = fork.id
    return fork, True


@router.get("/interviews/{iid}")
async def get_interview(iid: str):
    async with SessionLocal() as s:
        return await _interview(s, await _load(s, iid), True)


@router.put("/interviews/{iid}")
async def update_interview(iid: str, request: Request, user=Depends(current_user)):
    """Edit candidate (name, email, resume) and job (title, JD text or file, skills). Fields not sent stay unchanged."""
    f = await _parse_fields(request)
    forked, changed = False, []
    async with SessionLocal() as s, s.begin():
        i = await _load(s, iid)
        cand = await s.get(Candidate, i.candidate_id)
        if f.get("name") is not None:
            if not f["name"].strip():
                raise HTTPException(400, "Candidate name cannot be empty")
            cand.name = f["name"].strip()
        if f.get("email") is not None:
            cand.email = f["email"].strip()
        if f.get("resume_text") is not None and f["resume_text"] != cand.resume_text:
            cand.resume_text = f["resume_text"]
            changed.append("resume")
        job = await s.get(Job, i.job_id)
        new_title = (f["job_title"] or "").strip() if f.get("job_title") is not None else job.title
        new_desc = (f["job_description"] or "").strip() if f.get("job_description") is not None else job.description
        if not new_title:
            raise HTTPException(400, "Job title cannot be empty")
        if not new_desc:
            raise HTTPException(400, "Job description cannot be empty")
        new_skills = f["skills"] if f.get("skills") is not None else list(job.skills or [])
        if (new_title, new_desc, new_skills) != (job.title, job.description, list(job.skills or [])) or f.get("jd_filename"):
            job, forked = await _writable_job(s, i)
            job.title, job.description, job.skills = new_title, new_desc, new_skills
            if f.get("jd_filename"):
                job.jd_filename = f["jd_filename"]
            changed.append("job")
    await audit.record(user["username"], "interview.updated", "interview", iid, {"changed": changed, "job_forked": forked})
    async with SessionLocal() as s:
        i = await _load(s, iid)
        job, cand = await s.get(Job, i.job_id), await s.get(Candidate, i.candidate_id)
        d = await _interview(s, i, True)
    await _graph_interview(i, job, cand)
    d["job_forked"] = forked
    return d


# ---------------------------------------------------------------- rubric
class RubricIn(BaseModel):
    rubric: list[dict] | None = None


@router.put("/interviews/{iid}/rubric")
async def save_rubric(iid: str, body: RubricIn, user=Depends(current_user)):
    try:
        rubric = clean_rubric(body.rubric) if body.rubric is not None else None
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    async with SessionLocal() as s, s.begin():
        i = await _load(s, iid)
        job, forked = await _writable_job(s, i)
        job.rubric = rubric
    await audit.record(user["username"], "rubric.saved", "interview", iid,
                       {"competencies": len(rubric or []), "reset_to_default": rubric is None, "job_forked": forked})
    async with SessionLocal() as s:
        return await _interview(s, await _load(s, iid), True)


@router.post("/interviews/{iid}/rubric/suggest")
async def suggest_rubric(iid: str, body: LLMIn, user=Depends(current_user)):
    """LLM suggestion from the JD. Not saved: the interviewer edits it and saves with PUT .../rubric."""
    async with SessionLocal() as s:
        i = await _load(s, iid)
        job = await s.get(Job, i.job_id)
    prov, mod = await _resolve(body.provider, body.model)
    try:
        await gateway.check_budget(prov)
        out = await rec.run_pack_agent("rubric_builder", {"job": {"title": job.title, "description": job.description[:3800],
                                                                   "skills": job.skills or []}}, {}, prov,
                                       mod, user["username"])
        rubric = clean_rubric(out.get("competencies") or out.get("rubric") or [])
    except ValueError as exc:
        raise HTTPException(502, f"The model returned an unusable rubric: {exc}")
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)
    await audit.record(user["username"], "rubric.suggested", "interview", iid, {"competencies": len(rubric)})
    return {"rubric": rubric}


# ---------------------------------------------------------------- human scores
class HumanIn(BaseModel):
    scores: dict[str, int | None]
    recommendation: str | None = None
    notes: str | None = None


@router.put("/interviews/{iid}/human-scores")
async def save_human_scores(iid: str, body: HumanIn, user=Depends(current_user)):
    if body.recommendation not in (None, "", "strong_hire", "hire", "no_hire", "strong_no_hire"):
        raise HTTPException(400, "recommendation must be strong_hire|hire|no_hire|strong_no_hire")
    async with SessionLocal() as s, s.begin():
        i = await _load(s, iid)
        job = await s.get(Job, i.job_id)
        rubric = (i.evaluation or {}).get("rubric") or job.rubric or default_rubric()
        names = {r["name"] for r in rubric}
        scores = {}
        for k, v in body.scores.items():
            if k not in names:
                raise HTTPException(400, f"Unknown competency '{k}'")
            if v is None:
                continue
            if not 1 <= v <= 5:
                raise HTTPException(400, f"Score for '{k}' must be between 1 and 5")
            scores[k] = v
        if not scores:
            raise HTTPException(400, "Enter at least one score")
        i.human_scores = {"scores": scores, "recommendation": body.recommendation or None, "notes": (body.notes or "")[:2000],
                          "by": user["username"], "at": utcnow().isoformat()}
    await audit.record(user["username"], "interview.human_scores", "interview", iid,
                       {"scores": scores, "recommendation": body.recommendation})
    async with SessionLocal() as s:
        return await _interview(s, await _load(s, iid), True)


@router.get("/accuracy")
async def accuracy():
    """Aggregate human-vs-AI agreement over all interviews that have both an evaluation and human scores."""
    async with SessionLocal() as s:
        rows = (await s.execute(select(Interview).where(Interview.human_scores.is_not(None)))).scalars().all()
        items = []
        for i in rows:
            j = await s.get(Job, i.job_id)
            cmp = _comparison(i, j)
            if not cmp or cmp["agreement_pct"] is None:
                continue
            c = await s.get(Candidate, i.candidate_id)
            items.append({"interview_id": i.id, "candidate": c.name if c else "", "job": j.title if j else "",
                          "agreement_pct": cmp["agreement_pct"], "avg_abs_diff": cmp["avg_abs_diff"],
                          "disagreements": len(cmp["disagreements"]),
                          "ai_recommendation": (i.evaluation or {}).get("recommendation"),
                          "human_recommendation": cmp["recommendation"]})
    n = len(items)
    both_rec = [x for x in items if x["ai_recommendation"] and x["human_recommendation"]]
    return {"interviews": n,
            "avg_agreement_pct": round(sum(x["agreement_pct"] for x in items) / n, 1) if n else None,
            "avg_abs_diff": round(sum(x["avg_abs_diff"] for x in items) / n, 2) if n else None,
            "disagreements": sum(x["disagreements"] for x in items),
            "recommendation_match_pct": round(100 * sum(x["ai_recommendation"] == x["human_recommendation"] for x in both_rec)
                                              / len(both_rec), 1) if both_rec else None,
            "items": items}


# ---------------------------------------------------------------- screening / transcript / suggestions / evaluation
async def _start(iid: str, swarm: str, body: LLMIn, user) -> dict:
    async with SessionLocal() as s:
        i = await _load(s, iid)
    prov, mod = await _resolve(body.provider, body.model)
    try:
        run = await executor.start_run(swarm, {"interview_id": iid, "job_id": i.job_id, "candidate_id": i.candidate_id},
                                       prov, mod, user["username"])
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)
    async with SessionLocal() as s, s.begin():
        i = await s.get(Interview, iid)
        i.run_ids = [*(i.run_ids or []), run["id"]]
    await graph.upsert("Run", run["id"], run["swarm_name"], {}, [("EVALUATES", "Interview", iid)])
    return run


@router.post("/interviews/{iid}/screen")
async def screen(iid: str, body: LLMIn, user=Depends(current_user)):
    """Legacy resume screening swarm (the UI now uses /ats)."""
    return await _start(iid, "interview-screening", body, user)


@router.post("/interviews/{iid}/ats")
async def analyze_profile(iid: str, body: LLMIn, user=Depends(current_user)):
    """ATS profile analysis (resume vs JD + skills). Starts swarm `interview-ats`; result lands in interview.ats."""
    async with SessionLocal() as s:
        i = await _load(s, iid)
        cand = await s.get(Candidate, i.candidate_id)
    if not (cand.resume_text or "").strip():
        raise HTTPException(400, "Add the candidate's resume (Details tab) before analysing the profile")
    return await _start(iid, "interview-ats", body, user)


class SegmentIn(BaseModel):
    speaker: str
    text: str


class SegmentPatch(BaseModel):
    speaker: str | None = None
    text: str | None = None


async def add_segment(iid: str, speaker: str, text: str, source: str = "live") -> dict:
    async with SessionLocal() as s, s.begin():
        i = await _load(s, iid)
        seg = TranscriptSegment(interview_id=iid, speaker=speaker, text=text.strip(), ts=utcnow(), source=source)
        s.add(seg)
        if i.status in ("scheduled", "screened"):
            i.status = "live"
    return {"id": seg.id, "speaker": speaker, "text": seg.text, "ts": seg.ts.isoformat()}


@router.post("/interviews/{iid}/segments", status_code=201)
async def post_segment(iid: str, body: SegmentIn, user=Depends(current_user)):
    if body.speaker not in ("interviewer", "candidate") or not body.text.strip():
        raise HTTPException(400, "speaker must be interviewer|candidate and text is required")
    seg = await add_segment(iid, body.speaker, body.text, "typed")
    await audit.record(user["username"], "transcript.segment_added", "interview", iid, {"speaker": body.speaker})
    return seg


@router.put("/interviews/{iid}/segments/{sid}")
async def patch_segment(iid: str, sid: str, body: SegmentPatch, user=Depends(current_user)):
    if body.speaker is not None and body.speaker not in ("interviewer", "candidate"):
        raise HTTPException(400, "speaker must be interviewer|candidate")
    if body.text is not None and not body.text.strip():
        raise HTTPException(400, "text cannot be empty")
    async with SessionLocal() as s, s.begin():
        seg = await s.get(TranscriptSegment, sid)
        if not seg or seg.interview_id != iid:
            raise HTTPException(404, "Segment not found")
        before = seg.speaker
        if body.speaker is not None:
            seg.speaker = body.speaker
        if body.text is not None:
            seg.text = body.text.strip()
    await audit.record(user["username"], "transcript.segment_edited", "interview", iid,
                       {"segment": sid, "speaker_from": before, "speaker_to": seg.speaker})
    return {"id": seg.id, "speaker": seg.speaker, "text": seg.text}


_live_locks: dict[str, asyncio.Lock] = {}


async def generate_live(iid: str, provider: str, model: str | None, actor: str, reason: str = "manual") -> dict:
    """Run the live_followup agent on the interview so far and persist the new suggestion set + asked-question log."""
    async with _live_locks.setdefault(iid, asyncio.Lock()):
        out = await rec.run_pack_agent("live_followup", {"interview_id": iid}, {}, provider, model, actor)
        if not out.get("suggestions"):
            raise HTTPException(502, "The model returned no usable suggestions; try again or pick another model")
        async with SessionLocal() as s, s.begin():
            i = await _load(s, iid)
            cp, new_set = live.apply_result(i.copilot, out, reason, utcnow().isoformat(), new_id())
            i.copilot = cp
    _spawn(fold_summary(iid, provider, model, actor))  # background: never blocks the suggestions
    return {"set": new_set, "asked": cp["asked"], "level": cp.get("level")}


_bg: set = set()
_summary_locks: dict[str, asyncio.Lock] = {}


def _spawn(coro) -> None:
    t = asyncio.create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)


async def _summarize(provider: str, model: str | None, actor: str, prev: str, turns: list[dict]) -> str:
    out = await rec.run_pack_agent("conversation_summarizer", {"summary": prev, "turns": turns}, {}, provider, model, actor)
    s = out.get("summary")
    return s if isinstance(s, str) else ""


async def fold_summary(iid: str, provider: str, model: str | None, actor: str, max_batches: int = 3) -> None:
    """Fold turns older than the last RECENT_TURNS into copilot.summary (incremental, best-effort)."""
    async with _summary_locks.setdefault(iid, asyncio.Lock()):
        try:
            for _ in range(max_batches):
                st = await live.load_live_state(iid)
                if not st:
                    return
                i, _job_, _cand_, segs = st

                async def summarize(prev, turns):
                    return await _summarize(provider, model, actor, prev, turns)
                res = await live.fold_incremental(i.copilot, live.build_turns(segs), summarize)
                if not res:
                    return
                async with SessionLocal() as s, s.begin():
                    x = await _load(s, iid)
                    if int((x.copilot or {}).get("summary_upto") or 0) != int((i.copilot or {}).get("summary_upto") or 0):
                        return  # state moved on meanwhile
                    x.copilot = {**(x.copilot or {}), **res}
        except Exception:  # noqa: BLE001 - summary is an optimisation; suggestions keep working without it
            log.warning("rolling summary failed for %s", iid, exc_info=True)


@router.post("/interviews/{iid}/suggest")
async def suggest(iid: str, body: LLMIn, user=Depends(current_user)):
    """Manual 'Refresh suggestions': 2-3 adaptive follow-ups with difficulty, competency and expected answer."""
    async with SessionLocal() as s:
        await _load(s, iid)
    prov, mod = await _resolve(body.provider, body.model)
    try:
        res = await generate_live(iid, prov, mod, user["username"], "manual")
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)
    return {"suggestions": [x["question"] for x in res["set"]["items"]], "set": res["set"], "run_id": None}


def _resting_status(i: Interview) -> str:
    if i.evaluation:
        return "evaluated"
    if i.recording and i.recording.get("status") == "done":
        return "transcribed"
    return "live"


@router.post("/interviews/{iid}/evaluate")
async def evaluate(iid: str, body: LLMIn, user=Depends(current_user)):
    async with SessionLocal() as s:
        i = await _load(s, iid)
        n = (await s.execute(select(func.count()).select_from(TranscriptSegment).where(
            TranscriptSegment.interview_id == iid, TranscriptSegment.speaker == "candidate"))).scalar()
        old = list(i.run_ids or [])
        waiting = [r.id for r in (await s.execute(select(Run).where(Run.id.in_(old), Run.status == "waiting_approval",
                                                                    Run.swarm_name == "Interview Evaluation"))).scalars()] if old else []
    if i.status == "evaluating":
        raise HTTPException(409, "An evaluation is already running for this interview")
    if (i.recording or {}).get("status") in rec.ACTIVE and rec.is_running(iid):
        raise HTTPException(409, "The recording is still being processed")
    if not n:
        raise HTTPException(400, "No candidate answers in the transcript yet: add or label transcript segments before evaluating")
    for rid in waiting:  # a re-evaluation supersedes an earlier verdict that is still waiting for a decision
        try:
            await executor.cancel_run(rid, user["username"])
        except Exception:  # noqa: BLE001
            log.warning("could not supersede run %s", rid)
    async with SessionLocal() as s, s.begin():
        (await s.get(Interview, iid)).status = "evaluating"
    try:
        return await _start(iid, "interview-evaluation", body, user)
    except Exception:
        async with SessionLocal() as s, s.begin():
            x = await s.get(Interview, iid)
            if x.status == "evaluating":
                x.status = _resting_status(x)
        raise


# ---------------------------------------------------------------- recording upload
@router.post("/interviews/{iid}/recording", status_code=202)
async def upload_recording(iid: str, file: UploadFile, provider: str = "", model: str = "", user=Depends(current_user)):
    name = file.filename or "recording"
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in rec.ALLOWED_EXT:
        raise HTTPException(400, "Unsupported file type; use mp3, wav, m4a, webm, mp4, mov or ogg")
    async with SessionLocal() as s:
        i = await _load(s, iid)
    if i.status == "evaluating":
        raise HTTPException(409, "An evaluation is running; wait for it to finish")
    if rec.is_running(iid):
        raise HTTPException(409, "A recording is already being processed for this interview")
    provider, model = await _resolve(provider or None, model or None)  # used for speaker labelling
    path = rec.rec_dir(iid) / f"{new_id()}{ext}"
    limit, size = settings.max_recording_mb * 1024 * 1024, 0
    try:
        with open(path, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"File too large (max {settings.max_recording_mb} MB)")
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if size == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "The uploaded file is empty")
    state = await rec.set_state(iid, status="uploaded", stage="Queued", percent=2, filename=name, size=size, error=None,
                                warnings=[], segments=0, duration_sec=None, started_at=utcnow().isoformat(), provider=provider)
    rec.launch(iid, rec.process_recording(iid, path, name, provider, model, user["username"]))
    await audit.record(user["username"], "recording.uploaded", "interview", iid, {"file": name, "size": size})
    return state


@router.get("/interviews/{iid}/recording")
async def recording_status(iid: str):
    async with SessionLocal() as s:
        i = await _load(s, iid)
    return await rec.effective_state(iid, i.recording) or {"status": "none"}


@router.post("/interviews/{iid}/recording/relabel", status_code=202)
async def relabel_recording(iid: str, body: LLMIn, user=Depends(current_user)):
    async with SessionLocal() as s:
        await _load(s, iid)
        has = (await s.execute(select(func.count()).select_from(TranscriptSegment).where(
            TranscriptSegment.interview_id == iid, TranscriptSegment.source == "recording"))).scalar()
    if not has:
        raise HTTPException(400, "No recording transcript to label")
    if rec.is_running(iid):
        raise HTTPException(409, "A recording is being processed")
    prov, mod = await _resolve(body.provider, body.model)
    state = await rec.set_state(iid, status="labeling", stage="Labelling speakers", percent=72, error=None)
    rec.launch(iid, rec.relabel(iid, prov, mod, user["username"]))
    return state


# ---------------------------------------------------------------- audio websocket
TAGS = {1: "interviewer", 2: "candidate"}  # binary frame prefix byte; unprefixed frames (webm/ogg/wav/mp4) are legacy
CHUNK_SEC = 4
MERGE_GAP_SEC = CHUNK_SEC + 1.5   # chunk starts further apart than this = a silent chunk between: new turn
CALL_SILENT_SEC = 10    # call stream quiet this long: mic segments are left to the LLM labeller
ECHO_WINDOW_SEC = 8
IDLE_SEC = 3.5          # no new candidate text for this long = the answer is over
MIN_INTERVAL_SEC = 12   # minimum time between automatic LLM suggestion runs
MIN_ANSWER_WORDS = 6


class LiveSession:
    """One audio websocket: transcribes chunks per speaker stream, merges turns, labels speakers (single-mic mode)
    and auto-triggers the live_followup agent when the candidate finishes an answer."""

    def __init__(self, iid: str):
        self.iid = iid
        self.sinks: set[WebSocket] = set()      # browser sockets receiving events (hub fan-out)
        self.bot_connected, self.last_audio_at = False, None
        self.bot_state: dict = {"state": "establishing", "recording": False, "participants": []}
        self.cleanup_task: asyncio.Task | None = None
        self.cfg = {"speaker": None, "provider": None, "model": None, "mode": "auto", "auto": True}
        self.q_pending = False              # an interviewer question was asked and not yet followed by a suggestion run
        self.queues: dict[str, asyncio.Queue] = {}
        self.tasks: list[asyncio.Task] = []
        self.inflight = 0
        self.tail: dict | None = None       # last stored segment of this session {id, speaker, at}
        self.last_text: dict[str, str] = {}
        self.cand_words, self.last_cand = 0, 0.0
        self.last_run, self.running = 0.0, False
        self.unlabeled: list[str] = []
        self.labeling, self.last_label = False, 0.0
        self.unl_since = 0.0
        self.call_texts: list[tuple[float, str]] = []   # (epoch, text) of call-stream (candidate) chunks
        self.last_call = 0.0

    async def send(self, msg: dict) -> None:
        for ws in list(self.sinks):
            try:
                await ws.send_json(msg)
            except Exception:  # noqa: BLE001 - socket closed
                self.sinks.discard(ws)

    def in_use(self) -> bool:
        return bool(self.sinks) or self.bot_connected

    def release(self) -> None:
        """Called when a sink or the bot goes away: tear the session down 60 s after both are gone."""
        if self.in_use() or self.cleanup_task:
            return
        self.cleanup_task = asyncio.create_task(self._cleanup())

    async def _cleanup(self) -> None:
        await asyncio.sleep(HUB_IDLE_SEC)
        self.cleanup_task = None
        if self.in_use():
            return
        HUB.pop(self.iid, None)
        for t in self.tasks:
            t.cancel()

    def attach(self) -> None:
        if self.cleanup_task:
            self.cleanup_task.cancel()
            self.cleanup_task = None

    # ---- intake
    def enqueue(self, key: str, data: bytes, recv) -> None:
        if key not in self.queues:
            self.queues[key] = asyncio.Queue(maxsize=8)
            self.tasks.append(asyncio.create_task(self._worker(key)))
        try:
            self.queues[key].put_nowait((data, recv))
            self.inflight += 1
        except asyncio.QueueFull:
            pass  # drop the chunk rather than build an unbounded backlog

    async def _worker(self, key: str):
        q = self.queues[key]
        while True:
            data, recv = await q.get()
            try:
                await self.handle_chunk(None if key == "auto" else key, data, recv)
            except Exception as exc:  # noqa: BLE001
                log.warning("live chunk failed: %s", exc)
                await self.send({"type": "error", "data": str(exc)[:300]})
            finally:
                self.inflight -= 1

    async def handle_chunk(self, tag: str | None, data: bytes, recv, mime: str = "audio/webm", exact: bool = False) -> None:
        if len(data) < 1200:  # too small to contain speech
            return
        if exact:
            await self.send({"type": "transcribing", "speaker": tag})
        res = await manager.call("speech.transcribe", {"audio_b64": base64.b64encode(data).decode(), "mime": mime})
        if isinstance(res, dict) and res.get("error"):
            await self.send({"type": "error", "data": res["error"]})
            return
        text = " ".join(x["text"].strip() for x in (res or {}).get("segments", []) if x.get("text", "").strip())
        who_key = tag or "auto"
        if live.is_noise(text, self.last_text.get(who_key)):
            return
        self.last_text[who_key] = text
        if exact:  # bot stream: speaker already known; no call-silence heuristic, echo suppression or LLM labelling
            if tag == "candidate":
                self.last_call = time.monotonic()
            await self.store(tag, text, recv, stream=f"bot-{tag}", labeled=True)
            return
        at = recv - timedelta(seconds=CHUNK_SEC)
        epoch = at.timestamp()
        labeled = bool(tag or self.cfg["speaker"])
        if tag == "candidate":  # call stream: always the candidate
            self.last_call = time.monotonic()
            self.call_texts = [x for x in self.call_texts if epoch - x[0] < 60][-30:] + [(epoch, text)]
            await self.store("candidate", text, at, stream="call", labeled=True)
            return
        if tag == "interviewer":  # mic in dual mode
            if live.is_echo(text, self.call_texts, epoch, ECHO_WINDOW_SEC):
                return  # candidate voice leaking from the speakers into the mic
            labeled = time.monotonic() - self.last_call < CALL_SILENT_SEC  # call silent -> let the LLM decide
        pieces = live.split_by_role(text) or [text]
        for k, piece in enumerate(pieces):
            who = self.cfg["speaker"] if self.cfg["speaker"] else ("interviewer" if (tag or live.is_question(piece)) else "candidate")
            if tag == "interviewer" and labeled:
                who = "interviewer"
            await self.store(who, piece, at + timedelta(milliseconds=k), stream=who_key, labeled=labeled, merge=(k == 0))

    async def store(self, who: str, text: str, ts, stream: str, labeled: bool, merge: bool = True) -> None:
        merged = False
        async with SessionLocal() as s, s.begin():
            i = await _load(s, self.iid)
            last = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.interview_id == self.iid)
                                    .order_by(TranscriptSegment.ts.desc(), TranscriptSegment.idx.desc()).limit(1))).scalar()
            t = self.tail
            if (merge and last and t and t["id"] == last.id and last.source == "live"
                    and (not labeled or last.speaker == who)
                    and live.should_merge(t["stream"] == stream, (ts - t["at"]).total_seconds(), last.text, MERGE_GAP_SEC)):
                last.text = f"{last.text} {text}"
                seg, merged = last, True
            else:
                seg = TranscriptSegment(interview_id=self.iid, speaker=who, text=text, ts=ts, source="live")
                s.add(seg)
                await s.flush()
            if i.status in ("scheduled", "screened"):
                i.status = "live"
            seg_id, full, seg_ts = seg.id, seg.text, seg.ts.isoformat()
        self.tail = {"id": seg_id, "speaker": who, "at": ts, "stream": stream}
        await self.send({"type": "segment", "data": {"id": seg_id, "speaker": who, "text": full, "ts": seg_ts,
                                                      "merged": merged, "source": "live"}})
        if who == "candidate":
            self.last_cand, self.cand_words = time.monotonic(), self.cand_words + len(text.split())
        if not labeled:
            if seg_id not in self.unlabeled:
                self.unlabeled.append(seg_id)
            self.unl_since = self.unl_since or time.monotonic()
        elif who == "interviewer":
            await self.note_interviewer(full)

    async def note_interviewer(self, text: str) -> None:
        """The interviewer said something: if it is a question, mark matching suggestions as asked right away
        (no LLM call) and arm one forced follow-up run for when the candidate has answered it."""
        if not live.is_question(text):
            return
        self.cand_words, self.q_pending = 0, True  # a new question starts a fresh answer
        try:
            async with SessionLocal() as s, s.begin():
                i = await _load(s, self.iid)
                cp, changes = live.mark_asked(i.copilot, text)
                if changes:
                    i.copilot = cp
            if changes:
                await self.send({"type": "item_status", "data": changes})
        except Exception as exc:  # noqa: BLE001
            log.info("mark asked skipped: %s", str(exc)[:120])

    # ---- single-mic speaker labelling (reuses the speaker_labeling agent on the latest segments)
    async def label_pending(self) -> None:
        ids, self.unlabeled, self.unl_since = self.unlabeled[-10:], [], 0.0
        self.labeling = True
        try:
            async with SessionLocal() as s:
                rows = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.interview_id == self.iid)
                                        .order_by(TranscriptSegment.ts.desc(), TranscriptSegment.idx.desc()).limit(26))).scalars().all()
            rows.reverse()
            todo = [r for r in rows if r.id in ids]
            if not todo:
                return
            prev = [{"speaker": r.speaker, "text": r.text[:240]} for r in rows if r.id not in ids][-12:]
            async with SessionLocal() as s:
                i = await s.get(Interview, self.iid)
                job, cand = await s.get(Job, i.job_id), await s.get(Candidate, i.candidate_id)
            out = await rec.run_pack_agent("speaker_labeling", {"job_title": job.title, "candidate_name": cand.name}, {
                "segments": [{"i": k, "text": r.text[:400]} for k, r in enumerate(todo)], "previous": prev},
                *self.model(), "live-copilot")
            labels = {int(x["i"]): x["speaker"] for x in out.get("labels", []) if isinstance(x, dict)
                      and x.get("speaker") in ("interviewer", "candidate") and str(x.get("i", "")).lstrip("-").isdigit()}
            changes = []
            async with SessionLocal() as s, s.begin():
                for k, r in enumerate(todo):
                    row = await s.get(TranscriptSegment, r.id)
                    if row and k in labels and row.speaker != labels[k]:
                        row.speaker = labels[k]
                        changes.append({"id": row.id, "speaker": labels[k]})
            if changes:
                await self.send({"type": "relabel", "data": changes})
            final = {r.id: r.speaker for r in todo} | {c["id"]: c["speaker"] for c in changes}
            for r in todo:
                if final.get(r.id) == "interviewer":
                    await self.note_interviewer(r.text)
        except Exception as exc:  # noqa: BLE001
            log.info("live labelling skipped: %s", str(exc)[:120])
        finally:
            self.labeling, self.last_label = False, time.monotonic()

    # ---- automatic follow-up suggestions
    def model(self) -> tuple[str, str | None]:
        return self.cfg["provider"], self.cfg["model"]

    async def maybe_trigger(self, reason: str, force: bool = False) -> None:
        if self.running or (not self.cfg["auto"] and not force) or not self.cfg["provider"]:
            return
        now = time.monotonic()
        if not force:
            if self.cand_words < MIN_ANSWER_WORDS:
                return
            # once per interviewer question: the answer to a fresh question bypasses the rate limit
            if now - self.last_run < (3 if self.q_pending else MIN_INTERVAL_SEC):
                return
            if self.unlabeled or self.labeling:
                return
            if reason == "pause" and (now - self.last_cand < IDLE_SEC or self.inflight):
                return
        self.running = True
        self.tasks.append(asyncio.create_task(self._suggest(reason)))

    async def _suggest(self, reason: str) -> None:
        await self.send({"type": "status", "data": {"suggesting": True, "reason": reason}})
        try:
            self.q_pending = False
            res = await generate_live(self.iid, *self.model(), "live-copilot", reason)
            self.cand_words = 0
            await self.send({"type": "suggestions", "data": [x["question"] for x in res["set"]["items"]], "set": res["set"],
                             "level": res.get("level")})
        except Exception as exc:  # noqa: BLE001
            detail = getattr(exc, "detail", str(exc))
            await self.send({"type": "error", "data": f"Suggestions failed: {detail}"})
        finally:
            self.last_run, self.running = time.monotonic(), False
            await self.send({"type": "status", "data": {"suggesting": False}})

    async def ticker(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                if self.unlabeled and not self.labeling and (not self.inflight or time.monotonic() - self.unl_since >= 3):
                    self.labeling = True
                    self.tasks.append(asyncio.create_task(self.label_pending()))
                await self.maybe_trigger("pause")
            except Exception as exc:  # noqa: BLE001
                log.warning("live ticker: %s", exc)

    def configure(self, msg: dict) -> None:
        for k in ("speaker", "provider", "model", "mode", "auto"):
            if k in msg and (k not in ("provider", "model") or msg[k]):  # empty provider/model keeps the global model
                self.cfg[k] = msg[k]
        if self.cfg["speaker"] not in ("interviewer", "candidate"):
            self.cfg["speaker"] = None

    async def handle_text(self, m: dict) -> None:
        if m.get("type") == "subscribe":
            return  # listen-only socket: just a sink
        if m.get("type") == "refresh":
            await self.maybe_trigger("manual", force=True)
        else:
            self.configure(m)

    async def run(self, ws: WebSocket) -> None:
        self.attach()
        self.sinks.add(ws)
        try:
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                if msg.get("text"):
                    try:
                        m = json.loads(msg["text"])
                    except ValueError:
                        continue
                    if isinstance(m, dict):
                        await self.handle_text(m)
                    continue
                data = msg.get("bytes")
                if not data:
                    continue
                tag = TAGS.get(data[0])
                if tag:  # [1|2][audio bytes]
                    data = data[1:]
                self.enqueue(tag or "auto", data, utcnow())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            self.sinks.discard(ws)
            self.release()


HUB: dict[str, LiveSession] = {}
HUB_IDLE_SEC = 60


async def get_hub(iid: str) -> LiveSession:
    """One LiveSession per interview, shared by browser sockets and the Teams bot."""
    sess = HUB.get(iid)
    if sess:
        sess.attach()
        return sess
    sess = LiveSession(iid)
    HUB[iid] = sess
    sess.tasks.append(asyncio.create_task(sess.ticker()))
    try:  # the global model (Settings) is resolved once at session creation
        sess.cfg["provider"], sess.cfg["model"] = await gateway.resolve_model(None, None)
    except Exception as exc:  # noqa: BLE001
        sess.init_error = f"{exc}. Transcription works, but suggestions are disabled."
    return sess


@ws_router.websocket("/ws/interview/{iid}/audio")
async def ws_audio(ws: WebSocket, iid: str, token: str | None = None):
    """Audio in: binary frames. Prefix byte 0x01 = interviewer stream, 0x02 = candidate stream (dual-stream capture);
    unprefixed frames = single-mic mode (speaker labelled from context). Text frames = JSON config
    {provider, model, mode, auto, speaker?} or {type:"refresh"}."""
    if not ws_user(token):
        await ws.close(code=4401)
        return
    async with SessionLocal() as s:
        if not await s.get(Interview, iid):
            await ws.close(code=4404)
            return
    await ws.accept()
    sess = await get_hub(iid)
    if getattr(sess, "init_error", None):
        try:
            await ws.send_json({"type": "error", "data": sess.init_error})
        except Exception:  # noqa: BLE001
            pass
    await sess.run(ws)


# ---------------------------------------------------------------- Teams bot
TEAMS_CALLS: dict[str, dict] = {}   # iid -> {"call_id", "state"}


def _bot() -> "teams.BotClient":
    if not settings.bot_service_url.strip():
        raise HTTPException(503, "Teams bot not configured")
    return teams.BotClient(settings.bot_service_url, settings.bot_shared_secret)


def _bot_status(sess: LiveSession) -> dict:
    return {"type": "bot_status", "state": sess.bot_state.get("state"), "recording": sess.bot_state.get("recording", False),
            "participants": sess.bot_state.get("participants", [])}


@ws_router.websocket("/ws/interview/{iid}/bot-audio")
async def ws_bot_audio(ws: WebSocket, iid: str, secret: str | None = None):
    """Teams media bot -> backend: JSON roster/status text frames and TAUD binary PCM frames (see docs/TEAMS_PLAN.md)."""
    given = secret or ws.headers.get("x-bot-secret") or ""
    expected = settings.bot_shared_secret
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        await ws.close(code=4401)
        return
    async with SessionLocal() as s:
        if not await s.get(Interview, iid):
            await ws.close(code=4404)
            return
    await ws.accept()
    sess = await get_hub(iid)
    sess.bot_connected = True
    mapper = teams.RoleMapper()
    segs: dict[int, teams.Segmenter] = {}
    pending: dict[int, list[tuple[bytes, object]]] = {}    # utterances from MSIs not yet in the roster
    queues: dict[str, asyncio.Queue] = {}
    sem = asyncio.Semaphore(3)
    tasks: list[asyncio.Task] = []

    async def worker(q: asyncio.Queue):
        while True:
            role, pcm, recv = await q.get()
            try:
                async with sem:
                    await sess.handle_chunk(role, teams.pcm_to_wav(pcm), recv, mime="audio/wav", exact=True)
            except Exception as exc:  # noqa: BLE001
                log.warning("bot chunk failed: %s", exc)
            finally:
                q.task_done()

    def emit(role: str, pcm: bytes, recv) -> None:
        if role not in queues:  # one ordered queue per speaker role
            queues[role] = asyncio.Queue()
            tasks.append(asyncio.create_task(worker(queues[role])))
        queues[role].put_nowait((role, pcm, recv))

    def dispatch(msi: int, utts: list[bytes]) -> None:
        for u in utts:
            role = mapper.role(msi)
            if role is None:
                pending.setdefault(msi, []).append((u, utcnow()))
            else:
                emit(role, u, utcnow())

    def drain_pending() -> None:
        for msi in list(pending):
            role = mapper.role(msi)
            if role:
                for u, recv in pending.pop(msi):
                    emit(role, u, recv)

    async def idle_loop():
        while True:
            await asyncio.sleep(0.2)
            for msi, sg in list(segs.items()):
                dispatch(msi, sg.idle_flush())
            drain_pending()

    async def status():
        sess.bot_state["participants"] = mapper.participants()
        await sess.send(_bot_status(sess))

    tasks.append(asyncio.create_task(idle_loop()))
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("text"):
                try:
                    m = json.loads(msg["text"])
                except ValueError:
                    continue
                if not isinstance(m, dict):
                    continue
                t = m.get("type")
                mapper.update(m)
                if t == "hello":
                    sess.bot_state.update(state="established")
                elif t == "recording":
                    sess.bot_state["recording"] = m.get("status") == "recording"
                elif t == "bye":
                    sess.bot_state.update(state="terminated", recording=False)
                elif t == "participant_left":
                    sg = segs.pop(int(m.get("msi", -1)), None)
                    if sg:
                        dispatch(int(m["msi"]), sg.flush())
                if t in ("hello", "participant", "participant_left", "recording", "bye"):
                    drain_pending()
                    await status()
                continue
            data = msg.get("bytes")
            if not data:
                continue
            try:
                fr = teams.parse_frame(data)
            except ValueError as exc:
                log.info("bad bot frame: %s", exc)
                continue
            sess.last_audio_at = utcnow()
            sg = segs.get(fr.msi)
            if sg is None:
                sg = segs[fr.msi] = teams.Segmenter(settings.bot_vad_silence_ms, settings.bot_vad_max_ms, settings.bot_vad_rms)
            dispatch(fr.msi, sg.push(fr.ts_ms, fr.pcm))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for msi, sg in segs.items():
            mapper.role(msi)
            dispatch(msi, sg.flush())
        for msi in list(pending):  # flushed on disconnect: unknown speakers count as candidate
            for u, recv in pending.pop(msi):
                emit("candidate", u, recv)
        try:
            await asyncio.wait_for(asyncio.gather(*(q.join() for q in queues.values())), 60)
        except Exception:  # noqa: BLE001
            pass
        for t in tasks:
            t.cancel()
        sess.bot_connected = False
        sess.bot_state.update(state="terminated", recording=False)
        await sess.send(_bot_status(sess))
        sess.release()


class TeamsJoinBody(BaseModel):
    join_url: str
    interviewer_aad_id: str | None = None


@router.post("/interviews/{iid}/teams/join")
async def teams_join(iid: str, body: TeamsJoinBody, user=Depends(current_user)):
    bot = _bot()
    async with SessionLocal() as s:
        await _load(s, iid)
    try:
        r = await bot.request("POST", "/calls/join", json={"joinUrl": body.join_url, "interviewId": iid,
                                                            "interviewerAadId": body.interviewer_aad_id})
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Teams bot unreachable: {type(exc).__name__}")
    if r.status_code not in (200, 202):
        raise HTTPException(r.status_code if r.status_code in (400, 401, 409) else 502, f"Teams bot refused: {r.text[:200]}")
    d = r.json()
    TEAMS_CALLS[iid] = {"call_id": d.get("callId"), "state": d.get("state", "establishing")}
    await audit.record(user["username"], "teams.join", "interview", iid, {"call_id": d.get("callId")})
    return {"call_id": d.get("callId"), "state": TEAMS_CALLS[iid]["state"]}


@router.post("/interviews/{iid}/teams/leave")
async def teams_leave(iid: str, user=Depends(current_user)):
    bot = _bot()
    call = TEAMS_CALLS.get(iid)
    if call and call.get("call_id"):
        try:
            await bot.request("DELETE", f"/calls/{call['call_id']}")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"Teams bot unreachable: {type(exc).__name__}")
    TEAMS_CALLS.pop(iid, None)
    await audit.record(user["username"], "teams.leave", "interview", iid, {"call_id": (call or {}).get("call_id")})
    return {"state": "terminated"}


@router.get("/interviews/{iid}/teams/status")
async def teams_status(iid: str):
    bot = _bot()
    call = TEAMS_CALLS.get(iid)
    sess = HUB.get(iid)
    extra = {"audio_connected": bool(sess and sess.bot_connected),
             "last_audio_at": sess.last_audio_at.isoformat() if sess and sess.last_audio_at else None}
    if not call:
        return {"state": "terminated", "recording": False, "participants": [], **extra}
    try:
        r = await bot.request("GET", f"/calls/{call['call_id']}")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Teams bot unreachable: {type(exc).__name__}")
    if r.status_code == 404:
        TEAMS_CALLS.pop(iid, None)
        return {"state": "terminated", "recording": False, "participants": [], **extra}
    if r.status_code != 200:
        raise HTTPException(502, f"Teams bot error {r.status_code}")
    return {**r.json(), **extra}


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
            job = await s.get(Job, i.job_id)
            scr["job_fingerprint"] = _fp(job) if job else None
            i.screening = scr
            if i.status == "scheduled":
                i.status = "screened"


async def on_ats(event, run, outputs, extra):
    iid = _iid(run)
    if event != "completed" or not iid:
        return
    ats = dict(outputs.get("ats") or {})
    if ats.get("ats_score") is None:
        return
    async with SessionLocal() as s, s.begin():
        i = await s.get(Interview, iid)
        if i:
            job = await s.get(Job, i.job_id)
            ats.update(job_fingerprint=_fp(job) if job else None, run_id=run["id"], analyzed_at=utcnow().isoformat())
            i.ats = ats
            if i.status == "scheduled":
                i.status = "screened"


async def on_evaluation(event, run, outputs, extra):
    iid = _iid(run)
    if not iid:
        return
    status = None
    async with SessionLocal() as s, s.begin():
        i = await s.get(Interview, iid)
        if not i:
            return
        if event == "waiting_approval":
            ev = dict(outputs.get("evaluator") or {})
            rep = outputs.get("reporter") or {}
            ev.setdefault("recommendation", rep.get("recommendation"))
            job = await s.get(Job, i.job_id)
            ev["job_fingerprint"] = _fp(job) if job else None
            ev["rubric"] = job.rubric if job and job.rubric else default_rubric()
            ev["run_id"] = run["id"]
            i.evaluation, i.status = ev, "evaluated"
        elif event == "completed":
            decided = sorted([a for a in extra.get("approvals", []) if a["type"] == "final_verdict" and a["status"] != "pending"],
                             key=lambda a: a.get("decided_at") or "")
            if decided:
                i.status = "approved" if decided[-1]["status"] == "approved" else "rejected"
                i.evaluation = {**(i.evaluation or {}), "final_decision": decided[-1]["status"],
                                "decision_comment": decided[-1].get("comment")}
        elif event in ("failed", "cancelled"):
            # roll "evaluating" back, but only for the interview's latest run (a superseded run must not undo a new one)
            if i.status == "evaluating" and (i.run_ids or [None])[-1] == run["id"]:
                i.status = _resting_status(i)
        status = i.status
    if event == "completed" and status:
        await graph.upsert("Interview", iid, f"Interview {iid[:8]}", {"status": status})


HOOKS = {"interview-screening": on_screening, "interview-ats": on_ats, "interview-evaluation": on_evaluation}


# ---------------------------------------------------------------- post-processors
def score_rubric(output: dict, ctx: dict) -> dict:
    """Evaluator output -> rubric-scored (1-5), evidence verified against the candidate's own speech, question
    difficulty weighting + per-question table, overall computed in code."""
    tool = ctx.get("tool") or {}
    iv = tool.get("interview") or {}
    rubric = ((iv.get("job") or {}).get("rubric")) or default_rubric()
    segs = (tool.get("transcript") or {}).get("candidate_segments") or []
    turns = (tool.get("transcript") or {}).get("turns") or []
    return score_against_rubric(output, rubric, segs, turns, role_level_of(iv.get("job")))


def ats_post(output: dict, ctx: dict) -> dict:
    resume = (((ctx.get("tool") or {}).get("interview") or {}).get("candidate") or {}).get("resume_text") or ""
    return compute_ats(output, resume)


def finalize_report(output: dict, ctx: dict) -> dict:
    return finalize_report_output(output, (ctx.get("outputs") or {}).get("evaluator") or {})


def dedupe_questions(output: dict, ctx: dict) -> dict:
    from packs.interview.mcp_servers._common import norm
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


POSTPROCESSORS = {"interview.compute_ats": ats_post, "interview.live_followup": live.live_followup_post,
                  "interview.score_rubric": score_rubric, "interview.finalize_report": finalize_report,
                  "interview.ground_evidence": score_rubric, "interview.dedupe_questions": dedupe_questions}
