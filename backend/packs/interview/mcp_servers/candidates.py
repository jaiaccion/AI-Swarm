"""MCP server: read-only access to jobs, candidates, interviews, transcripts."""
from mcp.server.fastmcp import FastMCP
from sqlalchemy import select

from app.db.base import SessionLocal
from packs.interview.mcp_servers._common import pairs, stamp
from packs.interview.models import Candidate, Interview, Job, Report, Suggestion, TranscriptSegment

mcp = FastMCP("candidates")


def _job(j: Job) -> dict:
    return {"id": j.id, "title": j.title, "description": j.description, "skills": j.skills or []}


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
async def get_interview(interview_id: str) -> dict:
    """Get an interview with its job, candidate, status and stored screening result."""
    async with SessionLocal() as s:
        i = await s.get(Interview, interview_id)
        if not i:
            return {"error": "interview not found"}
        return {"id": i.id, "status": i.status, "job": _job(await s.get(Job, i.job_id)),
                "candidate": _cand(await s.get(Candidate, i.candidate_id)), "screening": i.screening}


@mcp.tool()
async def get_transcript(interview_id: str) -> dict:
    """Transcript text plus code-extracted question/answer turns, last exchange and questions already asked."""
    async with SessionLocal() as s:
        segs = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.interview_id == interview_id)
                                .order_by(TranscriptSegment.ts))).scalars().all()
        sug = (await s.execute(select(Suggestion.text).where(Suggestion.interview_id == interview_id))).scalars().all()
    if not segs:
        return {"transcript": "", "turns": [], "last_question": "", "last_answer": "", "asked": list(sug), "segments": 0}
    t0 = segs[0].ts
    text = "\n".join(f"[{stamp(x.ts, t0)}] {x.speaker.capitalize()}: {x.text}" for x in segs)
    turns = [{"question": q, "answer": a, "time": t} for q, a, t in pairs(text)]
    last = turns[-1] if turns else {"question": "", "answer": ""}
    asked = [t["question"] for t in turns] + list(sug)
    return {"transcript": text, "turns": turns, "last_question": last["question"], "last_answer": last["answer"],
            "asked": asked, "segments": len(segs)}


if __name__ == "__main__":
    mcp.run()
