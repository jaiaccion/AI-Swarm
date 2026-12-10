"""MCP server: save/get interview reports."""
from mcp.server.fastmcp import FastMCP
from sqlalchemy import select

from app.db.base import SessionLocal
from packs.interview.models import Report

mcp = FastMCP("reports")


@mcp.tool()
async def save_report(interview_id: str, report: dict) -> dict:
    """Store a report (JSON object) for an interview."""
    async with SessionLocal() as s, s.begin():
        r = Report(interview_id=interview_id, content=report or {})
        s.add(r)
    return {"report_id": r.id, "saved": True}


@mcp.tool()
async def get_report(interview_id: str) -> dict:
    """Get the latest report for an interview."""
    async with SessionLocal() as s:
        r = (await s.execute(select(Report).where(Report.interview_id == interview_id)
                             .order_by(Report.created_at.desc()).limit(1))).scalar()
    return {"report": r.content, "created_at": r.created_at.isoformat()} if r else {"error": "no report"}


if __name__ == "__main__":
    mcp.run()
