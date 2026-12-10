"""MCP server: read-only access to jobs, candidates, interviews, transcripts."""
from datetime import timedelta

from mcp.server.fastmcp import FastMCP
from sqlalchemy import select

from app.db.base import SessionLocal
from app.config import settings
from packs.interview.live import classify_asked_for_turns, compact_turns_for_eval
from packs.interview.mcp_servers._common import default_rubric, pairs, stamp
from packs.interview.models import Candidate, Interview, Job, Report, Suggestion, TranscriptSegment

mcp = FastMCP("candidates")


def _job(j: Job) -> dict:
    return {"id": j.id, "title": j.title, "description": j.description, "skills": j.skills or [],
            "rubric": j.rubric or default_rubric(), "rubric_is_default": not j.rubric}


def _cand(c: Candidate) -> dict:
    return {"id": c.id, "name": c.name, "email": c.email, "resume_text": c.resume_text}


@mcp.tool()
async def get_job(job_id: str) -> dict:
    """Get a job (title, description, skills)."""
    async with SessionLocal() as s:
        j = await s.get(Job, job_id)
        return _job(j) if j else {"error": "job not found"}


@mcp.tool()
async def get_candidate(candidate_id: str) -> dict:
    """Get a candidate (name, email, resume text)."""
    async with SessionLocal() as s:
        c = await s.get(Candidate, candidate_id)
        return _cand(c) if c else {"error": "candidate not found"}


@mcp.tool()
async def get_interview(interview_id: str, compact: bool = False) -> dict:
    """Get an interview with its job, candidate, status, ATS analysis and stored screening result.
    compact=true drops the rubric and old screening (smaller payload for LLM agents)."""
    from packs.interview.live import compact_ats
    async with SessionLocal() as s:
        i = await s.get(Interview, interview_id)
        if not i:
            return {"error": "interview not found"}
        job = _job(await s.get(Job, i.job_id))
        out = {"id": i.id, "status": i.status, "job": job, "candidate": _cand(await s.get(Candidate, i.candidate_id)),
               "ats": compact_ats(i.ats)}
        if compact:
            job.pop("rubric", None)
        else:
            out["screening"] = i.screening
        return out


@mcp.tool()
async def get_live_context(interview_id: str) -> dict:
    """Live copilot context: JD, rubric, ATS, candidate level, recent turns + rolling summary, questions asked so far."""
    from packs.interview.live import build_live_context
    return await build_live_context(interview_id)


@mcp.tool()
async def get_transcript(interview_id: str) -> dict:
    """Transcript text plus code-extracted question/answer turns, last exchange and questions already asked."""
    async with SessionLocal() as s:
        segs = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.interview_id == interview_id)
                                .order_by(TranscriptSegment.ts, TranscriptSegment.idx))).scalars().all()
        sug = (await s.execute(select(Suggestion.text).where(Suggestion.interview_id == interview_id))).scalars().all()
        iv = await s.get(Interview, interview_id)
        asked_log = ((iv.copilot or {}).get("asked") or []) if iv else []
    if not segs:
        return {"transcript": "", "turns": [], "llm_turns": [], "conversation_summary": "", "last_question": "", "last_answer": "", "asked": list(sug), "segments": 0,
                "candidate_segments": []}
    segs = sorted(segs, key=lambda x: (x.ts, x.idx or 0))
    t0 = segs[0].ts - timedelta(seconds=segs[0].start_sec or 0)  # recordings: time 00:00 = start of the recording
    text = "\n".join(f"[{stamp(x.ts, t0)}] {x.speaker.capitalize()}: {x.text}" for x in segs)
    cand = [{"time": stamp(x.ts, t0), "text": x.text} for x in segs if x.speaker == "candidate"]
    turns = [{"i": k, "question": q, "answer": a, "time": t} for k, (q, a, t) in enumerate(pairs(text))]
    turns = classify_asked_for_turns(turns, asked_log)  # adds difficulty/competency recorded during the live interview
    summary = str((iv.copilot or {}).get("summary") or "")[:1500] if iv else ""
    llm_turns = compact_turns_for_eval(turns, settings.eval_char_budget, reserve=len(summary))  # size-capped copy for the LLM
    last = turns[-1] if turns else {"question": "", "answer": ""}
    asked = [t["question"] for t in turns] + list(sug)
    return {"transcript": text, "turns": turns, "llm_turns": llm_turns, "conversation_summary": summary, "last_question": last["question"], "last_answer": last["answer"],
            "asked": asked, "segments": len(segs),
            "candidate_segments": cand}


if __name__ == "__main__":
    mcp.run()
