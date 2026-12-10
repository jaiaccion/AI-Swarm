"""Interview-pack tables (registered on the shared Base when the pack is loaded)."""
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, new_id, utcnow


class Job(Base):
    __tablename__ = "iv_jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    skills: Mapped[list] = mapped_column(JSONType, default=list)
    rubric: Mapped[list | None] = mapped_column(JSONType, nullable=True)  # [{name, weight, description, levels{1..5}}]
    jd_filename: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Candidate(Base):
    __tablename__ = "iv_candidates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200), default="")
    resume_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Interview(Base):
    __tablename__ = "iv_interviews"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(ForeignKey("iv_jobs.id"))
    candidate_id: Mapped[str] = mapped_column(ForeignKey("iv_candidates.id"))
    status: Mapped[str] = mapped_column(String(20), default="scheduled")
    screening: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    evaluation: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    run_ids: Mapped[list] = mapped_column(JSONType, default=list)
    human_scores: Mapped[dict | None] = mapped_column(JSONType, nullable=True)  # interviewer's own scoring
    recording: Mapped[dict | None] = mapped_column(JSONType, nullable=True)  # upload/transcription job state
    ats: Mapped[dict | None] = mapped_column(JSONType, nullable=True)  # profile/ATS analysis (score, breakdown, keywords)
    copilot: Mapped[dict | None] = mapped_column(JSONType, nullable=True)  # live: suggestion sets, asked questions, summary
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TranscriptSegment(Base):
    __tablename__ = "iv_segments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    interview_id: Mapped[str] = mapped_column(ForeignKey("iv_interviews.id", ondelete="CASCADE"), index=True)
    speaker: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    source: Mapped[str] = mapped_column(String(20), default="live")  # live | typed | recording
    start_sec: Mapped[float | None] = mapped_column(Float, nullable=True)  # offset in the recording
    idx: Mapped[int] = mapped_column(Integer, default=0)  # tie-break for equal timestamps


class Suggestion(Base):
    __tablename__ = "iv_suggestions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    interview_id: Mapped[str] = mapped_column(ForeignKey("iv_interviews.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Report(Base):
    __tablename__ = "iv_reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    interview_id: Mapped[str] = mapped_column(ForeignKey("iv_interviews.id", ondelete="CASCADE"), index=True)
    content: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
